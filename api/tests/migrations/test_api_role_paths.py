"""Los caminos de escritura del api corren como `apex_api` sobre `apex_roles` (S5-W0-3; S5-D202).

Con el `INSERT` de `payments.payments` por columna (sin `void_reason`, `voided_by` ni
`voided_at`), el ORM no puede nombrar esas columnas al registrar un pago. Estas pruebas ejecutan
`payments.service.register` y `payments.service.void` (las funciones reales de `POST /payments`
y de la anulación) con una sesión conectada como `apex_api`.
Las filas se siembran como propietario; `apex_roles` se descarta al terminar la sesión.
"""

# ruff: noqa: S608
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import TypeVar
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus, inventory, rotate_job
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.keyring import configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoJob, CryptoKey
from app.core.crypto.provider import configure_provider
from app.modules.memberships import service as _memberships_service  # registra el gate  # noqa: F401
from app.modules.payments import service as payments_service
from tests.conftest import LIMPIAR_LLAVES
from tests.factories.triggers import disable_user_sql, rearm_always_sql
from tests.migrations._apoyo_notificaciones import consultar
from tests.migrations.conftest import RolesDb, url_por_rol
from tests.migrations.test_db_grants import propietario

T = TypeVar("T")
SYSTEM = str(SYSTEM_USER_ID)
USUARIO_ROTADOR = UUID("00000000-0000-0000-0000-0000000000f1")
LIMPIAR_JOBS_Y_LLAVES = (
    disable_user_sql("crypto.crypto_jobs"),
    "DELETE FROM crypto.crypto_jobs",
    rearm_always_sql("crypto.crypto_jobs"),
    *LIMPIAR_LLAVES,
)


def _blob(socio: UUID) -> str:
    return bus.encrypt("member.document", b"123456", bus.aad_for(socio), record_id=socio)


def _como_api[T](apex: RolesDb, trabajo: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async def correr() -> T:
        motor: AsyncEngine = create_async_engine(url_por_rol(apex, "apex_api"))
        try:
            fabrica = async_sessionmaker(motor, expire_on_commit=False)
            with actor_scope(SYSTEM_USER_ID):
                async with fabrica() as sesion:
                    resultado = await trabajo(sesion)
                    await sesion.commit()
                    return resultado
        finally:
            await motor.dispose()

    return asyncio.run(correr())


@pytest.fixture
def membresia_activa(apex_roles: RolesDb) -> UUID:
    """Un socio, un plan y una membresía `active` de 100000 COP sembrados como propietario."""
    socio, plan, membresia = str(uuid4()), str(uuid4()), str(uuid4())
    hoy = date.today()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        "document_idx, phone, phone_idx, email, email_idx) "
        f"VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Api', "
        f"'apx1.doc', 'idx-{socio}', 'apx1.fono', 'pidx-{socio}', 'apx1.correo', 'eidx-{socio}')",
        "INSERT INTO plans.plans (id, created_by, name, price_cop, kind, duration_days) "
        f"VALUES ('{plan}', '{SYSTEM}', 'Plan {plan}', 100000, 'days', 30)",
        "INSERT INTO memberships.memberships (id, created_by, member_id, plan_id, "
        "agreed_price_cop, start_date, end_date, status) "
        f"VALUES ('{membresia}', '{SYSTEM}', '{socio}', '{plan}', 100000, "
        f"'{hoy}', '{hoy + timedelta(days=30)}', 'active')",
    )
    return UUID(membresia)


def test_registrar_un_pago_como_apex_api_usa_el_insert_por_columna(
    apex_roles: RolesDb, membresia_activa: UUID
) -> None:
    async def trabajo(sesion: AsyncSession) -> UUID:
        pago = await payments_service.register(
            sesion,
            membership_id=membresia_activa,
            amount_cop=40000,
            method="cash",
            role="admin",
        )
        return pago.id

    pago_id = _como_api(apex_roles, trabajo)

    async def leer(sesion: AsyncSession) -> tuple[bool, object, object, object]:
        fila = (
            await sesion.execute(
                text(
                    "SELECT voided, void_reason, voided_by, voided_at "
                    "FROM payments.payments WHERE id = :i"
                ),
                {"i": pago_id},
            )
        ).one()
        return fila.voided, fila.void_reason, fila.voided_by, fila.voided_at

    assert _como_api(apex_roles, leer) == (False, None, None, None)


def test_anular_un_pago_como_apex_api_usa_el_update_por_columna(
    apex_roles: RolesDb, membresia_activa: UUID
) -> None:
    async def registrar(sesion: AsyncSession) -> UUID:
        pago = await payments_service.register(
            sesion,
            membership_id=membresia_activa,
            amount_cop=30000,
            method="cash",
            role="admin",
        )
        return pago.id

    pago_id = _como_api(apex_roles, registrar)

    async def anular(sesion: AsyncSession) -> bool:
        anulado = await payments_service.void(
            sesion, payment_id=pago_id, reason="error de digitación"
        )
        return anulado.voided

    assert _como_api(apex_roles, anular) is True


# S6-R1 (S6-D43, S6-D61, H-2, E6): la rotacion desde la pantalla corre como `apex_api` ---


