"""Roles de aplicación y `grants.sql` (S4B-W0-3; S4B-D7, D9, D61, D71, D72, D101).

Todo corre contra la base `apex_roles` de `db_test` (fixture `apex_roles`, con `roles.sql` y
`grants.sql` REALES aplicados por `psql`) y conexiones por rol con `asyncpg`. Las sentencias que
escriben van dentro de una transacción que siempre se revierte.

La matriz `PRIVILEGIOS` es el inventario de W0-3.1 (greps de `delete(`, `update(`,
`with_for_update`, `begin_nested` y `text(` sobre `api/src/app`, más el catálogo real de la base):
qué rol tiene qué verbo por tabla y qué columnas puede actualizar. Una tabla que falte aquí o en
el encabezado de `grants.sql` rompe la prueba de clasificación (fallo cerrado).

Formato que `grants.sql` debe cumplir en su encabezado: una línea de comentario
`-- clasificada: <esquema>.<tabla>` por tabla clasificada (la lista literal que el bloque final
`DO $$ ... RAISE EXCEPTION 'tabla sin clasificar: %' $$` también recorre).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import asyncpg
import pytest

from app.core.config import Settings
from tests.migrations.conftest import (
    CLAVES,
    INFRA_DB,
    ROLES,
    RolesDb,
    aplicar_archivo,
    entorno_de_claves,
    psql_en_db_test,
)

SYSTEM = "00000000-0000-0000-0000-000000000001"
PRIVACION = "42501"  # insufficient_privilege

ESQUEMAS = (
    "attachments",  # S6-C1 (0023)
    "classes",  # S7-A2 (0026)
    "audit",
    "auth",
    "crypto",
    "members",
    "memberships",
    "notifications",
    "payments",
    "plans",
    "settings",
    "wods",  # S8-A1 (0032)
    "results",  # S8-B1 (0036)
    "athletes",  # S9-A1 (0042)
    "worker",
    "public",
)

TODAS = "*"  # UPDATE de todas las columnas (privilegio de tabla)

# Listas por columna de S5-W0-3 (S5-D34, D202, D203, D204). Son el plan; `grants.sql` y la base
# deben coincidir con ellas (`test_las_listas_de_columnas_coinciden_...`).
COLUMNAS_WORKER_MEMBERS: tuple[str, ...] = (
    "id",
    "first_name",
    "last_name",
    "sex",  # S5-D121: names_for la selecciona (desviación 2 del Verde sobre D204)
    "phone",
    "email",
    "status",
    "deleted_at",
    "data_consent_at",
    "created_at",
    "updated_at",
)
# Inventario de asignaciones de `modules/auth` (links, sessions, tokens, users) + `updated_at`.
COLUMNAS_API_USERS_UPDATE: tuple[str, ...] = (
    "email",
    "password_hash",
    "role",
    "deleted_at",
    "locked_at",
    "last_login_at",
    "must_change_password",
    "failed_login_count",
    "tokens_valid_after",
    "updated_at",
    "email_cipher",  # S10-A2 (S10-D26): rotación de la clase `auth.login_email`
    "email_idx",
)
# S5-D256: lo que el api escribe de verdad (service.skip, service.wa_link y el upsert de canales).
COLUMNAS_API_NOTIFICATIONS_UPDATE: tuple[str, ...] = (
    "status",
    "skip_reason",
    "sent_at",
    "sent_by",
    "updated_at",
)
COLUMNAS_API_CHANNEL_PREFS_UPDATE: tuple[str, ...] = ("active", "updated_at")
COLUMNAS_API_PUSH_SUBSCRIPTIONS_UPDATE: tuple[str, ...] = (
    "disabled_at",
    "disabled_reason",
    "updated_at",
)
"""S10-D2 (P-ROL): la baja de una suscripción push; `endpoint` y llaves no se reescriben."""
COLUMNAS_WORKER_PUSH_SUBSCRIPTIONS_UPDATE = COLUMNAS_API_PUSH_SUBSCRIPTIONS_UPDATE
# S6-R1 (S6-D61, D43, P-ROL): la rotación desde la pantalla. `apex_api` inserta jobs (con la guarda
# `guard_jobs_insert`) y solo actualiza el progreso; en `crypto_keys` solo el estado y su rastro.
COLUMNAS_API_JOBS_UPDATE: tuple[str, ...] = (
    "done",
    "status",
    "error",
    "started_at",
    "finished_at",
    "updated_at",
)
COLUMNAS_API_KEYS_UPDATE: tuple[str, ...] = ("state", "rotated_at", "rotated_by", "updated_at")
# S7-A2 (S7-D18): lo que el api puede cambiar de una franja; `id`, `created_*` quedan fijos.
COLUMNAS_API_CLASS_SLOTS_UPDATE: tuple[str, ...] = (
    "weekdays",
    "start_time",
    "duration_min",
    "capacity",
    "default_coach_id",
    "name",
    "valid_from",
    "is_active",
    "updated_at",
)
# S8-A2 (S8-D6, P-ROL): lo que el api puede cambiar de un benchmark.
COLUMNAS_API_BENCHMARKS_UPDATE: tuple[str, ...] = (
    "name",
    "name_norm",
    "description",
    "score_type",
    "updated_at",
)
# S8-A3 (S8-D21): lo que el api puede cambiar de un WOD; `id`, `created_*` quedan fijos.
COLUMNAS_API_WODS_UPDATE: tuple[str, ...] = (
    "date",
    "title",
    "score_type",
    "time_cap_s",
    "benchmark_id",
    "description",
    "updated_at",
)
# S8-B1 (S8-D35): lo único que el api puede cambiar de un resultado (la guarda de `0037` lo limita
# aún más: `pending` a `validated`, `is_current` de `true` a `false`).
# S8-B1d (L-8): el api solo apaga el vigente.
# S8-B3b (S8-D46 b): suma la anulación por un admin (`status` y `voided_*`). S10-C2 (S10-D32,
# S10-D34): suma `validated_by`, `validated_at` y las tres columnas del descarte; `source` NO.
COLUMNAS_API_WOD_RESULTS_UPDATE: tuple[str, ...] = (
    "reject_reason",
    "rejected_at",
    "rejected_by",
    "validated_at",
    "validated_by",
    "is_current",
    "status",
    "void_reason",
    "voided_at",
    "voided_by",
    "updated_at",
)
# S9-A1 (S9-D18, S9-D31): el api inserta mediciones por columna SIN `voided_*` (una medición no nace
# anulada) y solo actualiza los cuatro blobs (rotación desde la pantalla), la anulación y
# `updated_at`; `measured_on`, `member_id`, `recorded_by` y `created_*` quedan fijos.
COLUMNAS_API_BODY_METRICS_INSERT: tuple[str, ...] = (
    "id",
    "created_at",
    "updated_at",
    "created_by",
    "member_id",
    "measured_on",
    "recorded_by",
    "weight_g",
    "height_cm",
    "body_fat_pct",
    "notes",
)
COLUMNAS_API_BODY_METRICS_UPDATE: tuple[str, ...] = (
    "weight_g",
    "height_cm",
    "body_fat_pct",
    "notes",
    "voided_at",
    "voided_by",
    "updated_at",
)
# S9-B1 (S9-D18, S9-D31): el api inserta récords por columna SIN `invalidated_*` (un récord no nace
# invalidado) y solo actualiza las cuatro columnas de invalidación y `updated_at`; lo demás es fijo.
COLUMNAS_API_PERSONAL_RECORDS_INSERT: tuple[str, ...] = (
    "id",
    "created_at",
    "updated_at",
    "created_by",
    "member_id",
    "kind",
    "movement_id",
    "benchmark_id",
    "wod_id",
    "value_g",
    "level",
    "seconds",
    "rounds",
    "reps",
    "load_g",
    "capped",
    "achieved_on",
    "source",
    "result_id",
)
COLUMNAS_API_PERSONAL_RECORDS_UPDATE: tuple[str, ...] = (
    "invalidated_at",
    "invalidated_reason",
    "invalidated_by",
    "invalidated_by_result_id",
    "updated_at",
)
# S8-A1 (S8-D21): lo que el api puede cambiar de un movimiento; `id`, `created_*` quedan fijos.
COLUMNAS_API_MOVEMENTS_UPDATE: tuple[str, ...] = (
    "name",
    "name_norm",
    "category",
    "unit",
    "is_active",
    "updated_at",
)
COLUMNAS_API_ATTENDANCE_UPDATE: tuple[str, ...] = (
    "removed_at",
    "removed_by",
    "removed_reason",
    "updated_at",
)
COLUMNAS_API_CLASS_SESSIONS_UPDATE: tuple[str, ...] = (
    "wod_id",  # S8-A4 (S8-D3, C2): sin FK entre esquemas; el api la asigna con UPDATE por columna
    "status",
    "cancel_reason",
    "cancelled_by",
    "cancelled_at",
    "updated_at",
)
COLUMNAS_API_PAYMENTS_INSERT: tuple[str, ...] = (
    "id",
    "created_at",
    "updated_at",
    "created_by",
    "membership_id",
    "member_id",
    "amount_cop",
    "method",
    "reference",
    "paid_at",
    "registered_by",
    "voided",
)

# tabla -> rol -> (verbos de tabla, columnas con UPDATE ("*" = todas, () = ninguna))
PRIVILEGIOS: dict[str, dict[str, tuple[frozenset[str], frozenset[str]]]] = {
    "audit.audit_log": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset()),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset()),
    },
    "audit.verifications": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset()),
        "apex_worker": (frozenset(), frozenset()),
    },
    # S6-C1 (S6-D25, P-ROL): el api sube (INSERT) y recifra (UPDATE de `key_id`); el worker no toca.
    "attachments.attachments": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({"key_id", "updated_at"})),
        "apex_worker": (frozenset(), frozenset()),
    },
    # S6-A1 (S6-D7, P-ROL): el worker firma (INSERT) y el api solo lee; apex_backup lee todo.
    "audit.signatures": {
        "apex_api": (frozenset({"SELECT"}), frozenset()),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset()),
    },
    # S10-G2 (S10-D56, P-ROL): el worker firma el manifiesto (INSERT); el api no tiene nada;
    # apex_backup lee todo por pg_read_all_data.
    "crypto.backup_signatures": {
        "apex_api": (frozenset(), frozenset()),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset()),
    },
    "auth.one_time_tokens": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        "apex_worker": (frozenset(), frozenset()),
    },
    "auth.refresh_tokens": {
        "apex_api": (frozenset({"SELECT", "INSERT", "DELETE"}), frozenset({TODAS})),
        "apex_worker": (frozenset(), frozenset()),
    },
    "auth.users": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_USERS_UPDATE)),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    # S7-A2 (S7-D18, US-155): el api inserta franjas y las edita por columna (sin DELETE); el
    # worker solo lee (genera sesiones en B1).
    "classes.class_slots": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_CLASS_SLOTS_UPDATE)),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    # S7-B1 (S7-D18, US-156): el api crea sesiones extra y las cancela por columna; el worker las
    # genera (INSERT) y nunca las actualiza; sin DELETE ni TRUNCATE para nadie.
    # S7-C1 (S7-D13, US-159, US-161): el api registra y quita por columna; el worker no la toca.
    "classes.attendance": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(COLUMNAS_API_ATTENDANCE_UPDATE),
        ),
        "apex_worker": (frozenset(), frozenset()),
    },
    "classes.class_sessions": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(COLUMNAS_API_CLASS_SESSIONS_UPDATE),
        ),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset()),
    },
    # S8-A1 (S8-D21, P-ROL): el api inserta movimientos y los edita por columna (sin DELETE); el
    # worker no ve el esquema.
    "wods.movements": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_MOVEMENTS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    "wods.wods": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_WODS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    "wods.wod_movements": {
        "apex_api": (frozenset({"SELECT", "INSERT", "DELETE"}), frozenset()),
        "apex_worker": (frozenset(), frozenset()),
    },
    "wods.benchmarks": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_BENCHMARKS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    # S8-B1 (S8-D35, P-ROL): el api inserta y solo valida o apaga; nadie borra; el worker no ve.
    "results.wod_results": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_WOD_RESULTS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    # S9-A1 (S9-D18, P-ROL): el `INSERT` es por columna; solo blobs, anulación y `updated_at`
    # se actualizan; nadie borra; el worker no ve el esquema `athletes`.
    "athletes.body_metrics": {
        "apex_api": (frozenset({"SELECT"}), frozenset(COLUMNAS_API_BODY_METRICS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    # S9-B1 (S9-D18, P-ROL): `INSERT` por columna sin `invalidated_*`; solo la invalidación se
    # actualiza; nadie borra; el worker no ve el esquema `athletes`.
    "athletes.personal_records": {
        "apex_api": (frozenset({"SELECT"}), frozenset(COLUMNAS_API_PERSONAL_RECORDS_UPDATE)),
        "apex_worker": (frozenset(), frozenset()),
    },
    "crypto.crypto_jobs": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_JOBS_UPDATE)),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "crypto.crypto_keys": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset(COLUMNAS_API_KEYS_UPDATE)),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "crypto.crypto_ops": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset()),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset()),
    },
    # S5-B5 (US-123, P-ROL): upsert de preferencias por el api (sin DELETE); el worker solo lee.
    "members.member_channel_preferences": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(COLUMNAS_API_CHANNEL_PREFS_UPDATE),
        ),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    # S10-D2 (US-194, P-ROL): el api inserta y da de baja (`disabled_*`); el worker lee y da de baja
    # (`gone`); nadie borra ni reescribe `endpoint` o llaves.
    "members.push_subscriptions": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(COLUMNAS_API_PUSH_SUBSCRIPTIONS_UPDATE),
        ),
        "apex_worker": (
            frozenset({"SELECT"}),
            frozenset(COLUMNAS_WORKER_PUSH_SUBSCRIPTIONS_UPDATE),
        ),
    },
    "members.members": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        # S5-D204: sin privilegio de tabla; el `SELECT` es por columna (COLUMNAS_WORKER_MEMBERS).
        "apex_worker": (frozenset(), frozenset()),
    },
    "memberships.membership_freezes": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset()),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "memberships.memberships": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(
                {
                    "end_date",
                    "classes_remaining",
                    "original_end_date",  # S7-C2 (0029, S7-D29)
                    "status",
                    "cancel_reason",
                    "cancelled_by",
                    "cancelled_at",
                    "updated_at",
                }
            ),
        ),
        "apex_worker": (frozenset({"SELECT"}), frozenset({"status", "updated_at"})),
    },
    # S5-B6 (US-120, US-121, S5-D34, P-ROL): las edita el api (sin DELETE); el worker solo lee.
    "notifications.notification_rules": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "notifications.notification_templates": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    # S5-B7 (US-124, US-127 a US-130, S5-D34, P-ROL): el api genera, omite y marca enviado
    # (sin DELETE); el worker inserta y solo actualiza el resultado del envío. Rojo B7.
    "notifications.notifications": {
        "apex_api": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(COLUMNAS_API_NOTIFICATIONS_UPDATE),
        ),
        "apex_worker": (
            frozenset({"SELECT", "INSERT"}),
            frozenset(
                {
                    "status",
                    "attempts",
                    "last_error",
                    "sent_at",
                    "sent_by",
                    "skip_reason",
                    "updated_at",
                }
            ),
        ),
    },
    "payments.payments": {
        "apex_api": (
            # S5-D202: el `INSERT` es por columna (COLUMNAS_API_PAYMENTS_INSERT).
            frozenset({"SELECT"}),
            frozenset({"voided", "void_reason", "voided_by", "voided_at", "updated_at"}),
        ),
        "apex_worker": (frozenset(), frozenset()),
    },
    "plans.plans": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "public.alembic_version": {
        "apex_api": (frozenset({"SELECT"}), frozenset()),
        "apex_worker": (frozenset(), frozenset()),
    },
    "settings.settings_sections": {
        "apex_api": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
        "apex_worker": (frozenset({"SELECT"}), frozenset()),
    },
    "worker.job_runs": {
        "apex_api": (frozenset({"SELECT"}), frozenset()),
        "apex_worker": (frozenset({"SELECT", "INSERT"}), frozenset({TODAS})),
    },
}
VERBOS_DE_TABLA = ("SELECT", "INSERT", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES")

# DB-M2 (V7, S10-D106): el tic de push suma una conexión a las dos por aviso de `notify`.
LIMITE_CONEXIONES = {"apex_api": 20, "apex_worker": 8, "apex_backup": 2}


# Ayudas -----------------------------------------------------------------------------------------


def _correr(dsn: str, trabajo: Callable[[asyncpg.Connection], Any]) -> Any:
    async def corre() -> Any:
        conexion = await asyncpg.connect(dsn)
        try:
            return await trabajo(conexion)
        finally:
            await conexion.close()

    return asyncio.run(corre())


def consultar(dsn: str, sql: str, *args: Any) -> list[asyncpg.Record]:
    async def trabajo(c: asyncpg.Connection) -> list[asyncpg.Record]:
        return list(await c.fetch(sql, *args))

    return list(_correr(dsn, trabajo))


def intentar(dsn: str, *sentencias: str) -> asyncpg.PostgresError | None:
    """Corre las sentencias en una transacción que SIEMPRE se revierte; devuelve el primer
    error de PostgreSQL o `None` si todas funcionaron."""

    async def trabajo(c: asyncpg.Connection) -> asyncpg.PostgresError | None:
        transaccion = c.transaction()
        await transaccion.start()
        try:
            for sentencia in sentencias:
                await c.execute(sentencia)
        except asyncpg.PostgresError as error:
            return error
        finally:
            await transaccion.rollback()
        return None

    resultado: asyncpg.PostgresError | None = _correr(dsn, trabajo)
    return resultado


def como(apex: RolesDb, rol: str) -> str:
    return apex.dsn(rol)


def propietario(apex: RolesDb, *sentencias: str) -> None:
    async def trabajo(c: asyncpg.Connection) -> None:
        for sentencia in sentencias:
            await c.execute(sentencia)

    _correr(apex.dsn(), trabajo)


@pytest.fixture(scope="module")
def filas_base(apex_roles: RolesDb) -> dict[str, str]:
    """Un socio y un plan reales (como propietario) para ejercitar `INSERT` en membresías."""
    socio, plan = str(uuid4()), str(uuid4())
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "  # noqa: S608
        f"document_idx) VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Prueba', 'apx1.x', "
        f"'idx-{socio}')",
        "INSERT INTO plans.plans (id, created_by, name, price_cop, kind, duration_days) "  # noqa: S608
        f"VALUES ('{plan}', '{SYSTEM}', 'Plan {plan}', 100000, 'days', 30)",
    )
    return {"socio": socio, "plan": plan}


def _audit_log_insert() -> str:
    return (
        "INSERT INTO audit.audit_log (id, seq, at, user_id, action, table_name, prev_hash, hash, "  # noqa: S608
        f"created_at, updated_at, created_by) VALUES ('{uuid4()}', "
        "(SELECT coalesce(max(seq), 0) + 1 FROM audit.audit_log), now(), "
        f"'{SYSTEM}', 'login', 'auth.users', '{'ab' * 32}', '{'ab' * 32}', now(), now(), "
        f"'{SYSTEM}')"
    )


def _crypto_op_insert() -> str:
    return (
        "INSERT INTO crypto.crypto_ops (id, created_by, user_id, verb, result) "  # noqa: S608
        f"VALUES ('{uuid4()}', '{SYSTEM}', '{SYSTEM}', 'encrypt', 'ok')"
    )


def _job_run_insert() -> str:
    return (
        "INSERT INTO worker.job_runs (id, created_by, job_name, run_date, started_at, result) "  # noqa: S608
        f"VALUES ('{uuid4()}', '{SYSTEM}', 'prueba_roles', current_date, now(), 'running')"
    )


def _membership_insert(filas: dict[str, str]) -> str:
    return (
        "INSERT INTO memberships.memberships (id, created_by, member_id, plan_id, "  # noqa: S608
        "agreed_price_cop, start_date, end_date, status) "
        f"VALUES ('{uuid4()}', '{SYSTEM}', '{filas['socio']}', '{filas['plan']}', 100000, "
        "current_date, current_date + 30, 'active')"
    )


def _crypto_key_insert() -> str:
    return (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        f"provider, version, state, wrapped_material) VALUES ('{uuid4()}', '{SYSTEM}', "
        "'encrypt', 'prueba.cero_cat', 'A256GCM', 'local', 1, 'decrypt_only', '\\x6170787731')"
    )


# Roles ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("rol", ROLES)
def test_los_roles_no_tienen_atributos_peligrosos(apex_roles: RolesDb, rol: str) -> None:
    fila = consultar(
        apex_roles.dsn(),
        "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication, rolinherit, "
        "rolcanlogin, rolconnlimit FROM pg_roles WHERE rolname = $1",
        rol,
    )
    assert len(fila) == 1, f"el rol {rol} no existe"
    r = fila[0]
    assert (r["rolsuper"], r["rolcreaterole"], r["rolcreatedb"]) == (False, False, False)
    assert (r["rolbypassrls"], r["rolreplication"], r["rolinherit"]) == (False, False, False)
    assert r["rolcanlogin"] is True
    assert r["rolconnlimit"] == LIMITE_CONEXIONES[rol]


@pytest.mark.parametrize("rol", ROLES)
def test_los_roles_no_son_dueños_de_nada(apex_roles: RolesDb, rol: str) -> None:
    dueño = consultar(
        apex_roles.dsn(),
        "SELECT count(*) AS n FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
        "WHERE r.rolname = $1",
        rol,
    )
    assert dueño[0]["n"] == 0
    esquemas = consultar(
        apex_roles.dsn(),
        "SELECT count(*) AS n FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner "
        "WHERE r.rolname = $1",
        rol,
    )
    assert esquemas[0]["n"] == 0


def test_apex_backup_es_miembro_de_pg_read_all_data_y_de_nada_mas(apex_roles: RolesDb) -> None:
    miembros = consultar(
        apex_roles.dsn(),
        "SELECT m.rolname AS miembro, g.rolname AS grupo, a.inherit_option AS hereda "
        "FROM pg_auth_members a "
        "JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.roleid "
        "WHERE m.rolname = ANY($1::text[])",
        list(ROLES),
    )
    assert {(f["miembro"], f["grupo"]) for f in miembros} == {("apex_backup", "pg_read_all_data")}
    # PG16: con NOINHERIT en el rol, la membresía solo sirve con WITH INHERIT TRUE.
    assert all(f["hereda"] for f in miembros)


@pytest.mark.parametrize(
    ("rol", "valor"),
    [
        (rol, ajuste)
        for rol in ROLES
        for ajuste in (
            ("statement_timeout", Settings.model_fields["DB_STATEMENT_TIMEOUT_MS"].default),
            (
                "idle_in_transaction_session_timeout",
                Settings.model_fields["DB_IDLE_IN_TX_TIMEOUT_MS"].default,
            ),
        )
    ],
)
def test_los_tiempos_de_espera_por_rol_igualan_los_de_settings(
    apex_roles: RolesDb, rol: str, valor: tuple[str, int]
) -> None:
    nombre, milisegundos = valor
    fila = consultar(apex_roles.dsn(rol), "SELECT setting FROM pg_settings WHERE name = $1", nombre)
    assert fila[0]["setting"] == str(milisegundos)


# Privilegios por tabla y columna (la matriz del inventario) ------------------------------------


def _casos_de_privilegios() -> Iterator[Any]:
    for tabla, por_rol in PRIVILEGIOS.items():
        for rol, esperado in por_rol.items():
            yield pytest.param(tabla, rol, esperado, id=f"{rol}-{tabla}")


@pytest.mark.parametrize(("tabla", "rol", "esperado"), list(_casos_de_privilegios()))
def test_privilegios_de_tabla_y_columna_exactos(
    apex_roles: RolesDb,
    tabla: str,
    rol: str,
    esperado: tuple[frozenset[str], frozenset[str]],
) -> None:
    verbos, columnas_update = esperado
    reales = {
        verbo
        for verbo in VERBOS_DE_TABLA
        if consultar(
            apex_roles.dsn(), "SELECT has_table_privilege($1, $2, $3) AS v", rol, tabla, verbo
        )[0]["v"]
    }
    assert reales == set(verbos), f"{rol} sobre {tabla}: {sorted(reales)} != {sorted(verbos)}"
    todas = [
        f["column_name"]
        for f in consultar(
            apex_roles.dsn(),
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema || '.' || table_name = $1",
            tabla,
        )
    ]
    con_update = {
        c
        for c in todas
        if consultar(
            apex_roles.dsn(),
            "SELECT has_column_privilege($1, $2, $3, 'UPDATE') AS v",
            rol,
            tabla,
            c,
        )[0]["v"]
    }
    esperadas = set(todas) if TODAS in columnas_update else set(columnas_update)
    assert con_update == esperadas, f"{rol} UPDATE en {tabla}: {sorted(con_update)}"


@pytest.mark.parametrize("tabla", sorted(PRIVILEGIOS))
def test_apex_backup_lee_todo_y_no_escribe_nada(apex_roles: RolesDb, tabla: str) -> None:
    dsn = apex_roles.dsn()
    assert consultar(dsn, "SELECT has_table_privilege('apex_backup', $1, 'SELECT') AS v", tabla)[0][
        "v"
    ]
    for verbo in ("INSERT", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES", "UPDATE"):
        assert not consultar(
            dsn, "SELECT has_table_privilege('apex_backup', $1, $2) AS v", tabla, verbo
        )[0]["v"], f"apex_backup no debe tener {verbo} en {tabla}"


def test_delete_solo_existe_para_apex_api_en_refresh_tokens(apex_roles: RolesDb) -> None:
    con_delete = [
        (rol, tabla)
        for tabla in PRIVILEGIOS
        for rol in ROLES
        if consultar(
            apex_roles.dsn(), "SELECT has_table_privilege($1, $2, 'DELETE') AS v", rol, tabla
        )[0]["v"]
    ]
    # S8-A3 (E6): `wods.wod_movements` también (reemplazo de la lista de un WOD, regla de datos 4).
    assert con_delete == [("apex_api", "auth.refresh_tokens"), ("apex_api", "wods.wod_movements")]


def test_ningun_rol_tiene_ddl_ni_create_en_los_esquemas(apex_roles: RolesDb) -> None:
    for rol in ROLES:
        for esquema in ESQUEMAS:
            tiene = consultar(
                apex_roles.dsn(),
                "SELECT has_schema_privilege($1, $2, 'CREATE') AS v",
                rol,
                esquema,
            )[0]["v"]
            assert not tiene, f"{rol} puede crear en {esquema}"
        assert not consultar(
            apex_roles.dsn(),
            "SELECT has_database_privilege($1, $2, 'CREATE') AS v",
            rol,
            "apex_roles",
        )[0]["v"]


def test_public_no_conserva_privilegios_de_tablas_ni_del_esquema_public(
    apex_roles: RolesDb,
) -> None:
    """REVOKE ... FROM PUBLIC antes de conceder (M-3.7): PUBLIC no lee ni escribe tablas."""
    fugas = consultar(
        apex_roles.dsn(),
        "SELECT n.nspname || '.' || c.relname AS t FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace, "
        "LATERAL aclexplode(c.relacl) a WHERE a.grantee = 0 AND n.nspname = ANY($1::text[]) "
        "AND c.relkind = 'r'",
        list(ESQUEMAS),
    )
    assert fugas == []
    assert not consultar(
        apex_roles.dsn(), "SELECT has_schema_privilege('public', 'public', 'CREATE') AS v"
    )[0]["v"]
    otorgados = consultar(
        apex_roles.dsn(),
        "SELECT has_database_privilege($1, 'apex_roles', 'CONNECT') AS v",
        "apex_api",
    )
    assert otorgados[0]["v"], "apex_api debe poder conectarse a su base"


# Lo permitido funciona, lo prohibido falla con 42501 -------------------------------------------


def test_apex_api_hace_lo_que_necesita(apex_roles: RolesDb, filas_base: dict[str, str]) -> None:
    dsn = como(apex_roles, "apex_api")
    permitidas = [
        "SELECT count(*) FROM members.members",
        _audit_log_insert(),
        _crypto_op_insert(),
        _membership_insert(filas_base),  # ejercita el índice gist de exclusión (btree_gist)
        "SELECT version_num FROM public.alembic_version",
        "SELECT count(*) FROM worker.job_runs",
        "SELECT id FROM plans.plans FOR SHARE",
        "SELECT id FROM plans.plans FOR UPDATE",
        "UPDATE auth.users SET failed_login_count = 1 WHERE false",
        "DELETE FROM auth.refresh_tokens WHERE false",
        "UPDATE payments.payments SET voided = true, void_reason = 'x', voided_by = NULL, "
        "voided_at = NULL, updated_at = now() WHERE false",
        "UPDATE crypto.crypto_keys SET updated_at = now() WHERE false",
    ]
    for sentencia in permitidas:
        assert intentar(dsn, sentencia) is None, sentencia


def test_apex_api_actualiza_las_columnas_permitidas_de_avisos_y_preferencias(
    apex_roles: RolesDb,
) -> None:
    """S5-D256: las asignaciones reales del api (skip, wa-link, upsert de canales) y el
    `FOR UPDATE` de `_locked` siguen funcionando con el `UPDATE` por columna."""
    dsn = como(apex_roles, "apex_api")
    permitidas = [
        "UPDATE notifications.notifications SET status = 'skipped', skip_reason = 'x', "
        "updated_at = now() WHERE false",
        "UPDATE notifications.notifications SET status = 'sent', sent_at = now(), "
        "sent_by = NULL, updated_at = now() WHERE false",
        "SELECT id FROM notifications.notifications FOR UPDATE",
        "UPDATE members.member_channel_preferences SET active = true, updated_at = now() "
        "WHERE false",
    ]
    for sentencia in permitidas:
        assert intentar(dsn, sentencia) is None, sentencia


def test_for_share_sobre_crypto_keys_funciona_con_apex_api(apex_roles: RolesDb) -> None:
    """El listener de cifrado (`core/crypto/types.py`) hace `SELECT ... FOR SHARE`; exige
    `UPDATE` sobre al menos una columna (aquí `updated_at`). Si PostgreSQL no lo exigiera, el
    `GRANT UPDATE (updated_at)` sobraría y se quitaría en el Verde con esta prueba."""
    dsn = como(apex_roles, "apex_api")
    assert (
        intentar(dsn, "SELECT id FROM crypto.crypto_keys WHERE state = 'active' FOR SHARE") is None
    )


def test_for_update_de_memberships_funciona_con_apex_worker_y_el_de_members_no(
    apex_roles: RolesDb,
) -> None:
    """Ningún código del worker escribe en `members.members` (`lock_member` es un candado asesor):
    el worker no tiene `UPDATE` allí y por eso tampoco `FOR UPDATE` (DB-3 de la revisión)."""
    dsn = como(apex_roles, "apex_worker")
    assert intentar(dsn, "SELECT id FROM memberships.memberships FOR UPDATE") is None
    error = intentar(dsn, "SELECT id FROM members.members FOR UPDATE")
    assert error is not None and error.sqlstate == PRIVACION


def test_apex_worker_hace_lo_que_necesita(apex_roles: RolesDb) -> None:
    dsn = como(apex_roles, "apex_worker")
    permitidas = [
        "UPDATE memberships.memberships SET status = status WHERE false",
        _audit_log_insert(),
        _crypto_op_insert(),
        _job_run_insert(),
        "SELECT count(*) FROM settings.settings_sections",
        "SELECT count(*) FROM auth.users",
        "SELECT count(*) FROM plans.plans",
        "SELECT count(*) FROM memberships.membership_freezes",
    ]
    for sentencia in permitidas:
        assert intentar(dsn, sentencia) is None, sentencia


def _signature_insert(through_seq: int, key_id: str) -> str:
    return (
        "INSERT INTO audit.signatures (id, created_by, through_seq, hash, signature, key_id, "  # noqa: S608
        "algorithm, payload_version, signed_at) "
        f"VALUES ('{uuid4()}', '{SYSTEM}', {through_seq}, '{'ab' * 32}', 'apx1.x', "
        f"'{key_id}', 'Ed25519', 1, now())"
    )


def test_apex_worker_inserta_firmas_y_el_api_las_lee_sin_poder_insertarlas(
    apex_roles: RolesDb,
) -> None:
    """S6-A1: el worker firma (`INSERT`), el api lee; el api no inserta ni el worker modifica."""
    seq = uuid4().int % 1_000_000_000 + 1
    llave = str(uuid4())  # la FK de `key_id` exige una llave real (S6-A1)
    # La fila queda en apex_roles (la firma no se puede borrar: trigger siempre activo). Es una
    # llave `sign` retirada con referencia y clave pública ficticias: el keyring no la desenvuelve
    # y `ensure_keys` no la cuenta como DEK de cifrado (test_worker_role_paths carga todas).
    propietario(
        apex_roles,
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        f"provider, version, state, wrapped_material, public_key) VALUES ('{llave}', '{SYSTEM}', "
        "'sign', 'prueba.cero_firma', 'Ed25519', 'local', 1, 'retired', 'local:sign-ed25519', "
        "'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')",
    )
    assert intentar(como(apex_roles, "apex_worker"), _signature_insert(seq, llave)) is None
    assert intentar(como(apex_roles, "apex_api"), "SELECT count(*) FROM audit.signatures") is None
    error = intentar(como(apex_roles, "apex_api"), _signature_insert(seq + 1, llave))
    assert error is not None and error.sqlstate == PRIVACION


def test_apex_backup_lee_y_no_escribe(apex_roles: RolesDb) -> None:
    dsn = como(apex_roles, "apex_backup")
    for tabla in PRIVILEGIOS:
        assert intentar(dsn, f"SELECT count(*) FROM {tabla}") is None, tabla  # noqa: S608
    for sentencia in (
        _audit_log_insert(),
        _crypto_op_insert(),
        _job_run_insert(),
        "UPDATE members.members SET updated_at = now() WHERE false",
        "DELETE FROM auth.refresh_tokens WHERE false",
        "CREATE TABLE public.x_backup()",
    ):
        error = intentar(dsn, sentencia)
        assert error is not None and error.sqlstate == PRIVACION, sentencia


PROHIBIDAS_API = [
    "ALTER TABLE audit.audit_log DISABLE TRIGGER ALL",
    "ALTER TABLE payments.payments DISABLE TRIGGER payments_forbid_mutation",
    "SET session_replication_role = replica",
    "TRUNCATE audit.audit_log",
    "TRUNCATE crypto.crypto_ops",
    "DELETE FROM payments.payments",
    "DELETE FROM audit.audit_log",
    "DELETE FROM members.members",
    "DELETE FROM members.member_channel_preferences",  # S5-B5: sin DELETE para el api
    "DELETE FROM members.push_subscriptions",  # S10-D2: la baja es lógica
    "TRUNCATE members.push_subscriptions",  # S10-D2
    "UPDATE members.push_subscriptions SET endpoint = endpoint",  # S10-D2: no se reescribe
    "UPDATE members.push_subscriptions SET p256dh = p256dh",  # S10-D2
    "UPDATE members.push_subscriptions SET auth = auth",  # S10-D2
    "UPDATE members.push_subscriptions SET member_id = member_id",  # S10-D2
    "UPDATE members.push_subscriptions SET created_by = created_by",  # S10-D2
    "UPDATE members.push_subscriptions SET user_agent = user_agent",  # S10-D2
    "DELETE FROM notifications.notification_rules",  # S5-B6: sin DELETE para el api
    "DELETE FROM notifications.notification_templates",  # S5-B6: sin DELETE para el api
    "DELETE FROM notifications.notifications",  # S5-B7: sin DELETE para el api
    "TRUNCATE notifications.notifications",  # S5-B7
    "DELETE FROM memberships.memberships",
    "DELETE FROM crypto.crypto_keys",
    "DELETE FROM attachments.attachments",  # S6-C1: append-only
    "TRUNCATE attachments.attachments",  # S6-C1
    "UPDATE attachments.attachments SET kind = 'photo'",  # S6-C1: solo key_id y updated_at
    "UPDATE attachments.attachments SET filename_random = filename_random",  # S6-C1
    "UPDATE attachments.attachments SET sensitive = sensitive",  # S6-C1
    "DELETE FROM classes.class_slots",  # S7-A2: las franjas se pausan
    "TRUNCATE classes.class_slots",  # S7-A2
    "UPDATE classes.class_slots SET created_by = created_by",  # S7-A2: columna sin UPDATE
    "DELETE FROM classes.class_sessions",  # S7-B1: las sesiones se cancelan
    "DELETE FROM classes.attendance",  # S7-C1: se quita con removed_*
    "TRUNCATE classes.attendance",  # S7-C1
    "UPDATE classes.attendance SET flags = flags",  # S7-C1: columna sin UPDATE
    "UPDATE classes.attendance SET member_id = member_id",  # S7-C1
    "TRUNCATE classes.class_sessions",  # S7-B1
    "UPDATE classes.class_sessions SET starts_at = starts_at",  # S7-B1: columna sin UPDATE
    "UPDATE classes.class_sessions SET capacity = 1",  # S7-B1
    "DELETE FROM wods.movements",  # S8-A1: se desactivan
    "TRUNCATE wods.movements",  # S8-A1
    "UPDATE wods.movements SET created_by = created_by",  # S8-A1: columna sin UPDATE
    "DELETE FROM wods.benchmarks",  # S8-A2
    "TRUNCATE wods.benchmarks",  # S8-A2
    "UPDATE wods.benchmarks SET created_by = created_by",  # S8-A2: columna sin UPDATE
    "DELETE FROM wods.wods",  # S8-A3: los WODs no se borran
    "TRUNCATE wods.wods",  # S8-A3
    "UPDATE wods.wods SET created_by = created_by",  # S8-A3: columna sin UPDATE
    "TRUNCATE wods.wod_movements",  # S8-A3: solo DELETE por fila
    "UPDATE wods.wod_movements SET reps = reps",  # S8-A3: se reemplaza, no se edita
    "DELETE FROM results.wod_results",  # S8-B1: los resultados no se borran
    "TRUNCATE results.wod_results",  # S8-B1
    "UPDATE results.wod_results SET source = source",  # S8-B1: columna sin UPDATE
    "UPDATE results.wod_results SET load_g = load_g",  # S8-B1
    "UPDATE results.wod_results SET supersedes_id = supersedes_id",  # S8-B1
    "UPDATE results.wod_results SET recorded_by = recorded_by",  # S10-C2: quién registró
    "DELETE FROM athletes.body_metrics",  # S9-A1: las medidas no se borran
    "TRUNCATE athletes.body_metrics",  # S9-A1
    "UPDATE athletes.body_metrics SET measured_on = measured_on",  # S9-A1: columna sin UPDATE
    "UPDATE athletes.body_metrics SET member_id = member_id",  # S9-A1
    "UPDATE athletes.body_metrics SET recorded_by = recorded_by",  # S9-A1
    "UPDATE athletes.body_metrics SET created_by = created_by",  # S9-A1
    "DELETE FROM athletes.personal_records",  # S9-B1: los récords no se borran
    "TRUNCATE athletes.personal_records",  # S9-B1
    "UPDATE athletes.personal_records SET value_g = value_g",  # S9-B1: columna sin UPDATE
    "UPDATE athletes.personal_records SET member_id = member_id",  # S9-B1
    "UPDATE athletes.personal_records SET source = source",  # S9-B1
    "UPDATE athletes.personal_records SET result_id = result_id",  # S9-B1
    "UPDATE athletes.personal_records SET achieved_on = achieved_on",  # S9-B1
    "UPDATE athletes.personal_records SET created_by = created_by",  # S9-B1
    # S5-D256: UPDATE por columna en avisos y preferencias de canal (V8).
    "UPDATE notifications.notifications SET rendered_body = 'x'",
    "UPDATE notifications.notifications SET rendered_subject = 'x'",
    "UPDATE notifications.notifications SET member_id = member_id",
    "UPDATE notifications.notifications SET membership_id = membership_id",
    "UPDATE notifications.notifications SET channel = 'email'",
    "UPDATE notifications.notifications SET rule_id = rule_id",
    "UPDATE notifications.notifications SET target_date = target_date",
    "UPDATE notifications.notifications SET attempts = 0",
    "UPDATE notifications.notifications SET last_error = NULL",
    "UPDATE notifications.notifications SET created_by = created_by",
    "UPDATE members.member_channel_preferences SET member_id = member_id",
    "UPDATE members.member_channel_preferences SET channel = 'email'",
    "UPDATE members.member_channel_preferences SET created_by = created_by",
    "UPDATE audit.audit_log SET action = 'x'",
    "UPDATE audit.verifications SET ok = false",
    "INSERT INTO audit.signatures (id) VALUES (gen_random_uuid())",  # S6-A1: el api solo verifica
    "UPDATE audit.signatures SET algorithm = 'Ed25519'",  # S6-A1
    "DELETE FROM audit.signatures",  # S6-A1
    "TRUNCATE audit.signatures",  # S6-A1
    "SELECT count(*) FROM crypto.backup_signatures",  # S10-G2: el api no lee ni firma respaldos
    "INSERT INTO crypto.backup_signatures (id) VALUES (gen_random_uuid())",  # S10-G2
    "UPDATE crypto.backup_signatures SET algorithm = 'Ed25519'",  # S10-G2
    "DELETE FROM crypto.backup_signatures",  # S10-G2
    "TRUNCATE crypto.backup_signatures",  # S10-G2
    "UPDATE crypto.crypto_keys SET public_key = 'x'",  # S6-D81: inmutable
    "UPDATE crypto.crypto_keys SET provider = 'openbao'",  # S6-R1: solo estado y su rastro
    "UPDATE crypto.crypto_keys SET wrapped_material = '\x02'",  # S6-R1
    "UPDATE crypto.crypto_keys SET version = 9",  # S6-R1
    "UPDATE crypto.crypto_keys SET data_class = 'x.y'",  # S6-R1
    "UPDATE crypto.crypto_keys SET wrap_algorithm = 'A256GCMKW'",  # S10-K1: no es del api
    "UPDATE crypto.crypto_keys SET wrap_key_id = gen_random_uuid()",  # S10-K1
    "UPDATE crypto.crypto_jobs SET kind = 'rewrap'",  # S6-R1: kind y data_class fijos
    "UPDATE crypto.crypto_jobs SET data_class = 'x.y'",  # S6-R1
    "UPDATE crypto.crypto_jobs SET total = 1",  # S6-R1: el total no lo cambia el api
    "DELETE FROM crypto.crypto_jobs",  # S6-R1
    "TRUNCATE crypto.crypto_jobs",  # S6-R1
    "UPDATE crypto.crypto_ops SET result = 'error'",
    "UPDATE payments.payments SET amount_cop = 1",
    "UPDATE payments.payments SET registered_by = created_by",
    "UPDATE auth.users SET member_id = member_id",
    "UPDATE auth.users SET is_active = is_active",
    "UPDATE auth.users SET created_by = created_by",
    "UPDATE memberships.memberships SET agreed_price_cop = 1",
    "UPDATE memberships.memberships SET member_id = member_id",
    "UPDATE public.alembic_version SET version_num = 'x'",
    "INSERT INTO public.alembic_version (version_num) VALUES ('x')",
    "INSERT INTO worker.job_runs (id) VALUES (gen_random_uuid())",
    "UPDATE worker.job_runs SET result = 'ok'",
    "CREATE TABLE public.x()",
    "CREATE TABLE members.x()",
    "CREATE SCHEMA ataque",
    "CREATE ROLE intruso",
    "ALTER TABLE members.members ADD COLUMN x int",
    "DROP TABLE members.members",
    "CREATE EXTENSION IF NOT EXISTS pgcrypto",
]


@pytest.mark.parametrize("sentencia", PROHIBIDAS_API)
def test_apex_api_no_puede(apex_roles: RolesDb, sentencia: str) -> None:
    error = intentar(como(apex_roles, "apex_api"), sentencia)
    assert error is not None, f"debía fallar: {sentencia}"
    assert error.sqlstate == PRIVACION, f"{sentencia}: {error.sqlstate} {error}"


PROHIBIDAS_WORKER = [
    "INSERT INTO members.push_subscriptions (id) VALUES (gen_random_uuid())",  # S10-D2
    "DELETE FROM members.push_subscriptions",  # S10-D2: la baja es lógica
    "TRUNCATE members.push_subscriptions",  # S10-D2
    "UPDATE members.push_subscriptions SET endpoint = endpoint",  # S10-D2
    "UPDATE members.push_subscriptions SET p256dh = p256dh",  # S10-D2
    "UPDATE members.push_subscriptions SET auth = auth",  # S10-D2
    "UPDATE members.push_subscriptions SET member_id = member_id",  # S10-D2
    "UPDATE members.push_subscriptions SET user_agent = user_agent",  # S10-D2
    "UPDATE members.members SET updated_at = now()",
    "INSERT INTO notifications.notification_templates (id) VALUES (gen_random_uuid())",  # S5-B6
    "INSERT INTO notifications.notification_rules (id) VALUES (gen_random_uuid())",  # S5-B6
    "UPDATE notifications.notification_templates SET name = 'x'",  # S5-B6: `notify` no siembra
    "UPDATE notifications.notification_rules SET is_active = false",  # S5-B6
    "UPDATE notifications.notifications SET rendered_body = 'x'",  # S5-B7: sin reescribir
    "UPDATE notifications.notifications SET channel = 'email'",  # S5-B7: el canal no cambia
    "UPDATE notifications.notifications SET member_id = member_id",  # S5-B7
    "DELETE FROM notifications.notifications",  # S5-B7
    "UPDATE members.members SET first_name = 'x'",
    "UPDATE members.members SET deleted_at = now()",
    "UPDATE memberships.memberships SET end_date = end_date",
    "UPDATE memberships.memberships SET classes_remaining = 0",
    "SELECT count(*) FROM attachments.attachments",  # S6-C1: el worker no lee adjuntos
    "INSERT INTO classes.class_slots (id) VALUES (gen_random_uuid())",  # S7-A2: solo lee
    "UPDATE classes.class_slots SET is_active = false",  # S7-A2
    "UPDATE classes.class_sessions SET status = 'cancelled'",  # S7-B1: el worker solo inserta
    "SELECT count(*) FROM classes.attendance",  # S7-C1: el worker no lee asistencia
    "INSERT INTO classes.attendance (id) VALUES (gen_random_uuid())",  # S7-C1
    "DELETE FROM classes.class_sessions",  # S7-B1
    "SELECT count(*) FROM wods.movements",  # S8-A1: el worker no ve el esquema `wods`
    "INSERT INTO wods.movements (id) VALUES (gen_random_uuid())",  # S8-A1
    "SELECT count(*) FROM wods.benchmarks",  # S8-A2: el worker no ve el esquema `wods`
    "SELECT count(*) FROM wods.wods",  # S8-A3: el worker no ve el esquema `wods`
    "SELECT count(*) FROM wods.wod_movements",  # S8-A3
    "SELECT count(*) FROM results.wod_results",  # S8-B1: el worker no ve `results`
    "INSERT INTO results.wod_results (id) VALUES (gen_random_uuid())",  # S8-B1
    "SELECT count(*) FROM athletes.body_metrics",  # S9-A1: el worker no ve el esquema `athletes`
    "INSERT INTO athletes.body_metrics (id) VALUES (gen_random_uuid())",  # S9-A1
    "SELECT count(*) FROM athletes.personal_records",  # S9-B1: el worker no ve `athletes`
    "INSERT INTO athletes.personal_records (id) VALUES (gen_random_uuid())",  # S9-B1
    "SELECT count(*) FROM payments.payments",
    "SELECT document FROM members.members",
    "SELECT count(*) FROM auth.refresh_tokens",
    "INSERT INTO members.members (id) VALUES (gen_random_uuid())",
    "DELETE FROM worker.job_runs",
    "TRUNCATE worker.job_runs",
    "ALTER TABLE audit.audit_log DISABLE TRIGGER ALL",
    "SET session_replication_role = replica",
    "UPDATE audit.signatures SET algorithm = 'Ed25519'",  # S6-A1: append-only
    "DELETE FROM audit.signatures",  # S6-A1
    "TRUNCATE audit.signatures",  # S6-A1
    "UPDATE crypto.backup_signatures SET algorithm = 'Ed25519'",  # S10-G2: append-only
    "DELETE FROM crypto.backup_signatures",  # S10-G2
    "TRUNCATE crypto.backup_signatures",  # S10-G2
    "UPDATE crypto.crypto_keys SET public_key = 'x'",  # S6-D81: inmutable
    "UPDATE audit.audit_log SET action = 'x'",
    "CREATE TABLE public.x()",
]


@pytest.mark.parametrize("sentencia", PROHIBIDAS_WORKER)
def test_apex_worker_no_puede(apex_roles: RolesDb, sentencia: str) -> None:
    error = intentar(como(apex_roles, "apex_worker"), sentencia)
    assert error is not None, f"debía fallar: {sentencia}"
    assert error.sqlstate == PRIVACION, f"{sentencia}: {error.sqlstate} {error}"


def test_residual_d61_apex_api_puede_insertar_una_llave_decrypt_only_pero_no_cambiar_state(
    apex_roles: RolesDb,
) -> None:
    """Residual aceptado y documentado (S4B-D61 punto 4): `ensure_keys` exige `INSERT` en
    `crypto_keys`, así que se puede insertar una fila `decrypt_only` de una clase inexistente.
    Lo que no se puede es `UPDATE (state)`."""
    dsn = como(apex_roles, "apex_api")
    assert intentar(dsn, _crypto_key_insert()) is None
    error = intentar(dsn, _crypto_key_insert(), "UPDATE crypto.crypto_keys SET state = 'retired'")
    # S6-R1: `apex_api` ya tiene `UPDATE (state)`; lo frena la guarda de `0024` (sin job ni
    # fila nueva ni `retired` para el api), con `check_violation`, no el privilegio.
    assert error is not None and error.sqlstate == "23514"


def test_apex_api_no_inserta_en_job_runs(apex_roles: RolesDb) -> None:
    """S4B-D71 (L-3), parte del rol: el api solo lee `worker.job_runs`."""
    error = intentar(como(apex_roles, "apex_api"), _job_run_insert())
    assert error is not None and error.sqlstate == PRIVACION


# Clasificación y fallo cerrado ------------------------------------------------------------------


def _clasificadas_en_el_encabezado() -> set[str]:
    texto = (INFRA_DB / "grants.sql").read_text(encoding="utf-8")
    return set(re.findall(r"^--\s*clasificada:\s*([a-z_]+\.[a-z_0-9]+)\s*$", texto, re.MULTILINE))


def test_toda_tabla_de_la_base_esta_clasificada(apex_roles: RolesDb) -> None:
    filas = consultar(
        apex_roles.dsn(),
        "SELECT table_schema || '.' || table_name AS t FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' AND table_schema = ANY($1::text[])",
        list(ESQUEMAS),
    )
    tablas = {f["t"] for f in filas}
    assert tablas == set(PRIVILEGIOS), (
        f"tablas sin fila en la matriz o sobrantes: {sorted(tablas ^ set(PRIVILEGIOS))}"
    )
    assert _clasificadas_en_el_encabezado() == tablas, (
        "el encabezado de grants.sql debe listar `-- clasificada: esquema.tabla` de cada tabla"
    )


@pytest.fixture
def tabla_sin_clasificar(apex_roles: RolesDb) -> Iterator[None]:
    propietario(apex_roles, "CREATE TABLE members.sin_permiso()")
    try:
        yield
    finally:
        propietario(apex_roles, "DROP TABLE IF EXISTS members.sin_permiso")
        reaplicado = aplicar_archivo("apex_roles", "grants.sql")
        assert reaplicado.returncode == 0, reaplicado.stderr


def test_grants_falla_cerrado_con_una_tabla_sin_clasificar(
    apex_roles: RolesDb, tabla_sin_clasificar: None
) -> None:
    resultado = aplicar_archivo("apex_roles", "grants.sql")
    assert resultado.returncode != 0
    assert "tabla sin clasificar" in resultado.stderr
    assert "members.sin_permiso" in resultado.stderr


@pytest.mark.parametrize(
    ("nombre", "ddl"),
    [
        (
            "tabla en un esquema nuevo",
            ["CREATE SCHEMA esquema_nuevo", "CREATE TABLE esquema_nuevo.t()"],
        ),
        (
            "vista de un esquema de la aplicacion",
            ["CREATE VIEW members.vista_nueva AS SELECT 1 AS x"],
        ),
        ("secuencia en public", ["CREATE SEQUENCE public.secuencia_nueva"]),
    ],
)
def test_grants_falla_cerrado_con_objetos_fuera_de_la_lista_aunque_no_sean_tablas_conocidas(
    apex_roles: RolesDb, nombre: str, ddl: list[str]
) -> None:
    """DB-1 de la revisión: el recorrido cubre todo esquema que no sea del sistema y las vistas,
    vistas materializadas, secuencias y tablas foráneas, no solo `relkind` r/p en diez esquemas."""
    propietario(apex_roles, *ddl)
    try:
        resultado = aplicar_archivo("apex_roles", "grants.sql")
        assert resultado.returncode != 0, nombre
        assert "tabla sin clasificar" in resultado.stderr, nombre
    finally:
        propietario(
            apex_roles,
            "DROP SCHEMA IF EXISTS esquema_nuevo CASCADE",
            "DROP VIEW IF EXISTS members.vista_nueva",
            "DROP SEQUENCE IF EXISTS public.secuencia_nueva",
        )
        reaplicado = aplicar_archivo("apex_roles", "grants.sql")
        assert reaplicado.returncode == 0, reaplicado.stderr


def test_grants_no_se_queja_de_los_objetos_de_una_extension(apex_roles: RolesDb) -> None:
    """Los objetos de `btree_gist` viven en `public` y dependen de la extensión (deptype e)."""
    resultado = aplicar_archivo("apex_roles", "grants.sql")
    assert resultado.returncode == 0, resultado.stderr


def test_grants_es_idempotente(apex_roles: RolesDb) -> None:
    for _ in range(2):
        resultado = aplicar_archivo("apex_roles", "grants.sql")
        assert resultado.returncode == 0, resultado.stderr


def test_roles_es_idempotente_y_las_conexiones_siguen_funcionando(apex_roles: RolesDb) -> None:
    for _ in range(2):
        resultado = aplicar_archivo("apex_roles", "roles.sql")
        assert resultado.returncode == 0, resultado.stderr
    for rol in ROLES:
        assert intentar(como(apex_roles, rol), "SELECT 1") is None


def test_roles_sql_vuelve_a_fijar_la_contraseña_y_no_la_imprime(apex_roles: RolesDb) -> None:
    nuevas = {rol: f"{clave}-rotada" for rol, clave in CLAVES.items()}
    resultado = psql_en_db_test(
        "apex_roles",
        (INFRA_DB / "roles.sql").read_text(encoding="utf-8"),
        entorno=entorno_de_claves(nuevas),
    )
    try:
        assert resultado.returncode == 0, resultado.stderr
        salida = resultado.stdout + resultado.stderr
        assert all(clave not in salida for clave in (*CLAVES.values(), *nuevas.values()))

        async def viejo() -> None:
            await asyncpg.connect(apex_roles.dsn("apex_api"))

        with pytest.raises(asyncpg.InvalidPasswordError):
            asyncio.run(viejo())
    finally:
        restaurado = aplicar_archivo("apex_roles", "roles.sql")
        assert restaurado.returncode == 0, restaurado.stderr


def test_revoke_deja_el_cluster_sin_roles_es_idempotente_y_se_puede_reaplicar(
    apex_roles: RolesDb,
) -> None:
    try:
        for _ in range(2):  # apply -> revoke -> revoke
            resultado = aplicar_archivo("apex_roles", "revoke.sql")
            assert resultado.returncode == 0, resultado.stderr
        restantes = consultar(
            apex_roles.dsn(),
            "SELECT rolname FROM pg_roles WHERE rolname = ANY($1::text[])",
            list(ROLES),
        )
        assert restantes == []
        with pytest.raises(asyncpg.PostgresError):
            asyncio.run(asyncpg.connect(apex_roles.dsn("apex_api")))
    finally:
        for archivo in ("roles.sql", "grants.sql"):  # ... -> apply
            reaplicado = aplicar_archivo("apex_roles", archivo)
            assert reaplicado.returncode == 0, reaplicado.stderr
    for rol in ROLES:
        assert intentar(como(apex_roles, rol), "SELECT 1") is None


# Archivos de infra/db (estáticos) --------------------------------------------------------------


def _leer(nombre: str) -> str:
    ruta = INFRA_DB / nombre
    assert ruta.is_file(), f"no existe infra/db/{nombre}"
    return ruta.read_text(encoding="utf-8")


def test_roles_sql_usa_getenv_gexec_y_no_registra_contraseñas() -> None:
    texto = _leer("roles.sql")
    for ancla in ("\\getenv", "\\gexec", "%L"):
        assert ancla in texto, ancla
    for variable in ("APEX_API_DB_PASSWORD", "APEX_WORKER_DB_PASSWORD", "APEX_BACKUP_DB_PASSWORD"):
        assert variable in texto
    inicio = texto.split("CREATE ROLE", 1)[0].split("ALTER ROLE", 1)[0]
    assert "log_min_error_statement = panic" in inicio
    assert "log_statement = 'none'" in inicio
    for atributo in (
        "NOSUPERUSER",
        "NOCREATEDB",
        "NOCREATEROLE",
        "NOINHERIT",
        "NOBYPASSRLS",
        "LOGIN",
    ):
        assert atributo in texto, atributo
    assert "CONNECTION LIMIT" in texto and "statement_timeout" in texto
    assert not re.search(r"PASSWORD\s+'[^']", texto), "ninguna contraseña literal"


def test_grants_sql_es_sql_puro_con_fallo_cerrado_y_sin_default_privileges() -> None:
    texto = _leer("grants.sql")
    assert "ALTER DEFAULT PRIVILEGES" not in texto
    assert "RAISE EXCEPTION" in texto and "tabla sin clasificar" in texto
    assert re.search(r"REVOKE\s+ALL\s+ON\s+DATABASE\s+.*FROM\s+PUBLIC", texto, re.IGNORECASE)
    assert re.search(
        r"REVOKE\s+CREATE\s+ON\s+SCHEMA\s+public\s+FROM\s+PUBLIC", texto, re.IGNORECASE
    )
    assert "pg_read_all_data" in texto
    assert not re.search(r"GRANT\s+[^;]*\bTO\s+PUBLIC\b", texto, re.IGNORECASE)
    assert not re.search(
        r"GRANT\s+[^;]*\b(TRUNCATE|TRIGGER|REFERENCES|ALL)\b[^;]*\bTO\s+apex_", texto, re.IGNORECASE
    )
    assert "\\getenv" not in texto, "las contraseñas son de roles.sql"


def _tablas_del_array_final() -> set[str]:
    texto = _leer("grants.sql")
    patron = r"clasificadas\s+constant\s+text\[\]\s*:=\s*ARRAY\[(.*?)\];"
    bloque = re.search(patron, texto, re.DOTALL)
    assert bloque is not None, "grants.sql debe declarar el ARRAY `clasificadas` del bloque final"
    return set(re.findall(r"'([a-z_]+\.[a-z_0-9]+)'", bloque.group(1)))


def _tablas_con_grant() -> set[str]:
    texto = _leer("grants.sql")
    esquemas = "|".join(ESQUEMAS)
    tablas: set[str] = set()
    for grant in re.findall(r"^GRANT\s+(?!USAGE|CONNECT|pg_read_all_data)[^;]*?;", texto, re.M):
        destino = re.split(r"\bON\b", grant, maxsplit=1)[1].split(" TO ")[0]
        tablas |= set(re.findall(rf"\b((?:{esquemas})\.[a-z_0-9]+)\b", destino))
    return tablas


def test_las_tres_listas_de_tablas_de_grants_sql_coinciden() -> None:
    """S4B-D201: matriz (`-- clasificada:`), ARRAY del DO final y GRANTs son el mismo conjunto."""
    array = _tablas_del_array_final()
    assert len(array) == len(PRIVILEGIOS)
    assert array == _clasificadas_en_el_encabezado(), "ARRAY != líneas `-- clasificada:`"
    assert array == _tablas_con_grant(), "ARRAY != tablas con GRANT"
    assert array == set(PRIVILEGIOS), "grants.sql != la matriz ejecutable de esta prueba"


def test_apply_sh_cuenta_las_tablas_del_array_que_valida_no_los_comentarios() -> None:
    texto = _leer("apply.sh")
    assert "-- clasificada" not in texto, "el conteo no puede salir de los comentarios"
    assert "clasificadas constant" in texto, "el conteo debe leerse del ARRAY del DO final"


def test_revoke_sql_es_idempotente_por_construccion() -> None:
    texto = _leer("revoke.sql")
    assert "DROP OWNED BY" in texto
    assert re.search(r"DROP\s+ROLE\s+IF\s+EXISTS", texto, re.IGNORECASE)
    assert "IF EXISTS" in texto
    for rol in ROLES:
        assert rol in texto


# Grants por columna de S5-W0-3 (S5-D34, D202, D203, D204) --------------------------------------


@pytest.fixture(scope="module")
def membresia_base(apex_roles: RolesDb, filas_base: dict[str, str]) -> str:
    """Una membresía real (como propietario) para ejercitar el `INSERT` de pagos."""
    membresia = str(uuid4())
    propietario(
        apex_roles,
        "INSERT INTO memberships.memberships (id, created_by, member_id, plan_id, "  # noqa: S608
        f"agreed_price_cop, start_date, end_date, status) VALUES ('{membresia}', '{SYSTEM}', "
        f"'{filas_base['socio']}', '{filas_base['plan']}', 100000, current_date, "
        "current_date + 30, 'active')",
    )
    return membresia


def _pago_insert(
    filas: dict[str, str], membresia: str, extra_cols: str = "", extra: str = ""
) -> str:
    return (
        "INSERT INTO payments.payments (id, created_by, membership_id, member_id, amount_cop, "  # noqa: S608
        f"method, paid_at, registered_by{extra_cols}) VALUES ('{uuid4()}', '{SYSTEM}', "
        f"'{membresia}', '{filas['socio']}', 100000, 'cash', now(), '{SYSTEM}'{extra})"
    )


def _columnas(apex: RolesDb, tabla: str) -> list[str]:
    return [
        f["column_name"]
        for f in consultar(
            apex.dsn(),
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema || '.' || table_name = $1 ORDER BY ordinal_position",
            tabla,
        )
    ]


def _con_privilegio_de_columna(apex: RolesDb, rol: str, tabla: str, verbo: str) -> set[str]:
    return {
        c
        for c in _columnas(apex, tabla)
        if consultar(
            apex.dsn(),
            "SELECT has_column_privilege($1, $2, $3, $4) AS v",
            rol,
            tabla,
            c,
            verbo,
        )[0]["v"]
    }


def test_s10_k1_las_columnas_de_envoltura_se_insertan_se_leen_y_no_se_actualizan(
    apex_roles: RolesDb,
) -> None:
    """S10-K1: `wrap_algorithm` y `wrap_key_id` entran en el `INSERT` del api (privilegio de tabla),
    el worker las lee y ninguno de los dos las actualiza (`UPDATE` por columna)."""
    insert = (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        "provider, version, state, wrapped_material, wrap_algorithm, wrap_key_id) VALUES "
        f"('{uuid4()}', '{SYSTEM}', 'encrypt', 'prueba.cero_k', 'A256GCM', 'local', 1, "
        "'decrypt_only', '\\x6170787731', 'A256GCMKW', NULL)"
    )
    assert intentar(como(apex_roles, "apex_api"), insert) is None
    lectura = "SELECT wrap_algorithm, wrap_key_id FROM crypto.crypto_keys"
    assert intentar(como(apex_roles, "apex_worker"), lectura) is None
    for rol in ("apex_api", "apex_worker"):
        actualizables = _con_privilegio_de_columna(apex_roles, rol, "crypto.crypto_keys", "UPDATE")
        assert not {"wrap_algorithm", "wrap_key_id"} & actualizables, rol
        for columna in ("wrap_algorithm", "wrap_key_id"):
            error = intentar(
                como(apex_roles, rol),
                f"UPDATE crypto.crypto_keys SET {columna} = {columna}",  # noqa: S608
            )
            assert error is not None and error.sqlstate == PRIVACION, f"{rol} {columna}: {error}"


def test_apex_worker_lee_crypto_keys(apex_roles: RolesDb) -> None:
    """S5-D34: el worker descifra los avisos (`notify`), así que lee `crypto.crypto_keys`."""
    dsn = como(apex_roles, "apex_worker")
    assert intentar(dsn, "SELECT count(*) FROM crypto.crypto_keys") is None
    assert intentar(dsn, "SELECT id, state, wrapped_material FROM crypto.crypto_keys") is None
    privilegios = {
        verbo: consultar(
            apex_roles.dsn(),
            "SELECT has_table_privilege('apex_worker', 'crypto.crypto_keys', $1) AS v",
            verbo,
        )[0]["v"]
        for verbo in ("SELECT", "INSERT", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES")
    }
    assert privilegios == {
        "SELECT": True,
        "INSERT": False,
        "DELETE": False,
        "TRUNCATE": False,
        "TRIGGER": False,
        "REFERENCES": False,
    }
    assert (
        _con_privilegio_de_columna(apex_roles, "apex_worker", "crypto.crypto_keys", "UPDATE")
        == set()
    )


def test_apex_worker_lee_members_solo_por_columna(apex_roles: RolesDb) -> None:
    """S5-D34 / D204: el worker ve `phone` y `email` (blobs cifrados) y lo mínimo de la ficha,
    nunca `document`, `birth_date` ni `emergency_contact`."""
    con_select = _con_privilegio_de_columna(apex_roles, "apex_worker", "members.members", "SELECT")
    assert con_select == set(COLUMNAS_WORKER_MEMBERS)
    dsn = como(apex_roles, "apex_worker")
    assert intentar(dsn, "SELECT count(*) FROM members.members") is None
    columnas = ", ".join(COLUMNAS_WORKER_MEMBERS)
    assert intentar(dsn, f"SELECT {columnas} FROM members.members") is None  # noqa: S608


@pytest.mark.parametrize("columna", ["document", "document_idx", "birth_date", "emergency_contact"])
def test_apex_worker_no_puede_leer_las_columnas_sensibles_de_members(
    apex_roles: RolesDb, columna: str
) -> None:
    if columna not in _columnas(apex_roles, "members.members"):
        pytest.skip(f"members.members no tiene la columna {columna}")
    error = intentar(como(apex_roles, "apex_worker"), f"SELECT {columna} FROM members.members")  # noqa: S608
    assert error is not None and error.sqlstate == PRIVACION, columna


def test_select_document_como_apex_worker_falla_y_select_estrella_tambien(
    apex_roles: RolesDb,
) -> None:
    dsn = como(apex_roles, "apex_worker")
    for sentencia in ("SELECT document FROM members.members", "SELECT * FROM members.members"):
        error = intentar(dsn, sentencia)
        assert error is not None and error.sqlstate == PRIVACION, sentencia


def test_apex_api_hace_update_en_auth_users_solo_de_las_columnas_del_inventario(
    apex_roles: RolesDb,
) -> None:
    """S5-D203: las columnas que `modules/auth` asigna (más `updated_at` por `onupdate`)."""
    con_update = _con_privilegio_de_columna(apex_roles, "apex_api", "auth.users", "UPDATE")
    assert con_update == set(COLUMNAS_API_USERS_UPDATE)
    dsn = como(apex_roles, "apex_api")
    asignaciones = ", ".join(f"{c} = {c}" for c in COLUMNAS_API_USERS_UPDATE)
    assert intentar(dsn, f"UPDATE auth.users SET {asignaciones} WHERE false") is None  # noqa: S608


@pytest.mark.parametrize("columna", ["id", "created_at", "created_by", "member_id", "is_active"])
def test_apex_api_no_puede_actualizar_las_columnas_fijas_de_auth_users(
    apex_roles: RolesDb, columna: str
) -> None:
    error = intentar(
        como(apex_roles, "apex_api"),
        f"UPDATE auth.users SET {columna} = {columna} WHERE false",  # noqa: S608
    )
    assert error is not None and error.sqlstate == PRIVACION, columna


def test_apex_api_inserta_pagos_por_columna_sin_las_de_anulacion(
    apex_roles: RolesDb, filas_base: dict[str, str], membresia_base: str
) -> None:
    """S5-D202: `INSERT` solo de las columnas del alta; `void_reason`, `voided_by` y
    `voided_at` quedan fuera (el alta nunca anula)."""
    con_insert = _con_privilegio_de_columna(apex_roles, "apex_api", "payments.payments", "INSERT")
    assert con_insert == set(COLUMNAS_API_PAYMENTS_INSERT)
    assert not con_insert & {"void_reason", "voided_by", "voided_at"}
    dsn = como(apex_roles, "apex_api")
    assert intentar(dsn, _pago_insert(filas_base, membresia_base)) is None
    assert intentar(dsn, _pago_insert(filas_base, membresia_base, ", voided", ", false")) is None


@pytest.mark.parametrize(
    ("columnas", "valores"),
    [
        (", void_reason", ", 'x'"),
        (", voided_by", f", '{SYSTEM}'"),
        (", voided_at", ", now()"),
    ],
    ids=["void_reason", "voided_by", "voided_at"],
)
def test_un_insert_de_pago_con_columnas_de_anulacion_falla_por_privilegio(
    apex_roles: RolesDb,
    filas_base: dict[str, str],
    membresia_base: str,
    columnas: str,
    valores: str,
) -> None:
    error = intentar(
        como(apex_roles, "apex_api"), _pago_insert(filas_base, membresia_base, columnas, valores)
    )
    assert error is not None and error.sqlstate == PRIVACION, error


def test_un_insert_de_pago_con_voided_true_falla(
    apex_roles: RolesDb, filas_base: dict[str, str], membresia_base: str
) -> None:
    """Sin `void_reason`, `voided_by` ni `voided_at` el `CHECK void_coherent` lo rechaza."""
    error = intentar(
        como(apex_roles, "apex_api"),
        _pago_insert(filas_base, membresia_base, ", voided", ", true"),
    )
    assert error is not None, "un pago nacido anulado no debe poder insertarse"
    assert error.sqlstate in {"23514", PRIVACION}, error


def test_apex_api_conserva_el_update_de_anulacion_de_pagos(apex_roles: RolesDb) -> None:
    con_update = _con_privilegio_de_columna(apex_roles, "apex_api", "payments.payments", "UPDATE")
    assert con_update == {"voided", "void_reason", "voided_by", "voided_at", "updated_at"}


def _columnas_de_grants_sql() -> dict[tuple[str, str, str], set[str]]:
    """`{(verbo, tabla, rol): columnas}` de cada `GRANT <verbo> (cols) ON <tabla> TO <rol>`."""
    texto = _leer("grants.sql")
    patron = r"GRANT\s+(SELECT|INSERT|UPDATE)\s*\(([^)]*)\)\s+ON\s+([a-z_]+\.[a-z_]+)\s+TO\s+(\w+)"
    salida: dict[tuple[str, str, str], set[str]] = {}
    for verbo, columnas, tabla, rol in re.findall(patron, texto, re.IGNORECASE):
        salida[(verbo.upper(), tabla, rol)] = {c.strip() for c in columnas.split(",") if c.strip()}
    return salida


def test_las_listas_de_columnas_coinciden_en_el_plan_grants_sql_y_la_base(
    apex_roles: RolesDb,
) -> None:
    """Las tres fuentes de verdad de cada lista por columna: la constante de esta prueba (el
    plan S5-D202..D204), el `GRANT` de `grants.sql` y lo que la base reporta."""
    esperadas = {
        ("SELECT", "members.members", "apex_worker"): set(COLUMNAS_WORKER_MEMBERS),
        ("UPDATE", "auth.users", "apex_api"): set(COLUMNAS_API_USERS_UPDATE),
        ("INSERT", "payments.payments", "apex_api"): set(COLUMNAS_API_PAYMENTS_INSERT),
        ("INSERT", "athletes.body_metrics", "apex_api"): set(COLUMNAS_API_BODY_METRICS_INSERT),
        ("UPDATE", "athletes.body_metrics", "apex_api"): set(COLUMNAS_API_BODY_METRICS_UPDATE),
        ("INSERT", "athletes.personal_records", "apex_api"): set(
            COLUMNAS_API_PERSONAL_RECORDS_INSERT
        ),
        ("UPDATE", "athletes.personal_records", "apex_api"): set(
            COLUMNAS_API_PERSONAL_RECORDS_UPDATE
        ),
        ("UPDATE", "notifications.notifications", "apex_api"): set(
            COLUMNAS_API_NOTIFICATIONS_UPDATE
        ),
        ("UPDATE", "members.member_channel_preferences", "apex_api"): set(
            COLUMNAS_API_CHANNEL_PREFS_UPDATE
        ),
        ("UPDATE", "members.push_subscriptions", "apex_api"): set(
            COLUMNAS_API_PUSH_SUBSCRIPTIONS_UPDATE
        ),
        ("UPDATE", "members.push_subscriptions", "apex_worker"): set(
            COLUMNAS_WORKER_PUSH_SUBSCRIPTIONS_UPDATE
        ),
        ("UPDATE", "crypto.crypto_jobs", "apex_api"): set(COLUMNAS_API_JOBS_UPDATE),  # S6-R1
        ("UPDATE", "crypto.crypto_keys", "apex_api"): set(COLUMNAS_API_KEYS_UPDATE),  # S6-R1
    }
    en_grants = _columnas_de_grants_sql()
    for clave, columnas in esperadas.items():
        assert en_grants.get(clave) == columnas, f"grants.sql != plan en {clave}"
        verbo, tabla, rol = clave
        assert _con_privilegio_de_columna(apex_roles, rol, tabla, verbo) == columnas, clave


def test_el_privilegio_de_tabla_completa_ya_no_existe_donde_se_paso_a_columnas(
    apex_roles: RolesDb,
) -> None:
    pendientes = {
        ("apex_worker", "members.members", "SELECT"),
        ("apex_api", "auth.users", "UPDATE"),
        ("apex_api", "payments.payments", "INSERT"),
        ("apex_api", "notifications.notifications", "UPDATE"),
        ("apex_api", "members.member_channel_preferences", "UPDATE"),
        ("apex_api", "members.push_subscriptions", "UPDATE"),  # S10-D2
        ("apex_worker", "members.push_subscriptions", "UPDATE"),  # S10-D2
        ("apex_api", "crypto.crypto_jobs", "UPDATE"),  # S6-R1
        ("apex_api", "crypto.crypto_keys", "UPDATE"),  # S6-R1
    }
    con_tabla = [
        (rol, tabla, verbo)
        for rol, tabla, verbo in sorted(pendientes)
        if consultar(
            apex_roles.dsn(), "SELECT has_table_privilege($1, $2, $3) AS v", rol, tabla, verbo
        )[0]["v"]
    ]
    assert con_tabla == [], f"siguen con privilegio de tabla completa: {con_tabla}"


# --- S5-W0-4: `apex_owner` NOSUPERUSER (S5-D6, D62, D89, D101; M-12; S4B-D206) -------------------
# `infra/db/initdb/10-apex-owner.sh` es un script de `docker-entrypoint-initdb.d`: en el contenedor
# `db` lee APEX_OWNER_DB_PASSWORD, POSTGRES_USER y POSTGRES_DB de su entorno y habla con el socket
# local como el superusuario del arranque. Aqui se ejecuta con `docker exec -i ... bash -s` contra
# `db_test`, apuntando POSTGRES_DB a `apex_roles`. El nombre del rol y la variable son contrato.

OWNER = "apex_owner"
CLAVE_OWNER = "owner-prueba-0123456789-abc"  # no es un secreto: solo vive en db_test
BASE_MIG = "apex_owner_mig"
SCRIPT_OWNER = INFRA_DB / "initdb" / "10-apex-owner.sh"
ESQUEMAS_APP = tuple(e for e in ESQUEMAS if e != "public")


class _Salida:
    def __init__(self, returncode: int, stderr: str) -> None:
        self.returncode = returncode
        self.stderr = stderr


def _correr_script_owner(base: str, clave: str = CLAVE_OWNER) -> Any:
    """Ejecuta 10-apex-owner.sh dentro de db_test, como lo haria initdb en el contenedor `db`."""
    import subprocess

    from tests.migrations.conftest import CONTENEDOR

    assert SCRIPT_OWNER.is_file(), f"no existe {SCRIPT_OWNER}"
    orden = ["docker", "exec", "-i"]
    orden += ["-e", f"APEX_OWNER_DB_PASSWORD={clave}", "-e", f"POSTGRES_DB={base}"]
    orden += [CONTENEDOR, "bash", "-s"]
    proceso = subprocess.run(  # noqa: S603
        orden,
        # En bytes: con text=True Windows convertiria los saltos a CRLF y bash rechazaria el script.
        input=SCRIPT_OWNER.read_bytes().replace(bytes([13, 10]), bytes([10])),
        capture_output=True,
        timeout=120,
        check=False,
    )
    return _Salida(proceso.returncode, proceso.stderr.decode("utf-8", "replace"))


def _dsn_owner(apex: RolesDb, base: str) -> str:
    return f"postgresql://{OWNER}:{CLAVE_OWNER}@{apex.host}:{apex.port}/{base}"


@pytest.fixture(scope="module")
def apex_owner(apex_roles: RolesDb) -> Iterator[RolesDb]:
    """`apex_owner` creado por el script real de initdb sobre `apex_roles`."""
    resultado = _correr_script_owner(apex_roles.nombre)
    assert resultado.returncode == 0, (
        f"10-apex-owner.sh salio con {resultado.returncode}: {resultado.stderr[:300]}"
    )
    yield apex_roles
    psql_en_db_test(
        apex_roles.nombre,
        f"ALTER DATABASE {apex_roles.nombre} OWNER TO {apex_roles.propietario};"
        f"DROP OWNED BY {OWNER};",
    )
    psql_en_db_test("postgres", f"DROP ROLE IF EXISTS {OWNER}")


def _como_owner(apex: RolesDb, sql: str) -> Any:
    """Ejecuta `sql` como apex_owner; devuelve el error de Postgres o 'ok'."""

    async def correr() -> Any:
        conexion = await asyncpg.connect(_dsn_owner(apex, apex.nombre))
        try:
            await conexion.execute(sql)
            return "ok"
        except asyncpg.exceptions.PostgresError as exc:
            return exc
        finally:
            await conexion.close()

    return asyncio.run(correr())


def _consultar_como_admin(apex: RolesDb, sql: str, *args: Any) -> Any:
    async def correr() -> Any:
        conexion = await asyncpg.connect(apex.dsn())
        try:
            return await conexion.fetchrow(sql, *args)
        finally:
            await conexion.close()

    return asyncio.run(correr())


def test_apex_owner_no_es_superusuario_ni_crea_roles_ni_bases(apex_owner: RolesDb) -> None:
    fila = _consultar_como_admin(
        apex_owner,
        "SELECT rolsuper, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, "
        "rolbypassrls FROM pg_roles WHERE rolname = $1",
        OWNER,
    )
    assert fila is not None, "apex_owner no existe"
    assert fila["rolsuper"] is False
    assert fila["rolcreaterole"] is False
    assert fila["rolcreatedb"] is False
    assert fila["rolcanlogin"] is True
    assert fila["rolreplication"] is False
    assert fila["rolbypassrls"] is False


def test_apex_owner_es_el_propietario_de_la_base(apex_owner: RolesDb) -> None:
    fila = _consultar_como_admin(
        apex_owner,
        "SELECT datdba::regrole::text AS duenio FROM pg_database WHERE datname = $1",
        apex_owner.nombre,
    )
    assert fila is not None and fila["duenio"] == OWNER


def test_apex_owner_no_puede_cambiar_session_replication_role(apex_owner: RolesDb) -> None:
    error = _como_owner(apex_owner, "SET session_replication_role = replica")
    assert not isinstance(error, str), "apex_owner pudo fijar session_replication_role"
    assert error.sqlstate == PRIVACION


def test_apex_owner_no_puede_hacer_copy_to_program(apex_owner: RolesDb) -> None:
    error = _como_owner(apex_owner, "COPY (SELECT 1) TO PROGRAM 'true'")
    assert not isinstance(error, str), "apex_owner pudo ejecutar COPY ... TO PROGRAM"
    assert error.sqlstate == PRIVACION


def test_public_no_da_create_a_public_ni_a_los_roles_de_aplicacion(apex_owner: RolesDb) -> None:
    # `public` es de pg_database_owner (PG15+): el dueno de la base conserva CREATE por serlo
    # (verificado en db_test); S5-D89 cierra el CREATE de PUBLIC y de los tres roles de aplicacion.
    resultado = {
        rol: _consultar_como_admin(
            apex_owner, "SELECT has_schema_privilege($1, 'public', 'CREATE') AS v", rol
        )["v"]
        for rol in ROLES
    }
    resultado["PUBLIC"] = _consultar_como_admin(
        apex_owner,
        "SELECT EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(n.nspacl) a "
        "WHERE n.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE') AS v",
    )["v"]
    assert resultado == {
        "apex_api": False,
        "apex_worker": False,
        "apex_backup": False,
        "PUBLIC": False,
    }


def test_el_script_de_initdb_no_registra_la_contrasena() -> None:
    # Como roles.sql: ni log_statement ni la sentencia de error pueden registrar la contrasena.
    texto = SCRIPT_OWNER.read_text(encoding="utf-8")
    assert "log_statement" in texto and "log_min_error_statement" in texto
    assert CLAVE_OWNER not in texto
    assert "set -x" not in texto
    assert "set -eu" in texto


def test_alembic_upgrade_head_como_apex_owner_sobre_base_vacia(apex_owner: RolesDb) -> None:
    """0001..0015 como propietario NO superusuario, incluido CREATE EXTENSION btree_gist.

    En PG16 btree_gist es una extension "trusted": el dueno de la base la instala sin ser
    superusuario (comprobado a mano en db_test, S5-D101). Si algun dia dejara de serlo, esta
    prueba falla en 0001 y W0-4 debe instalarla en 10-apex-owner.sh/roles.sql como bootstrap.
    """
    from alembic import command

    from tests.conftest import alembic_config_for

    async def preparar(sentencia: str) -> None:
        conexion = await asyncpg.connect(apex_owner.dsn().rsplit("/", 1)[0] + "/postgres")
        try:
            await conexion.execute(sentencia)
        finally:
            await conexion.close()

    asyncio.run(preparar(f"DROP DATABASE IF EXISTS {BASE_MIG} WITH (FORCE)"))
    asyncio.run(preparar(f"CREATE DATABASE {BASE_MIG} OWNER {OWNER}"))
    try:
        url = _dsn_owner(apex_owner, BASE_MIG).replace("postgresql://", "postgresql+asyncpg://", 1)
        command.upgrade(alembic_config_for(url), "head")

        async def duenios() -> Any:
            conexion = await asyncpg.connect(_dsn_owner(apex_owner, BASE_MIG))
            try:
                filas = await conexion.fetch(
                    "SELECT nspname, nspowner::regrole::text AS duenio FROM pg_namespace "
                    "WHERE nspname = ANY($1::text[])",
                    list(ESQUEMAS_APP),
                )
                version = await conexion.fetchval("SELECT version_num FROM public.alembic_version")
                return {f["nspname"]: f["duenio"] for f in filas}, version
            finally:
                await conexion.close()

        propietarios, version = asyncio.run(duenios())
        assert propietarios == {esquema: OWNER for esquema in ESQUEMAS_APP}
        assert version
    finally:
        asyncio.run(preparar(f"DROP DATABASE IF EXISTS {BASE_MIG} WITH (FORCE)"))


def test_revoke_sql_no_toca_a_apex_owner() -> None:
    # S5-D144: un DROP OWNED BY apex_owner borraria los esquemas de la aplicacion.
    sql = "\n".join(
        linea
        for linea in (INFRA_DB / "revoke.sql").read_text(encoding="utf-8").splitlines()
        if not linea.lstrip().startswith("--")
    )
    assert OWNER not in sql, "revoke.sql no puede nombrar a apex_owner fuera de comentarios"
    assert OWNER in (INFRA_DB / "revoke.sql").read_text(encoding="utf-8"), "falta el comentario"


def test_apex_owner_tiene_limite_de_conexiones_razonable(apex_owner: RolesDb) -> None:
    fila = _consultar_como_admin(
        apex_owner, "SELECT rolconnlimit FROM pg_roles WHERE rolname = $1", OWNER
    )
    assert fila is not None and fila["rolconnlimit"] == 5


def test_el_script_de_initdb_rechaza_el_valor_de_ejemplo(apex_roles: RolesDb) -> None:
    # Falla cerrado (salida 1) antes de tocar la base; no necesita que el rol exista.
    resultado = _correr_script_owner(apex_roles.nombre, "cambiar-esto")
    assert resultado.returncode == 1
    assert "cambiar-esto" in resultado.stderr


def test_grants_sql_nombra_el_esquema_attachments_en_las_cuatro_sentencias() -> None:
    """S6-C1 (S6-D25): `attachments` entra en el `REVOKE ... FROM PUBLIC` de tablas, secuencias y
    funciones y en el `GRANT USAGE ON SCHEMA`; sin el esquema, `apex_api` no podría usar la tabla
    nueva o `PUBLIC` conservaría privilegios sobre ella."""
    texto = _leer("grants.sql")
    revoke = r"^REVOKE ALL ON ALL {} IN SCHEMA ([^;]*?) FROM PUBLIC;"
    sentencias = {
        "REVOKE TABLES": revoke.format("TABLES"),
        "REVOKE SEQUENCES": revoke.format("SEQUENCES"),
        "REVOKE FUNCTIONS": revoke.format("FUNCTIONS"),
        "GRANT USAGE ON SCHEMA": r"^GRANT USAGE ON SCHEMA ([^;]*?) TO apex_api",
    }
    for nombre, patron in sentencias.items():
        encontrada = re.search(patron, texto, re.M)
        assert encontrada is not None, nombre
        esquemas = {e.strip() for e in encontrada.group(1).split(",")}
        assert "attachments" in esquemas, nombre


def test_attachments_apex_api_inserta_y_actualiza_key_id_y_apex_backup_lee(
    apex_roles: RolesDb,
) -> None:
    """S6-C1: privilegios de tabla y de columna reales de `attachments.attachments`."""
    dsn = apex_roles.dsn()
    tabla = "attachments.attachments"

    def verbo(rol: str, que: str) -> bool:
        return bool(
            consultar(dsn, "SELECT has_table_privilege($1, $2, $3) AS v", rol, tabla, que)[0]["v"]
        )

    def columna(rol: str, col: str) -> bool:
        return bool(
            consultar(
                dsn, "SELECT has_column_privilege($1, $2, $3, 'UPDATE') AS v", rol, tabla, col
            )[0]["v"]
        )

    assert verbo("apex_api", "SELECT") and verbo("apex_api", "INSERT")
    assert not verbo("apex_api", "DELETE") and not verbo("apex_api", "TRUNCATE")
    assert columna("apex_api", "key_id") and columna("apex_api", "updated_at")
    for prohibida in ("kind", "filename_random", "mime", "size_bytes", "sensitive", "owner_id"):
        assert not columna("apex_api", prohibida), prohibida
    assert not any(verbo("apex_worker", v) for v in ("SELECT", "INSERT", "DELETE", "TRUNCATE"))
    assert verbo("apex_backup", "SELECT") and not verbo("apex_backup", "INSERT")


# S9-A1 (S9-D18, P-ROL): el esquema `athletes` y sus 32 tablas clasificadas --------------------


def test_son_34_las_tablas_clasificadas_y_athletes_esta_entre_ellas() -> None:
    """P-ROL 5: 30 antes de `0042`, 31 con `athletes.body_metrics`, 32 con `0043`
    (`athletes.personal_records`), 33 con `0049` (`members.push_subscriptions`)."""
    assert len(PRIVILEGIOS) == 34  # 34 con `0053` (`crypto.backup_signatures`)
    assert "crypto.backup_signatures" in PRIVILEGIOS
    assert "members.push_subscriptions" in PRIVILEGIOS
    assert "athletes.body_metrics" in PRIVILEGIOS
    assert "athletes.personal_records" in PRIVILEGIOS


def test_grants_sql_nombra_el_esquema_athletes_en_las_cuatro_sentencias() -> None:
    texto = _leer("grants.sql")
    revoke = r"^REVOKE ALL ON ALL {} IN SCHEMA ([^;]*?) FROM PUBLIC;"
    sentencias = {
        "REVOKE TABLES": revoke.format("TABLES"),
        "REVOKE SEQUENCES": revoke.format("SEQUENCES"),
        "REVOKE FUNCTIONS": revoke.format("FUNCTIONS"),
        "GRANT USAGE ON SCHEMA": r"^GRANT USAGE ON SCHEMA ([^;]*?) TO apex_api",
    }
    for nombre, patron in sentencias.items():
        encontradas = list(re.finditer(patron, texto, re.M))
        assert encontradas, nombre
        esquemas = {e.strip() for m in encontradas for e in m.group(1).split(",")}
        assert "athletes" in esquemas, nombre
    # El worker no ve `athletes`: ninguna sentencia que le dé USAGE lo nombra (S9-A1, P-ROL).
    for m in re.finditer(r"^GRANT USAGE ON SCHEMA ([^;]*?) TO ([^;]*);", texto, re.M):
        if "apex_worker" in m.group(2):
            assert "athletes" not in {e.strip() for e in m.group(1).split(",")}
    assert "-- clasificada: athletes.body_metrics" in texto
    assert "-- clasificada: athletes.personal_records" in texto


def test_athletes_usage_para_apex_api_y_apex_backup_y_no_para_el_worker(
    apex_roles: RolesDb,
) -> None:
    def usage(rol: str) -> bool:
        return bool(
            consultar(
                apex_roles.dsn(), "SELECT has_schema_privilege($1, 'athletes', 'USAGE') AS v", rol
            )[0]["v"]
        )

    assert usage("apex_api") and usage("apex_backup")
    assert not usage("apex_worker")


def test_apex_api_inserta_medidas_por_columna_sin_voided(apex_roles: RolesDb) -> None:
    """S9-D31: el `INSERT` no incluye `voided_at` ni `voided_by`: una medición no nace anulada."""
    con_insert = _con_privilegio_de_columna(
        apex_roles, "apex_api", "athletes.body_metrics", "INSERT"
    )
    assert con_insert == set(COLUMNAS_API_BODY_METRICS_INSERT)
    assert not con_insert & {"voided_at", "voided_by"}


def test_ningun_rol_puede_borrar_ni_truncar_medidas(apex_roles: RolesDb) -> None:
    for rol in ROLES:
        for verbo in ("DELETE", "TRUNCATE"):
            tiene = consultar(
                apex_roles.dsn(),
                "SELECT has_table_privilege($1, 'athletes.body_metrics', $2) AS v",
                rol,
                verbo,
            )[0]["v"]
            assert not tiene, f"{rol} tiene {verbo} en athletes.body_metrics"


def test_apex_api_inserta_records_por_columna_sin_invalidated(apex_roles: RolesDb) -> None:
    """S9-D31: el `INSERT` no incluye ninguna `invalidated_*`: un récord no nace invalidado."""
    con_insert = _con_privilegio_de_columna(
        apex_roles, "apex_api", "athletes.personal_records", "INSERT"
    )
    assert con_insert == set(COLUMNAS_API_PERSONAL_RECORDS_INSERT)
    assert not {c for c in con_insert if c.startswith("invalidated_")}


def test_apex_api_actualiza_solo_la_invalidacion_y_updated_at(apex_roles: RolesDb) -> None:
    con_update = _con_privilegio_de_columna(
        apex_roles, "apex_api", "athletes.personal_records", "UPDATE"
    )
    assert con_update == set(COLUMNAS_API_PERSONAL_RECORDS_UPDATE)


def test_ningun_rol_puede_borrar_ni_truncar_records(apex_roles: RolesDb) -> None:
    for rol in ROLES:
        for verbo in ("DELETE", "TRUNCATE"):
            tiene = consultar(
                apex_roles.dsn(),
                "SELECT has_table_privilege($1, 'athletes.personal_records', $2) AS v",
                rol,
                verbo,
            )[0]["v"]
            assert not tiene, f"{rol} tiene {verbo} en athletes.personal_records"


def test_apex_backup_solo_lee_las_medidas_y_el_worker_nada(apex_roles: RolesDb) -> None:
    def tiene(rol: str, verbo: str) -> bool:
        return bool(
            consultar(
                apex_roles.dsn(),
                "SELECT has_table_privilege($1, 'athletes.body_metrics', $2) AS v",
                rol,
                verbo,
            )[0]["v"]
        )

    assert tiene("apex_backup", "SELECT") and not tiene("apex_backup", "INSERT")
    assert not any(tiene("apex_worker", v) for v in ("SELECT", "INSERT", "UPDATE"))


def test_apex_backup_solo_lee_los_records_y_el_worker_nada(apex_roles: RolesDb) -> None:
    def tiene(rol: str, verbo: str) -> bool:
        return bool(
            consultar(
                apex_roles.dsn(),
                "SELECT has_table_privilege($1, 'athletes.personal_records', $2) AS v",
                rol,
                verbo,
            )[0]["v"]
        )

    assert tiene("apex_backup", "SELECT") and not tiene("apex_backup", "INSERT")
    assert not any(tiene("apex_worker", v) for v in ("SELECT", "INSERT", "UPDATE"))


def test_s10_k2_apex_api_inserta_una_dek_ml_kem_y_no_cambia_su_wrap_key_id(
    apex_roles: RolesDb,
) -> None:
    """S10-K2: el trigger de referencia hace `FOR SHARE` sobre la `kem` con el privilegio de quien
    inserta; el api debe poder (UPDATE por columna) y no puede tocar `wrap_key_id` después."""
    kem_id, dek_id = uuid4(), uuid4()
    clase = "prueba.k_dos_grants"
    propietario(
        apex_roles,
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        "provider, version, state, wrapped_material, public_key) VALUES "
        f"('{kem_id}', '{SYSTEM}', 'kem', '{clase}', 'ML-KEM-768', 'local', 1, 'active', "
        f"convert_to('apxw1' || repeat('0', 40), 'UTF8'), repeat('A', 1580))",
    )
    insert = (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        "provider, version, state, wrapped_material, wrap_algorithm, wrap_key_id) VALUES "
        f"('{dek_id}', '{SYSTEM}', 'encrypt', '{clase}', 'A256GCM', 'local', 1, 'decrypt_only', "
        "(convert_to('apxk1', 'UTF8') || decode(repeat('00', 1168), 'hex')), 'ML-KEM-768', "
        f"'{kem_id}')"
    )
    assert intentar(como(apex_roles, "apex_api"), insert) is None
    cambio = f"UPDATE crypto.crypto_keys SET wrap_key_id = NULL WHERE id = '{dek_id}'"  # noqa: S608
    assert intentar(como(apex_roles, "apex_api"), cambio) is not None
