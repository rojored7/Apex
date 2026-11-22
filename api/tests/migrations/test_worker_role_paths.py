"""Los caminos del worker corren como `apex_worker` sobre `apex_roles` (S5-W0-3, E6; S5-D34, D204).

Cuando `members.members` pase a `SELECT` por columna, cualquier `select(Member)` completo en un
camino del worker fallaría con `42501`. Estas pruebas ejecutan el código REAL del api con el rol
`apex_worker` (conexión SQLAlchemy asincrónica hacia `apex_roles`) para detectarlo:
- `memberships.expirations.recompute_statuses` (el job `expirations`);
- `members.service.names_for` (nombres de los avisos);
- la carga de `contact_for_notification` con `load_only` (el descifrado llega en B5; aquí solo la
  carga del socio).
Las filas se siembran como propietario y se borran al terminar cada prueba.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import load_only

from app.cli import key_paths_in
from app.core.clock import current_clock
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus, oplog
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.oplog import install_oplog_listeners
from app.modules.members import service as members_service
from app.modules.members.models import Member
from app.modules.memberships import expirations
from tests.conftest import LIMPIAR_LLAVES
from tests.migrations._apoyo_notificaciones import consultar
from tests.migrations.conftest import RolesDb, url_por_rol
from tests.migrations.test_db_grants import propietario

SYSTEM = str(SYSTEM_USER_ID)
SRC = Path(__file__).resolve().parents[2] / "src" / "app"


def _como_worker[T](
    apex: RolesDb, trabajo: Callable[[async_sessionmaker[AsyncSession]], Awaitable[T]]
) -> T:
    async def correr() -> T:
        motor: AsyncEngine = create_async_engine(url_por_rol(apex, "apex_worker"))
        try:
            fabrica = async_sessionmaker(motor, expire_on_commit=False)
            with actor_scope(SYSTEM_USER_ID):
                return await trabajo(fabrica)
        finally:
            await motor.dispose()

    return asyncio.run(correr())


@pytest.fixture
def socio_con_membresia_vencida(apex_roles: RolesDb) -> dict[str, Any]:
    """Un socio activo con una membresía guardada `active` cuyo `end_date` ya pasó."""
    socio, plan, membresia = str(uuid4()), str(uuid4()), str(uuid4())
    hoy = date.today()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "  # noqa: S608
        "document_idx, phone, phone_idx, email, email_idx) "
        f"VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Worker', "
        f"'apx1.doc', 'idx-{socio}', 'apx1.fono', 'pidx-{socio}', 'apx1.correo', 'eidx-{socio}')",
        "INSERT INTO plans.plans (id, created_by, name, price_cop, kind, duration_days) "  # noqa: S608
        f"VALUES ('{plan}', '{SYSTEM}', 'Plan {plan}', 100000, 'days', 30)",
        "INSERT INTO memberships.memberships (id, created_by, member_id, plan_id, "  # noqa: S608
        "agreed_price_cop, start_date, end_date, status) "
        f"VALUES ('{membresia}', '{SYSTEM}', '{socio}', '{plan}', 100000, "
        f"'{hoy - timedelta(days=60)}', '{hoy - timedelta(days=30)}', 'active')",
    )
    # Sin limpieza: una membresía no se borra (trigger `memberships_no_delete`) y `apex_roles`
    # se descarta entera al terminar la sesión.
    return {"socio": UUID(socio), "plan": plan, "membresia": membresia, "hoy": hoy}


def test_recompute_statuses_corre_como_apex_worker_y_vence_la_membresia(
    apex_roles: RolesDb, socio_con_membresia_vencida: dict[str, Any]
) -> None:
    datos = socio_con_membresia_vencida

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> expirations.RecomputeSummary:
        return await expirations.recompute_statuses(fabrica, today=datos["hoy"])

    resumen = _como_worker(apex_roles, trabajo)
    assert resumen.errores == 0, f"el job falló como apex_worker: {resumen}"
    assert resumen.vencidas >= 1

    async def leer(fabrica: async_sessionmaker[AsyncSession]) -> str:
        async with fabrica() as sesion:
            fila = await sesion.execute(
                select(expirations.Membership.status).where(
                    expirations.Membership.id == UUID(datos["membresia"])
                )
            )
            return str(fila.scalar_one())

    assert _como_worker(apex_roles, leer) == "expired"


def test_names_for_corre_como_apex_worker(
    apex_roles: RolesDb, socio_con_membresia_vencida: dict[str, Any]
) -> None:
    socio: UUID = socio_con_membresia_vencida["socio"]

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> Any:
        async with fabrica() as sesion:
            return await members_service.names_for(sesion, [socio])

    nombres = _como_worker(apex_roles, trabajo)
    assert nombres[socio].first_name == "Ana" and nombres[socio].last_name == "Worker"


def test_la_carga_de_contact_for_notification_con_load_only_corre_como_apex_worker(
    apex_roles: RolesDb, socio_con_membresia_vencida: dict[str, Any]
) -> None:
    socio: UUID = socio_con_membresia_vencida["socio"]

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> Member | None:
        async with fabrica() as sesion:
            return await sesion.scalar(
                select(Member)
                .options(
                    load_only(
                        Member.first_name,
                        Member.phone,
                        Member.email,
                        Member.deleted_at,
                    )
                )
                .where(Member.id == socio)
            )

    cargado = _como_worker(apex_roles, trabajo)
    assert cargado is not None and cargado.first_name == "Ana" and cargado.deleted_at is None


def test_un_select_de_member_completo_falla_como_apex_worker(
    apex_roles: RolesDb, socio_con_membresia_vencida: dict[str, Any]
) -> None:
    """Control del arnés (S5-D204): con el `SELECT` por columna, la entidad completa trae
    `document` y PostgreSQL responde `42501`; hoy (tabla completa) esta prueba falla."""
    socio: UUID = socio_con_membresia_vencida["socio"]

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> str:
        async with fabrica() as sesion:
            try:
                await sesion.scalar(select(Member).where(Member.id == socio))
            except Exception as error:  # DBAPIError con el 42501 de asyncpg
                return type(error.__cause__ or error).__name__ + ":" + str(error.__cause__ or error)
            return "sin error"

    resultado = _como_worker(apex_roles, trabajo)
    assert resultado != "sin error", "apex_worker aún puede leer la entidad Member completa"
    assert re.search(r"InsufficientPrivilege|permission denied", resultado), resultado


def test_los_caminos_del_worker_que_cargan_member_usan_load_only() -> None:
    """S5-D32 / D204: `contact_for_notification` carga el socio con `load_only` (nunca la fila
    completa); `names_for` selecciona columnas, no la entidad."""
    contacto = (SRC / "modules" / "members" / "contact.py").read_text(encoding="utf-8")
    assert "load_only" in contacto, "contact.py hace select(Member) completo"
    servicio = (SRC / "modules" / "members" / "service.py").read_text(encoding="utf-8")
    cuerpo = servicio.split("async def names_for", 1)[1].split("\nasync def ", 1)[0]
    assert "select(Member)" not in cuerpo and "Member.id" in cuerpo


# S5-B3 · E6 (S5-D20): ¿descifrar como `apex_worker` necesita `FOR SHARE` o `UPDATE`? -----


def test_worker_descifra_sin_update(apex_roles: RolesDb, claves_prueba: Path) -> None:
    """Rojo B3 (E6): sobre `apex_roles`, con las llaves sembradas por el propietario, el worker
    (solo `SELECT` en `crypto_keys`, `INSERT` en `crypto_ops`) carga `phone` y `email` con
    `Keyring.load_all(classes=...)`, cifra y descifra, refresca por la marca y confirma sin que
    PostgreSQL le niegue ningún permiso. Si fallara con `42501`, el rol debe recibir el
    residual de `apex_api` (`UPDATE (updated_at)`) también al worker (S5-D20)."""
    rutas = key_paths_in(claves_prueba)
    proveedor = LocalFileProvider(rutas.kek, rutas.signing_key)
    install_oplog_listeners()

    async def sembrar() -> None:
        motor = create_async_engine(
            apex_roles.dsn().replace("postgresql://", "postgresql+asyncpg://")
        )
        try:
            async with async_sessionmaker(motor, expire_on_commit=False)() as sesion:
                with actor_scope(SYSTEM_USER_ID):
                    await ensure_keys(sesion, proveedor, lambda _n: proveedor)
                    await sesion.commit()
        finally:
            await motor.dispose()

    asyncio.run(sembrar())
    oplog.reset_buffer()
    configure_keyring(None)
    registro = uuid4()

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> tuple[bytes, set[str]]:
        async with fabrica() as sesion:
            keyring = Keyring()
            await keyring.load_all(
                sesion, lambda _n: proveedor, classes=frozenset({"member.phone", "member.email"})
            )
            configure_keyring(keyring)
            aad = bus.aad_for(registro)
            blob = bus.encrypt("member.email", b"socio@example.com", aad, record_id=registro)
            claro = bus.decrypt(blob, aad, purpose="notify", record_id=registro)
            await keyring.refresh_if_stale(sesion, proveedor)
            await sesion.commit()
            return claro, {k.data_class for k in keyring.keys()}

    try:
        claro, clases = _como_worker(apex_roles, trabajo)
    finally:
        configure_keyring(None)
        oplog.reset_buffer()
    assert claro == b"socio@example.com"
    assert clases == {"member.phone", "member.email"}
    propietario(
        apex_roles,
        *(sql for sql in LIMPIAR_LLAVES),
    )


def test_apex_worker_inserta_sesiones(apex_roles: RolesDb) -> None:
    """S7-B1 (S7-D18): `classes.service.generate_sessions` con los privilegios reales de
    `apex_worker`: lee franjas (SELECT), inserta sesiones (INSERT) y su auditoría; no actualiza."""
    from app.modules.classes import service as classes_service
    from tests.conftest import LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS

    franja = str(uuid4())
    hoy = current_clock().today_bogota()  # el job descarta lo que ya pasó: se usa el reloj real
    propietario(
        apex_roles,
        "INSERT INTO classes.class_slots (id, created_by, weekdays, start_time, duration_min, "  # noqa: S608
        f"capacity, valid_from) VALUES ('{franja}', '{SYSTEM}', '{{0,1,2,3,4,5,6}}', '06:00', "
        "60, 15, "
        f"'{hoy}')",
    )

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> int:
        async with fabrica() as sesion:
            resultado = await classes_service.generate_sessions(sesion, today=hoy, days=3)
            await sesion.commit()
            return resultado.created

    try:
        assert _como_worker(apex_roles, trabajo) >= 2  # mañana y pasado a las 06:00 (hoy ya pasó)
        assert _como_worker(apex_roles, trabajo) == 0
    finally:
        propietario(apex_roles, LIMPIAR_CLASS_SESSIONS, LIMPIAR_CLASS_SLOTS)


def test_apex_worker_sin_acceso_a_wods_ni_results(apex_roles: RolesDb) -> None:
    """S8-B1 (P-ROL): el worker no tiene `USAGE` en los esquemas `wods` ni `results`."""
    import asyncpg

    from tests.migrations.test_db_grants import _correr

    async def leer(c: asyncpg.Connection) -> list[str]:
        negadas: list[str] = []
        for tabla in ("results.wod_results", "wods.wods", "wods.wod_movements"):
            try:
                await c.fetchval(f"SELECT count(*) FROM {tabla}")  # noqa: S608
            except asyncpg.InsufficientPrivilegeError:
                negadas.append(tabla)
        return negadas

    assert _correr(apex_roles.dsn("apex_worker"), leer) == [
        "results.wod_results",
        "wods.wods",
        "wods.wod_movements",
    ]


def test_apex_worker_sin_acceso_al_esquema_athletes(apex_roles: RolesDb) -> None:
    """S9-A1 (S9-D18, P-ROL): el worker no tiene `USAGE` en `athletes`: ni `SELECT` ni `INSERT`."""
    import asyncpg

    from tests.migrations.test_db_grants import _correr

    async def intentar(c: asyncpg.Connection) -> list[str]:
        negadas: list[str] = []
        for sql in (
            "SELECT count(*) FROM athletes.body_metrics",
            "INSERT INTO athletes.body_metrics (id) VALUES (gen_random_uuid())",
            "SELECT count(*) FROM athletes.personal_records",  # S9-B1
            "INSERT INTO athletes.personal_records (id) VALUES (gen_random_uuid())",
        ):
            try:
                await c.execute(sql)
            except asyncpg.InsufficientPrivilegeError:
                negadas.append(sql.split()[0])
        return negadas

    assert _correr(apex_roles.dsn("apex_worker"), intentar) == ["SELECT", "INSERT"] * 2


def test_apex_worker_lee_destinos_push_y_los_da_de_baja_pero_no_inserta_ni_borra(
    apex_roles: RolesDb,
) -> None:
    """S10-D2 (P-ROL): con el rol real del worker, `push_targets_for` lee y
    `disable_push_subscriptions` da de baja (`gone`) con `UPDATE (disabled_at, disabled_reason,
    updated_at)`; el worker no inserta, no borra ni cambia `endpoint` ni llaves (42501)."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from tests.members._apoyo_push import AUTH, P256DH

    socio, viva = str(uuid4()), uuid4()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "  # noqa: S608
        "document_idx, data_consent_at) "
        f"VALUES ('{socio}', '{SYSTEM}', 'Ana', 'Push', 'apx1.doc', 'idx-{socio}', now())",
        "INSERT INTO members.push_subscriptions (id, created_by, member_id, endpoint, p256dh, "  # noqa: S608
        f"auth) VALUES ('{viva}', '{SYSTEM}', '{socio}', "
        f"'https://fcm.googleapis.com/fcm/send/rol-worker', '{P256DH}', '{AUTH}')",
    )

    async def leer_y_bajar(fabrica: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
        async with fabrica() as sesion:
            antes = len(await members_service.push_targets_for(sesion, UUID(socio)))
            bajadas = await members_service.disable_push_subscriptions(sesion, [viva], "gone")
            await sesion.commit()
            return antes, bajadas

    async def negadas(fabrica: async_sessionmaker[AsyncSession]) -> list[str]:
        salida: list[str] = []
        sentencias = (
            "INSERT INTO members.push_subscriptions (id, created_by, member_id, endpoint, "  # noqa: S608
            f"p256dh, auth) VALUES (gen_random_uuid(), '{SYSTEM}', '{socio}', "
            f"'https://fcm.googleapis.com/fcm/send/otro', '{P256DH}', '{AUTH}')",
            "DELETE FROM members.push_subscriptions",
            "UPDATE members.push_subscriptions SET endpoint = endpoint",
            "UPDATE members.push_subscriptions SET auth = auth",
            "UPDATE members.push_subscriptions SET member_id = member_id",
        )
        async with fabrica() as sesion:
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
        assert _como_worker(apex_roles, leer_y_bajar) == (1, 1)
        assert _como_worker(apex_roles, negadas) == ["42501"] * 5
        fila = consultar(
            apex_roles.dsn(),
            "SELECT disabled_reason FROM members.push_subscriptions WHERE id = $1",
            viva,
        )[0]
        assert fila["disabled_reason"] == "gone"
    finally:
        propietario(
            apex_roles,
            "DELETE FROM members.push_subscriptions",
            f"DELETE FROM members.members WHERE id = '{socio}'",  # noqa: S608
        )


def test_apex_worker_firma_respaldos_sin_modificarlos_y_el_api_no_los_ve(
    apex_roles: RolesDb,
) -> None:
    """S10-G2 (S10-D56, P-ROL): el worker lee e inserta en `crypto.backup_signatures` (con el
    modelo real `BackupSignature`); no actualiza, no borra, no vacía; `apex_api` no tiene nada."""
    import asyncpg
    from sqlalchemy import func

    from app.core.backup_sign import BackupSignature
    from tests.conftest import LIMPIAR_BACKUP_SIGNATURES
    from tests.factories.triggers import disable_user_sql, rearm_always_sql
    from tests.migrations.test_db_grants import _correr

    llave = str(uuid4())
    propietario(
        apex_roles,
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608
        f"provider, version, state, wrapped_material) VALUES ('{llave}', '{SYSTEM}', 'encrypt', "
        "'test.g_dos_worker', 'A256GCM', 'local', 1, 'active', '\\x6170787731')",
    )

    async def trabajo(fabrica: async_sessionmaker[AsyncSession]) -> int:
        async with fabrica() as sesion:
            sesion.add(
                BackupSignature(
                    manifest_name="apex-20261121-020000",
                    manifest_sha256="ab" * 32,
                    manifest_created_at=current_clock().now_utc(),
                    signature="apx1.x.Ed25519.c2ln",
                    key_id=UUID(llave),
                    algorithm="Ed25519",
                    payload_version=1,
                    signed_at=current_clock().now_utc(),
                    created_by=SYSTEM_USER_ID,
                )
            )
            await sesion.commit()
        async with fabrica() as sesion:
            return int(await sesion.scalar(select(func.count()).select_from(BackupSignature)) or 0)

    async def mutar(c: asyncpg.Connection) -> list[str]:
        negadas: list[str] = []
        for sql in (
            "UPDATE crypto.backup_signatures SET algorithm = 'Ed25519'",
            "DELETE FROM crypto.backup_signatures",
            "TRUNCATE crypto.backup_signatures",
        ):
            try:
                await c.execute(sql)
            except asyncpg.InsufficientPrivilegeError:
                negadas.append(sql.split()[0])
        return negadas

    async def como_api(c: asyncpg.Connection) -> list[str]:
        negadas: list[str] = []
        for sql in (
            "SELECT count(*) FROM crypto.backup_signatures",
            "INSERT INTO crypto.backup_signatures (id) VALUES (gen_random_uuid())",
        ):
            try:
                await c.execute(sql)
            except asyncpg.InsufficientPrivilegeError:
                negadas.append(sql.split()[0])
        return negadas

    try:
        assert _como_worker(apex_roles, trabajo) == 1
        assert _correr(apex_roles.dsn("apex_worker"), mutar) == ["UPDATE", "DELETE", "TRUNCATE"]
        assert _correr(apex_roles.dsn("apex_api"), como_api) == ["SELECT", "INSERT"]
    finally:
        propietario(
            apex_roles,
            LIMPIAR_BACKUP_SIGNATURES,
            disable_user_sql("crypto.crypto_keys"),
            "DELETE FROM crypto.crypto_keys WHERE data_class = 'test.g_dos_worker'",
            rearm_always_sql("crypto.crypto_keys"),
        )