def test_start_from_screen_y_run_rotation_como_apex_api_pasan_las_guardas_de_0024(
    apex_roles: RolesDb, proveedor_local: LocalFileProvider
) -> None:
    """`start_from_screen` (job `running`, anterior a `decrypt_only`, nueva `active`) y
    `run_rotation` (progreso del job, recifrado de `members.members.document`) con las sesiones de
    `apex_api`: sin los grants por columna y las guardas de `0024` esto falla en la base real."""
    miembro = uuid4()

    async def con_api(trabajo: Callable[[async_sessionmaker[AsyncSession]], Awaitable[T]]) -> T:
        motor = create_async_engine(url_por_rol(apex_roles, "apex_api"))
        try:
            with actor_scope(SYSTEM_USER_ID):
                return await trabajo(async_sessionmaker(motor, expire_on_commit=False))
        finally:
            await motor.dispose()

    async def crear_llaves(fabrica: async_sessionmaker[AsyncSession]) -> None:
        async with fabrica() as sesion, sesion.begin():
            await ensure_keys(sesion, proveedor_local, lambda _n: proveedor_local)

    async def rotar(fabrica: async_sessionmaker[AsyncSession]) -> tuple[str, int, list[str]]:
        async with fabrica() as sesion, sesion.begin():
            activa = await sesion.scalar(
                select(CryptoKey.id).where(
                    CryptoKey.data_class == "member.document",
                    CryptoKey.purpose == "encrypt",
                    CryptoKey.state == "active",
                )
            )
            assert activa is not None
            inicio = await inventory.start_from_screen(
                sesion, activa, reason="prueba de roles", by=USUARIO_ROTADOR
            )
        await rotate_job.run_rotation(fabrica, inicio.job_id)
        async with fabrica() as sesion:
            job = await sesion.get(CryptoJob, inicio.job_id)
            assert job is not None
            estados = (
                await sesion.scalars(
                    select(CryptoKey.state)
                    .where(CryptoKey.data_class == "member.document")
                    .where(CryptoKey.purpose == "encrypt")
                    .order_by(CryptoKey.version)
                )
            ).all()
            return job.status, job.done, list(estados)

    configure_provider(proveedor_local)
    try:
        asyncio.run(con_api(crear_llaves))
        # Los socios de las otras pruebas del módulo traen un `document` de relleno (`apx1.doc`):
        # no descifra y la rotación recifra TODA la clase. Se les pone un blob válido (S6-R1).
        otros = consultar(apex_roles.dsn(), "SELECT id FROM members.members")
        propietario(
            apex_roles,
            *(
                f"UPDATE members.members SET document = '{_blob(fila['id'])}' "
                f"WHERE id = '{fila['id']}'"
                for fila in otros
            ),
        )
        blob = _blob(miembro)
        propietario(
            apex_roles,
            "INSERT INTO members.members (id, created_by, first_name, last_name, "
            f"document, document_idx) VALUES ('{miembro}', '{SYSTEM}', 'Ana', 'Rol', "
            f"'{blob}', 'idx-{miembro}')",
            "INSERT INTO auth.users (id, created_by, email, role) VALUES "
            f"('{USUARIO_ROTADOR}', '{SYSTEM}', 'rol-{miembro}@test.apex', 'admin')",
        )
        estado, hechas, llaves = asyncio.run(con_api(rotar))
    finally:
        configure_provider(None)
        configure_keyring(None)
        propietario(
            apex_roles,
            f"DELETE FROM members.members WHERE id = '{miembro}'",
            f"DELETE FROM auth.users WHERE id = '{USUARIO_ROTADOR}'",
            *LIMPIAR_JOBS_Y_LLAVES,
        )
    assert (estado, hechas) == ("done", 1 + len(otros))
    assert llaves == ["decrypt_only", "active"]


def test_crear_y_editar_una_franja_como_apex_api_usa_el_update_por_columna(
    apex_roles: RolesDb,
) -> None:
    """S7-A2 (S7-D18): `classes.service.create_slot` y `update_slot` con los privilegios reales de
    `apex_api` (INSERT y UPDATE por columna sobre `classes.class_slots`, sin DELETE). Desde B1 el
    alta de una franja activa también inserta sus sesiones (INSERT en `class_sessions`)."""
    from app.modules.classes import service as classes_service
    from app.modules.classes.schemas import SlotCreate, SlotPatch
    from tests.conftest import LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS

    async def crear(sesion: AsyncSession) -> UUID:
        data = SlotCreate.model_validate(
            {"weekdays": [1, 3], "start_time": "18:30", "duration_min": 60, "capacity": 12}
        )
        franja = await classes_service.create_slot(sesion, data, SYSTEM_USER_ID)
        return franja.id

    slot_id = _como_api(apex_roles, crear)

    async def editar(sesion: AsyncSession) -> tuple[int, bool]:
        parche = SlotPatch.model_validate({"capacity": 9, "is_active": False})
        franja = await classes_service.update_slot(sesion, slot_id, parche, SYSTEM_USER_ID)
        return franja.capacity, franja.is_active

    try:
        assert _como_api(apex_roles, editar) == (9, False)
    finally:
        propietario(apex_roles, LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS)


