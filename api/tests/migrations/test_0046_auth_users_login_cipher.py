"""`0046_auth_users_login_cipher` (S10-A2, S10-D22, S10-D26; H-2). Rojo A2.

Padre `0045_auth_users_member_unique`. `auth.users` gana `email_cipher` y `email_idx` (nulos) y
`email` admite nulo. `ck_users_login_shape`: una cuenta `member` tiene `email` nulo y los dos
campos nuevos; el personal tiene `email` y los dos nuevos nulos. El blob debe tener la forma
`apx1.<llave>.<alg>.<nonce>.<cifrado>`, el índice 64 hexadecimales minúsculas y
`uq_users_email_idx_alive` hace único el índice entre cuentas vivas. `upgrade` aborta con solo el
CONTEO si ya hay una fila `member`; `downgrade` aborta si hay una cuenta `member`. Cada escenario
corre en una transacción que se revierte.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    SYSTEM_USER_ID,
    UNIQUE_VIOLATION,
    Paso,
    _dsn,
    consultar,
    resultados,
)

REVISION = "0046_auth_users_login_cipher"
PADRE = "0045_auth_users_member_unique"
INDICE = "uq_users_email_idx_alive"
FORMA = "ck_users_login_shape"
BLOB_CK = "ck_users_email_cipher_blob"
IDX_CK = "ck_users_email_idx_hex"
INSERTAR = (
    "INSERT INTO auth.users (id, email, email_cipher, email_idx, role, member_id, created_by, "
    "deleted_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)"
)


def blob() -> str:
    return f"apx1.{uuid4()}.A256GCM.AAAAAAAAAAAAAAAA.{'Q' * 40}"


def indice() -> str:
    return uuid4().hex * 2


def socio(
    *,
    idx: str | None = None,
    cifrado: str | None = None,
    email: str | None = None,
    deleted: bool = False,
    role: str = "member",
) -> Paso:
    borrado = datetime(2026, 11, 20, tzinfo=UTC) if deleted else None
    return INSERTAR, [
        uuid4(),
        email,
        cifrado or blob(),
        idx or indice(),
        role,
        uuid4(),
        SYSTEM_USER_ID,
        borrado,
    ]


def personal(*, email: str | None = "p@test.apex", cifrado: str | None = None) -> Paso:
    return INSERTAR, [
        uuid4(),
        email,
        cifrado,
        indice() if cifrado else None,
        "coach",
        None,
        SYSTEM_USER_ID,
        None,
    ]


def _correr(url: str, *escenarios: Sequence[Paso]) -> list[tuple[str, str | None]]:
    return resultados(url, [list(e) for e in escenarios])


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> str:
    return migrated_database


def test_cuelga_de_0045_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_las_columnas_nuevas_son_nulas_y_email_admite_nulo(base: str) -> None:
    filas = consultar(
        base,
        "SELECT column_name, is_nullable, data_type FROM information_schema.columns "
        "WHERE table_schema = 'auth' AND table_name = 'users' "
        "AND column_name IN ('email', 'email_cipher', 'email_idx') ORDER BY column_name",
    )
    assert {f["column_name"]: (f["is_nullable"], f["data_type"]) for f in filas} == {
        "email": ("YES", "text"),
        "email_cipher": ("YES", "text"),
        "email_idx": ("YES", "text"),
    }


def test_una_cuenta_member_lleva_blob_e_indice_y_email_nulo(base: str) -> None:
    ok, con_email, sin_blob, sin_indice = _correr(
        base,
        [socio()],
        [socio(email="socio@test.apex")],
        [(INSERTAR, [uuid4(), None, None, indice(), "member", uuid4(), SYSTEM_USER_ID, None])],
        [(INSERTAR, [uuid4(), None, blob(), None, "member", uuid4(), SYSTEM_USER_ID, None])],
    )
    assert ok == ("", None)
    assert con_email == (CHECK_VIOLATION, FORMA)
    assert sin_blob == (CHECK_VIOLATION, FORMA)
    assert sin_indice == (CHECK_VIOLATION, FORMA)


def test_el_personal_lleva_email_y_no_lleva_blob_ni_indice(base: str) -> None:
    ok, sin_email, con_blob = _correr(
        base,
        [personal()],
        [personal(email=None)],
        [personal(cifrado=blob())],
    )
    assert ok == ("", None)
    assert sin_email == (CHECK_VIOLATION, FORMA)
    assert con_blob == (CHECK_VIOLATION, FORMA)


def test_el_blob_y_el_indice_deben_tener_su_forma(base: str) -> None:
    malo = "texto en claro"
    sin_prefijo = f"apx2.{uuid4()}.A256GCM.AAAAAAAAAAAAAAAA.{'Q' * 40}"
    cuatro_partes = f"apx1.{uuid4()}.A256GCM.AAAAAAAAAAAAAAAA"
    resultado = _correr(
        base,
        [socio(cifrado=malo)],
        [socio(cifrado=sin_prefijo)],
        [socio(cifrado=cuatro_partes)],
        [socio(idx="ABC")],
        [socio(idx="F" * 64)],
    )
    assert resultado[:3] == [(CHECK_VIOLATION, BLOB_CK)] * 3
    assert resultado[3:] == [(CHECK_VIOLATION, IDX_CK)] * 2


def test_el_indice_es_unico_entre_cuentas_vivas(base: str) -> None:
    comun = indice()
    dos_vivas = [socio(idx=comun), socio(idx=comun)]
    una_borrada = [socio(idx=comun, deleted=True), socio(idx=comun)]
    distintos = [socio(), socio()]
    chocan, convive, libres = _correr(base, dos_vivas, una_borrada, distintos)
    assert chocan == (UNIQUE_VIOLATION, INDICE)
    assert convive == ("", None)
    assert libres == ("", None)


def test_el_indice_unico_es_parcial_sobre_las_cuentas_vivas(base: str) -> None:
    (ix,) = consultar(
        base,
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'auth' AND tablename = 'users' "
        "AND indexname = $1",
        INDICE,
    )
    assert "CREATE UNIQUE INDEX" in ix["indexdef"]
    assert "(email_idx)" in ix["indexdef"] and "deleted_at IS NULL" in ix["indexdef"]


async def _sembrar(url: str, sql: str, args: Sequence[object]) -> UUID:
    conexion = await asyncpg.connect(_dsn(url))
    try:
        await conexion.execute(sql, *args)
    finally:
        await conexion.close()
    return args[0]  # type: ignore[return-value]


async def _borrar(url: str, user_id: UUID) -> None:
    conexion = await asyncpg.connect(_dsn(url))
    try:
        await conexion.execute("DELETE FROM auth.users WHERE id = $1", user_id)
    finally:
        await conexion.close()


def test_upgrade_aborta_con_una_cuenta_member_previa_y_solo_dice_el_conteo(
    alembic_config: Config, base: str
) -> None:
    command.downgrade(alembic_config, PADRE)
    correo = f"previo-{uuid4().hex[:8]}@test.apex"
    user_id = asyncio.run(
        _sembrar(
            base,
            "INSERT INTO auth.users (id, email, role, member_id, created_by) "
            "VALUES ($1, $2, 'member', $3, $4)",
            [uuid4(), correo, uuid4(), SYSTEM_USER_ID],
        )
    )
    try:
        with pytest.raises(Exception, match=r"0046: 1 cuenta") as error:
            command.upgrade(alembic_config, REVISION)
        assert correo not in str(error.value) and str(user_id) not in str(error.value)
        (version,) = consultar(base, "SELECT version_num FROM public.alembic_version")
        assert version["version_num"] == PADRE  # DDL transaccional: nada quedó a medias
    finally:
        asyncio.run(_borrar(base, user_id))
        command.upgrade(alembic_config, "head")


def test_downgrade_aborta_si_existe_una_cuenta_member(alembic_config: Config, base: str) -> None:
    user_id = asyncio.run(
        _sembrar(
            base,
            INSERTAR,
            [uuid4(), None, blob(), indice(), "member", uuid4(), SYSTEM_USER_ID, None],
        )
    )
    try:
        with pytest.raises(Exception, match=r"0046: 1 cuenta"):
            command.downgrade(alembic_config, PADRE)
        columnas = consultar(
            base,
            "SELECT 1 FROM information_schema.columns WHERE table_schema = 'auth' "
            "AND table_name = 'users' AND column_name = 'email_cipher'",
        )
        assert len(columnas) == 1  # nada quedó a medias
    finally:
        asyncio.run(_borrar(base, user_id))


def test_el_ciclo_downgrade_upgrade_sin_cuentas_member_vuelve_al_mismo_esquema(
    alembic_config: Config, base: str
) -> None:
    command.downgrade(alembic_config, PADRE)
    try:
        faltan = consultar(
            base,
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'auth' "
            "AND table_name = 'users' AND column_name IN ('email_cipher', 'email_idx')",
        )
        assert faltan == []
        (email,) = consultar(
            base,
            "SELECT is_nullable FROM information_schema.columns WHERE table_schema = 'auth' "
            "AND table_name = 'users' AND column_name = 'email'",
        )
        assert email["is_nullable"] == "NO"
    finally:
        command.upgrade(alembic_config, "head")