def test_check_in_como_apex_api_inserta_asistencia_y_lee_lo_que_necesita(
    apex_roles: RolesDb,
) -> None:
    """S7-C1 (S7-D13, P-ROL): `classes.service.check_in` con los privilegios reales de `apex_api`:
    `SELECT` de socios y ajustes, `SELECT ... FOR UPDATE` de la sesión (exige `UPDATE` de columna),
    `INSERT` en `classes.attendance` y en `audit.audit_log`. El puerto de membresías es un doble."""
    from app.modules.classes import service as classes_service
    from app.modules.classes.schemas import AttendanceCreate
    from tests.conftest import LIMPIAR_ATTENDANCE, LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS
    from tests.factories.classes import FakeMembershipPort

    socio, sesion_id = uuid4(), uuid4()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        f"document_idx) VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Check', 'apx1.doc', 'idx-{socio}')",
        "INSERT INTO classes.class_sessions (id, created_by, session_date, starts_at, "
        f"duration_min, capacity) VALUES ('{sesion_id}', '{SYSTEM}', "
        "(now() AT TIME ZONE 'America/Bogota')::date, now(), 60, 15)",
    )
    anterior = classes_service.membership_port()
    classes_service.set_membership_port(FakeMembershipPort("expired"))

    async def registrar(sesion: AsyncSession) -> tuple[list[str], int]:
        datos = AttendanceCreate.model_validate({"session_id": sesion_id, "member_id": socio})
        with actor_scope(SYSTEM_USER_ID):
            salida = await classes_service.check_in(sesion, datos, by=SYSTEM_USER_ID)
        return salida.flags, salida.attendance_count

    try:
        assert _como_api(apex_roles, registrar) == (["expired"], 1)
        filas = consultar(
            apex_roles.dsn(),
            "SELECT count(*) AS n FROM classes.attendance WHERE session_id = $1",
            sesion_id,
        )
        assert filas[0]["n"] == 1
    finally:
        classes_service.set_membership_port(anterior)
        propietario(apex_roles, LIMPIAR_ATTENDANCE, LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS)


def test_apex_api_escribe_original_end_date(apex_roles: RolesDb) -> None:
    """S7-C2 (`0029`): la última clase de una tiquetera recorta el fin y guarda `original_end_date`
    con el `UPDATE` por columna de `apex_api`; el puerto REAL de memberships lee la membresía."""
    from app.modules.classes import service as classes_service
    from app.modules.classes.schemas import AttendanceCreate
    from tests.conftest import LIMPIAR_ATTENDANCE, LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS

    # Ids únicos por corrida: la base `apex_roles` es de toda la sesión y otras pruebas del módulo
    # (`filas_base`) siembran sus propias filas; esta prueba limpia SOLO las suyas, por id (L7).
    socio, plan, membresia, sesion_id = uuid4(), uuid4(), uuid4(), uuid4()
    hoy = consultar(apex_roles.dsn(), "SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy")[
        0
    ]["hoy"]
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        f"document_idx) VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Tiquetera', 'apx1.doc', "
        f"'idx-{socio}')",
        "INSERT INTO plans.plans (id, created_by, name, price_cop, kind, duration_days, "
        f"class_count) VALUES ('{plan}', '{SYSTEM}', 'Plan {plan}', 100000, 'classes', 60, 4)",
        "INSERT INTO memberships.memberships (id, created_by, member_id, plan_id, "
        "agreed_price_cop, start_date, end_date, classes_total, classes_remaining, status) "
        f"VALUES ('{membresia}', '{SYSTEM}', '{socio}', '{plan}', 100000, "
        f"'{hoy - timedelta(days=5)}', '{hoy + timedelta(days=50)}', 4, 1, 'active')",
        "INSERT INTO classes.class_sessions (id, created_by, session_date, starts_at, "
        f"duration_min, capacity) VALUES ('{sesion_id}', '{SYSTEM}', "
        "(now() AT TIME ZONE 'America/Bogota')::date, now(), 60, 15)",
    )

    async def registrar(sesion: AsyncSession) -> list[str]:
        datos = AttendanceCreate.model_validate({"session_id": sesion_id, "member_id": socio})
        with actor_scope(SYSTEM_USER_ID):
            salida = await classes_service.check_in(sesion, datos, by=SYSTEM_USER_ID)
        return salida.flags

    try:
        assert _como_api(apex_roles, registrar) == []
        fila = consultar(
            apex_roles.dsn(),
            "SELECT classes_remaining, status, end_date, original_end_date "
            "FROM memberships.memberships WHERE id = $1",
            membresia,
        )[0]
        assert fila["classes_remaining"] == 0 and fila["status"] == "expired"
        assert fila["original_end_date"] == hoy + timedelta(days=50)
        # recortado al día del consumo, en la fecha de Bogotá que calcula la base (L7)
        assert fila["end_date"] == hoy
    finally:
        propietario(
            apex_roles,
            LIMPIAR_ATTENDANCE,
            LIMPIAR_CLASS_SESSIONS,
            LIMPIAR_CLASS_SLOTS,
            # por id: la guarda rechaza el DELETE; se apaga y se rearma `ALWAYS` (S3-D49)
            "ALTER TABLE memberships.memberships DISABLE TRIGGER USER",
            f"DELETE FROM memberships.memberships WHERE id = '{membresia}'",
            "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_guard_identity",
            "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_forbid_delete",
            "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_forbid_truncate",
            f"DELETE FROM plans.plans WHERE id = '{plan}'",
            f"DELETE FROM members.members WHERE id = '{socio}'",
        )
    residuos = consultar(
        apex_roles.dsn(),
        "SELECT (SELECT count(*) FROM memberships.memberships WHERE id = $1) "
        "+ (SELECT count(*) FROM members.members WHERE id = $2) "
        "+ (SELECT count(*) FROM plans.plans WHERE id = $3) AS n",
        membresia,
        socio,
        plan,
    )
    assert residuos[0]["n"] == 0  # la prueba no deja socio, plan ni membresía (L7)


def test_apex_api_escribe_wod_id(apex_roles: RolesDb) -> None:
    """S8-A4 (S8-D3, C2): `classes.service.assign_wod` con los privilegios reales de `apex_api`:
    `SELECT ... FOR UPDATE` de la sesión, `SELECT` de `wods.wods` y `UPDATE (wod_id)` por columna.
    Sin FK entre esquemas: el WOD se valida en el service."""
    from app.modules.classes import service as classes_service
    from app.modules.classes.schemas import SessionPatch
    from tests.conftest import LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS, LIMPIAR_WODS

    sesion_id, wod_id = uuid4(), uuid4()
    propietario(
        apex_roles,
        "INSERT INTO wods.wods (id, created_by, date, title, score_type) "
        f"VALUES ('{wod_id}', '{SYSTEM}', '2031-01-05', 'Fran', 'none')",
        "INSERT INTO classes.class_sessions (id, created_by, session_date, starts_at, "
        f"duration_min, capacity) VALUES ('{sesion_id}', '{SYSTEM}', "
        "(now() AT TIME ZONE 'America/Bogota')::date, now(), 60, 15)",
    )

    async def asignar(sesion: AsyncSession) -> UUID | None:
        datos = SessionPatch.model_validate({"wod_id": wod_id})
        with actor_scope(SYSTEM_USER_ID):
            salida = await classes_service.assign_wod(sesion, sesion_id, datos, by=SYSTEM_USER_ID)
        return salida.wod_id

    try:
        assert _como_api(apex_roles, asignar) == wod_id
        fila = consultar(
            apex_roles.dsn(), "SELECT wod_id FROM classes.class_sessions WHERE id = $1", sesion_id
        )
        assert fila[0]["wod_id"] == wod_id
    finally:
        propietario(
            apex_roles,
            LIMPIAR_CLASS_SESSIONS,
            LIMPIAR_CLASS_SLOTS,
            LIMPIAR_WODS,
        )


def test_apex_api_inserta_y_apaga_sin_delete(apex_roles: RolesDb) -> None:
    """S8-B1 (S8-D35, P-ROL): `results.service.record_result` con los privilegios reales de
    `apex_api`: `SELECT` del WOD y del socio, `INSERT` del resultado y `UPDATE (is_current)` al
    corregir; `DELETE` y `UPDATE` de otras columnas siguen negados."""
    from sqlalchemy.exc import DBAPIError

    from app.modules.results import service as results_service
    from app.modules.results.schemas import ResultIn
    from tests.conftest import LIMPIAR_WOD_RESULTS, LIMPIAR_WODS

    socio, wod_id = uuid4(), uuid4()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        "document_idx, phone, phone_idx, email, email_idx) "
        f"VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Api', "
        f"'apx1.doc', 'idx-{socio}', 'apx1.fono', 'pidx-{socio}', 'apx1.correo', 'eidx-{socio}')",
        "INSERT INTO wods.wods (id, created_by, date, title, score_type) "
        f"VALUES ('{wod_id}', '{SYSTEM}', '2026-01-05', 'Fran', 'time')",
    )

    async def registrar_y_corregir(sesion: AsyncSession) -> tuple[UUID, UUID]:
        primero = await results_service.record_result(
            sesion,
            ResultIn.model_validate(
                {"wod_id": wod_id, "member_id": socio, "level": "rx", "seconds": 300}
            ),
            by=SYSTEM_USER_ID,
        )
        segundo = await results_service.record_result(
            sesion,
            ResultIn.model_validate(
                {
                    "wod_id": wod_id,
                    "member_id": socio,
                    "level": "rx",
                    "seconds": 280,
                    "supersedes_id": primero.id,
                }
            ),
            by=SYSTEM_USER_ID,
        )
        return primero.id, segundo.id

    async def intentar_borrar(sesion: AsyncSession) -> str:
        try:
            await sesion.execute(text("DELETE FROM results.wod_results"))
        except DBAPIError as error:
            return str(getattr(error.orig, "sqlstate", ""))
        return ""

    from app.core.crypto import oplog

    oplog.reset_buffer()  # filas de `crypto_ops` que una prueba anterior dejó pendientes
    try:
        primero, segundo = _como_api(apex_roles, registrar_y_corregir)
        filas = consultar(
            apex_roles.dsn(),
            "SELECT id, is_current, source, status FROM results.wod_results ORDER BY created_at",
        )
        assert [(r["id"], r["is_current"], r["source"], r["status"]) for r in filas] == [
            (primero, False, "desk", "validated"),
            (segundo, True, "desk", "validated"),
        ]
        assert _como_api(apex_roles, intentar_borrar) == "42501"
    finally:
        propietario(apex_roles, LIMPIAR_WOD_RESULTS, LIMPIAR_WODS)


# S9-A1 (S9-D18, S9-D31, P-ROL): las medidas corren como `apex_api` ------------------------------


def _llaves_como_api(apex: RolesDb, proveedor: LocalFileProvider) -> None:
    """`ensure_keys` con las sesiones de `apex_api` (crea la DEK de `athlete.metric`, S9-D5)."""

    async def correr() -> None:
        motor = create_async_engine(url_por_rol(apex, "apex_api"))
        try:
            with actor_scope(SYSTEM_USER_ID):
                fabrica = async_sessionmaker(motor, expire_on_commit=False)
                async with fabrica() as sesion, sesion.begin():
                    await ensure_keys(sesion, proveedor, lambda _n: proveedor)
        finally:
            await motor.dispose()

    configure_provider(proveedor)
    asyncio.run(correr())


def _sembrar_socio_con_autorizacion(apex: RolesDb) -> UUID:
    socio = uuid4()
    propietario(
        apex,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        "document_idx, data_consent_at) "
        f"VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Medidas', 'apx1.doc', 'idx-{socio}', now())",
    )
    return socio


def test_apex_api_registra_una_medida_y_la_anula_pero_no_borra_ni_cambia_lo_fijo(
    apex_roles: RolesDb, proveedor_local: LocalFileProvider
) -> None:
    """`add_metric` con los privilegios reales: `INSERT` por columna (sin `voided_*`) y blobs de la
    llave de la clase; `UPDATE (voided_at, voided_by)` permitido; `DELETE`, `UPDATE` de
    `measured_on` o `member_id` y un `INSERT` con `voided_*` siguen negados (42501)."""
    from sqlalchemy.exc import DBAPIError

    from app.modules.athletes import service as athletes_service
    from app.modules.athletes.schemas import MetricIn
    from tests.conftest import LIMPIAR_ATHLETES, LIMPIAR_MEMBERS

    socio = _sembrar_socio_con_autorizacion(apex_roles)
    _llaves_como_api(apex_roles, proveedor_local)

    async def alta(sesion: AsyncSession) -> UUID:
        salida = await athletes_service.add_metric(
            sesion,
            socio,
            MetricIn.model_validate(
                {"measured_on": "2026-01-05", "weight_g": 62_500, "height_cm": 165}
            ),
            by=SYSTEM_USER_ID,
        )
        return salida.id

    async def sqlstates(sesion: AsyncSession) -> list[str]:
        sentencias = (
            "DELETE FROM athletes.body_metrics",
            "UPDATE athletes.body_metrics SET measured_on = measured_on",
            "UPDATE athletes.body_metrics SET member_id = member_id",
            "INSERT INTO athletes.body_metrics (id, created_by, member_id, measured_on, "
            f"recorded_by, weight_g, voided_at, voided_by) VALUES (gen_random_uuid(), '{SYSTEM}', "
            f"'{socio}', '2026-01-05', '{SYSTEM}', 'apx1.x', now(), '{SYSTEM}')",
        )
        salida: list[str] = []
        for sql in sentencias:
            try:
                async with sesion.begin_nested():
                    await sesion.execute(text(sql))
            except DBAPIError as error:
                salida.append(str(getattr(error.orig, "sqlstate", "")))
            else:
                salida.append("")
        return salida

    async def anular(sesion: AsyncSession, metric_id: UUID) -> None:
        await sesion.execute(
            text(
                "UPDATE athletes.body_metrics SET voided_at = now(), voided_by = :u WHERE id = :i"
            ),
            {"u": SYSTEM_USER_ID, "i": metric_id},
        )

    try:
        metric_id = _como_api(apex_roles, alta)
        fila = consultar(
            apex_roles.dsn(),
            "SELECT left(weight_g, 5) AS peso, left(height_cm, 5) AS estatura, body_fat_pct, "
            "notes, voided_at, voided_by, member_id FROM athletes.body_metrics WHERE id = $1",
            metric_id,
        )[0]
        assert (fila["peso"], fila["estatura"]) == ("apx1.", "apx1.")
        assert (fila["body_fat_pct"], fila["notes"]) == (None, None)
        assert (fila["voided_at"], fila["voided_by"], fila["member_id"]) == (None, None, socio)
        assert _como_api(apex_roles, sqlstates) == ["42501"] * 4

        _como_api(apex_roles, lambda s: anular(s, metric_id))

        anulada = consultar(
            apex_roles.dsn(),
            "SELECT voided_at, voided_by FROM athletes.body_metrics WHERE id = $1",
            metric_id,
        )[0]
        assert anulada["voided_at"] is not None and anulada["voided_by"] == SYSTEM_USER_ID
    finally:
        propietario(apex_roles, LIMPIAR_ATHLETES, LIMPIAR_MEMBERS)
        configure_provider(None)
        configure_keyring(None)


def test_apex_api_rota_la_clase_athlete_metric_desde_la_pantalla(
    apex_roles: RolesDb, proveedor_local: LocalFileProvider
) -> None:
    """S9-D31 (M-1), E3: `start_from_screen` + `run_rotation` como `apex_api` recifran las
    columnas de `athletes.body_metrics` pasando las guardas de `0042`: llave activa y distinta,
    mismo ancho y sin tocar `voided_*`."""
    from app.modules.athletes import service as athletes_service
    from app.modules.athletes.schemas import MetricIn
    from tests.conftest import LIMPIAR_ATHLETES, LIMPIAR_MEMBERS

    socio = _sembrar_socio_con_autorizacion(apex_roles)
    _llaves_como_api(apex_roles, proveedor_local)
    # El job de rotación exige un usuario real como autor (`crypto.guard_jobs_insert`, 0024).
    propietario(
        apex_roles,
        "INSERT INTO auth.users (id, created_by, email, role) VALUES "
        f"('{USUARIO_ROTADOR}', '{SYSTEM}', 'rol-{socio}@test.apex', 'admin')",
    )

    async def alta(sesion: AsyncSession) -> UUID:
        salida = await athletes_service.add_metric(
            sesion,
            socio,
            MetricIn.model_validate({"measured_on": "2026-01-05", "weight_g": 62_500}),
            by=SYSTEM_USER_ID,
        )
        return salida.id

    async def rotar() -> tuple[str, int]:
        motor = create_async_engine(url_por_rol(apex_roles, "apex_api"))
        try:
            with actor_scope(SYSTEM_USER_ID):
                fabrica = async_sessionmaker(motor, expire_on_commit=False)
                async with fabrica() as sesion, sesion.begin():
                    activa = await sesion.scalar(
                        select(CryptoKey.id).where(
                            CryptoKey.data_class == "athlete.metric",
                            CryptoKey.purpose == "encrypt",
                            CryptoKey.state == "active",
                        )
                    )
                    assert activa is not None
                    inicio = await inventory.start_from_screen(
                        sesion, activa, reason="prueba de roles", by=USUARIO_ROTADOR
                    )
                await rotate_job.run_rotation(fabrica, inicio.job_id)
                async with fabrica() as sesion:
                    job = await sesion.get(CryptoJob, inicio.job_id)
                    assert job is not None
                    return job.status, job.done
        finally:
            await motor.dispose()

    try:
        metric_id = _como_api(apex_roles, alta)
        antes = consultar(
            apex_roles.dsn(), "SELECT weight_g FROM athletes.body_metrics WHERE id = $1", metric_id
        )[0]["weight_g"]
        assert asyncio.run(rotar()) == ("done", 1)
        despues = consultar(
            apex_roles.dsn(), "SELECT weight_g FROM athletes.body_metrics WHERE id = $1", metric_id
        )[0]["weight_g"]
        assert despues != antes and len(despues) == len(antes)
        assert despues.split(".")[1] != antes.split(".")[1]
        assert bus.decrypt(despues, bus.aad_for(metric_id)).decode("utf-8") == "w062500"
    finally:
        propietario(
            apex_roles,
            LIMPIAR_ATHLETES,
            LIMPIAR_MEMBERS,
            f"DELETE FROM auth.users WHERE id = '{USUARIO_ROTADOR}'",
            *LIMPIAR_JOBS_Y_LLAVES,
        )
        configure_provider(None)
        configure_keyring(None)


def test_apex_api_toma_for_share_de_las_llaves_como_lo_hacen_las_guardas_de_0042(
    apex_roles: RolesDb, proveedor_local: LocalFileProvider
) -> None:
    """M-1 de la revisión de A1: las guardas leen la llave con `FOR SHARE OF k` bajo los
    privilegios de `apex_api`; `FOR SHARE` exige `UPDATE` de alguna columna (`state`, ...)."""
    _llaves_como_api(apex_roles, proveedor_local)

    async def compartir(sesion: AsyncSession) -> int:
        filas = await sesion.execute(
            text(
                "SELECT k.state FROM crypto.crypto_keys k "
                "WHERE k.data_class = 'athlete.metric' AND k.purpose = 'encrypt' FOR SHARE OF k"
            )
        )
        return len(filas.all())

    try:
        assert _como_api(apex_roles, compartir) == 1
    finally:
        propietario(apex_roles, *LIMPIAR_JOBS_Y_LLAVES)
        configure_provider(None)
        configure_keyring(None)


def test_apex_api_registra_un_record_y_lo_invalida_pero_no_borra_ni_cambia_lo_fijo(
    apex_roles: RolesDb,
) -> None:
    """S9-B1 (S9-D18, S9-D31, P-ROL): `add_record` con los privilegios reales. El `INSERT` es por
    columna (sin `invalidated_*`); el movimiento se lee `FOR SHARE` (el api tiene `UPDATE` por
    columna del catálogo); `UPDATE` de las columnas de invalidación permitido; `DELETE`, `UPDATE`
    de `value_g` o de `member_id` y un `INSERT` con `invalidated_*` siguen negados (42501)."""
    from sqlalchemy.exc import DBAPIError

    from app.modules.athletes import service as athletes_service
    from app.modules.athletes.schemas import RecordIn
    from tests.conftest import LIMPIAR_ATHLETES, LIMPIAR_MEMBERS, LIMPIAR_MOVEMENTS

    socio = _sembrar_socio_con_autorizacion(apex_roles)
    movimiento = uuid4()
    propietario(
        apex_roles,
        "INSERT INTO wods.movements (id, created_by, name, name_norm, category, unit) "
        f"VALUES ('{movimiento}', '{SYSTEM}', 'Back Squat Api', 'back squat api', "
        "'weightlifting', 'kg')",
    )

    async def alta(sesion: AsyncSession) -> UUID:
        salida = await athletes_service.add_record(
            sesion,
            socio,
            RecordIn.model_validate(
                {
                    "kind": "rm",
                    "achieved_on": "2026-01-05",
                    "movement_id": str(movimiento),
                    "value_g": 100_000,
                }
            ),
            by=SYSTEM_USER_ID,
        )
        return salida.id

    async def sqlstates(sesion: AsyncSession) -> list[str]:
        sentencias = (
            "DELETE FROM athletes.personal_records",
            "UPDATE athletes.personal_records SET value_g = value_g",
            "UPDATE athletes.personal_records SET member_id = member_id",
            "INSERT INTO athletes.personal_records (id, created_by, member_id, kind, movement_id, "
            "value_g, achieved_on, source, invalidated_at, invalidated_reason, invalidated_by) "
            f"VALUES (gen_random_uuid(), '{SYSTEM}', '{socio}', 'rm', '{movimiento}', 1, "
            f"'2026-01-05', 'manual', now(), 'manual_error', '{SYSTEM}')",
        )
        salida: list[str] = []
        for sql in sentencias:
            try:
                async with sesion.begin_nested():
                    await sesion.execute(text(sql))
            except DBAPIError as error:
                salida.append(str(getattr(error.orig, "sqlstate", "")))
            else:
                salida.append("")
        return salida

    async def invalidar(sesion: AsyncSession, record_id: UUID) -> None:
        await sesion.execute(
            text(
                "UPDATE athletes.personal_records SET invalidated_at = now(), "
                "invalidated_by = :u, invalidated_reason = 'manual_error', updated_at = now() "
                "WHERE id = :i"
            ),
            {"u": SYSTEM_USER_ID, "i": record_id},
        )

    try:
        record_id = _como_api(apex_roles, alta)
        fila = consultar(
            apex_roles.dsn(),
            "SELECT kind, source, value_g, member_id, invalidated_at, invalidated_by "
            "FROM athletes.personal_records WHERE id = $1",
            record_id,
        )[0]
        assert (fila["kind"], fila["source"], fila["value_g"]) == ("rm", "manual", 100_000)
        assert (fila["member_id"], fila["invalidated_at"], fila["invalidated_by"]) == (
            socio,
            None,
            None,
        )
        assert _como_api(apex_roles, sqlstates) == ["42501"] * 4

        _como_api(apex_roles, lambda s: invalidar(s, record_id))

        invalidado = consultar(
            apex_roles.dsn(),
            "SELECT invalidated_at, invalidated_reason, invalidated_by "
            "FROM athletes.personal_records WHERE id = $1",
            record_id,
        )[0]
        assert invalidado["invalidated_at"] is not None
        assert invalidado["invalidated_reason"] == "manual_error"
        assert invalidado["invalidated_by"] == SYSTEM_USER_ID
    finally:
        propietario(apex_roles, LIMPIAR_ATHLETES, LIMPIAR_MOVEMENTS, LIMPIAR_MEMBERS)


# S10-C2 (S10-D32, S10-D34, P-ROL): validar y descartar un envío corren como `apex_api` ---------


def test_apex_api_valida_y_descarta_envios_del_portal(apex_roles: RolesDb) -> None:
    """`validate_result` y `reject_result` con los privilegios reales de `apex_api`: `UPDATE` por
    columna de `validated_*` y de `rejected_*` (sin `source`), con la guarda y los CHECK."""
    from sqlalchemy.exc import DBAPIError

    from app.modules.results import service as results_service
    from app.modules.results.schemas import RejectIn, SubmitIn
    from tests.conftest import LIMPIAR_WOD_RESULTS, LIMPIAR_WODS

    socio_a, socio_b, wod_id = uuid4(), uuid4(), uuid4()
    filas = [
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "
        "document_idx, phone, phone_idx, email, email_idx) "
        f"VALUES ('{s}', '{SYSTEM}', 'Ana', 'Api', "
        f"'apx1.doc', 'idx-{s}', 'apx1.fono', 'pidx-{s}', 'apx1.correo', 'eidx-{s}')"
        for s in (socio_a, socio_b)
    ]
    propietario(
        apex_roles,
        *filas,
        "INSERT INTO wods.wods (id, created_by, date, title, score_type) "
        f"VALUES ('{wod_id}', '{SYSTEM}', (now() AT TIME ZONE 'America/Bogota')::date, "
        "'Fran', 'time')",
    )

    async def trabajo(sesion: AsyncSession) -> tuple[str, str, str | None, str | None]:
        enviar = SubmitIn.model_validate({"wod_id": wod_id, "level": "rx", "seconds": 300})
        uno = await results_service.submit_result(sesion, socio_a, enviar, by=SYSTEM_USER_ID)
        otro = await results_service.submit_result(sesion, socio_b, enviar, by=SYSTEM_USER_ID)
        validado = await results_service.validate_result(sesion, uno.id, by=SYSTEM_USER_ID)
        descartado = await results_service.reject_result(
            sesion, otro.id, RejectIn.model_validate({"reason": "duplicado"}), by=SYSTEM_USER_ID
        )
        return validado.status, descartado.status, descartado.reject_reason, str(descartado.id)

    async def intentar_cambiar_source(sesion: AsyncSession) -> str:
        try:
            await sesion.execute(text("UPDATE results.wod_results SET source = 'desk'"))
        except DBAPIError as error:
            return str(getattr(error.orig, "sqlstate", ""))
        return ""

    from app.core.crypto import oplog

    oplog.reset_buffer()
    try:
        validado, descartado, motivo, rid = _como_api(apex_roles, trabajo)
        assert (validado, descartado, motivo) == ("validated", "pending", "duplicado")
        (fila,) = consultar(
            apex_roles.dsn(),
            "SELECT is_current, rejected_by, reject_reason FROM results.wod_results WHERE id = $1",
            UUID(str(rid)),
        )
        assert (fila["is_current"], fila["rejected_by"], fila["reject_reason"]) == (
            False,
            SYSTEM_USER_ID,
            "duplicado",
        )
        assert _como_api(apex_roles, intentar_cambiar_source) == "42501"
    finally:
        propietario(apex_roles, LIMPIAR_WOD_RESULTS, LIMPIAR_WODS)


def test_apex_api_gestiona_suscripciones_push_pero_no_borra_ni_cambia_lo_fijo(
    apex_roles: RolesDb,
) -> None:
    """S10-D2 (P-ROL): `add_push_subscription` y `remove_push_subscription` con los privilegios
    reales: `INSERT` y `UPDATE (disabled_at, disabled_reason, updated_at)`; `DELETE`, `TRUNCATE` y
    el `UPDATE` de `endpoint`, llaves o `member_id` siguen negados (42501)."""
    from sqlalchemy.exc import DBAPIError

    from app.modules.members import service as members_service
    from app.modules.members.schemas import PushSubscriptionData
    from tests.members._apoyo_push import AUTH, OTRAS, P256DH

    a, b = _sembrar_socio_con_autorizacion(apex_roles), _sembrar_socio_con_autorizacion(apex_roles)
    url = "https://fcm.googleapis.com/fcm/send/rol-api"
    datos = PushSubscriptionData(url, P256DH, AUTH)

    async def alta(sesion: AsyncSession, socio: UUID) -> bool:
        return await members_service.add_push_subscription(sesion, socio, datos, by=SYSTEM_USER_ID)

    async def baja(sesion: AsyncSession) -> None:
        await members_service.remove_push_subscription(sesion, b, url, by=SYSTEM_USER_ID)

    async def sqlstates(sesion: AsyncSession) -> list[str]:
        sentencias = (
            "DELETE FROM members.push_subscriptions",
            "TRUNCATE members.push_subscriptions",
            "UPDATE members.push_subscriptions SET endpoint = endpoint",
            "UPDATE members.push_subscriptions SET p256dh = p256dh",
            "UPDATE members.push_subscriptions SET auth = auth",
            "UPDATE members.push_subscriptions SET member_id = member_id",
            "UPDATE members.push_subscriptions SET created_by = created_by",
            "UPDATE members.push_subscriptions SET user_agent = user_agent",
        )
        salida: list[str] = []
        for sql in sentencias:
            try:
                async with sesion.begin_nested():
                    await sesion.execute(text(sql))
            except DBAPIError as error:
                salida.append(str(getattr(error.orig, "sqlstate", "")))
            else:
                salida.append("")
        return salida

    try:
        assert _como_api(apex_roles, lambda s: alta(s, a)) is True
        assert _como_api(apex_roles, lambda s: alta(s, b)) is True  # mismas llaves: reemplaza
        razones = consultar(
            apex_roles.dsn(),
            "SELECT member_id, disabled_reason FROM members.push_subscriptions ORDER BY created_at",
        )
        assert [(r["member_id"], r["disabled_reason"]) for r in razones] == [
            (a, "replaced"),
            (b, None),
        ]
        _como_api(apex_roles, baja)
        assert (
            consultar(
                apex_roles.dsn(),
                "SELECT disabled_reason FROM members.push_subscriptions WHERE member_id = $1",
                b,
            )[0]["disabled_reason"]
            == "member"
        )
        assert _como_api(apex_roles, sqlstates) == ["42501"] * 8
        assert OTRAS  # las llaves distintas se prueban en `tests/members/test_push_service.py`
    finally:
        propietario(
            apex_roles,
            "DELETE FROM members.push_subscriptions",
            f"DELETE FROM members.members WHERE id IN ('{a}', '{b}')",
        )
