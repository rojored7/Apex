"""`0045_auth_users_member_unique` (S10-A1, US-185; S10-D24, S10-D25). Rojo A1.

Padre `0044_body_metrics_time_checks`. Índice único parcial `uq_users_member_id_alive` sobre
`auth.users (member_id) WHERE role = 'member' AND deleted_at IS NULL`: un socio tiene a lo sumo
una cuenta `member` viva. Una cuenta dada de baja no cuenta y el personal (`admin`, `coach`) no
entra en el índice. `upgrade` aborta nombrando solo el conteo si ya hay un socio con dos cuentas
vivas; `downgrade` quita el índice. Cada escenario corre en una transacción que se revierte.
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
    SYSTEM_USER_ID,
    UNIQUE_VIOLATION,
    Paso,
    _dsn,
    consultar,
    resultados,
)

REVISION = "0045_auth_users_member_unique"
PADRE = "0044_body_metrics_time_checks"
INDICE = "uq_users_member_id_alive"
INSERTAR = (
    "INSERT INTO auth.users (id, email, email_cipher, email_idx, role, member_id, created_by, "
    "deleted_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)"
)


def usuario(member_id: UUID, *, role: str = "member", deleted: bool = False) -> Paso:
    borrado = datetime(2026, 11, 20, tzinfo=UTC) if deleted else None
    # S10-A2 (`0046`): una cuenta `member` lleva blob e índice y `email` nulo; el personal, `email`.
    es_socio = role == "member"
    return INSERTAR, [
        uuid4(),
        None if es_socio else f"u-{uuid4().hex[:12]}@test.apex",
        f"apx1.{uuid4()}.A256GCM.AAAAAAAAAAAAAAAA.{'Q' * 40}" if es_socio else None,
        uuid4().hex * 2 if es_socio else None,
        role,
        member_id,
        SYSTEM_USER_ID,
        borrado,
    ]


def _correr(url: str, *escenarios: Sequence[Paso]) -> list[tuple[str, str | None]]:
    return resultados(url, [list(e) for e in escenarios])


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> str:
    return migrated_database


def test_cuelga_de_0044_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_el_indice_es_unico_y_parcial(base: str) -> None:
    (ix,) = consultar(
        base,
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'auth' AND tablename = 'users' "
        "AND indexname = $1",
        INDICE,
    )
    definicion = ix["indexdef"]
    assert "CREATE UNIQUE INDEX" in definicion
    assert "(member_id)" in definicion
    assert "role = 'member'" in definicion and "deleted_at IS NULL" in definicion


def test_dos_cuentas_member_vivas_del_mismo_socio_chocan(base: str) -> None:
    socio = uuid4()
    (resultado,) = _correr(base, [usuario(socio), usuario(socio)])
    assert resultado == (UNIQUE_VIOLATION, INDICE)


def test_una_cuenta_borrada_no_cuenta(base: str) -> None:
    socio = uuid4()
    ok = [usuario(socio, deleted=True), usuario(socio)]
    dos_borradas = [usuario(socio, deleted=True), usuario(socio, deleted=True)]
    assert _correr(base, ok, dos_borradas) == [("", None), ("", None)]


def test_cuentas_de_socios_distintos_y_personal_no_chocan(base: str) -> None:
    uno, otro = uuid4(), uuid4()
    distintos = [usuario(uno), usuario(otro)]
    personal = [usuario(uno, role="coach"), usuario(uno, role="coach"), usuario(uno)]
    assert _correr(base, distintos, personal) == [("", None), ("", None)]


async def _sembrar_duplicados(url: str, socio: UUID) -> list[UUID]:
    conexion = await asyncpg.connect(_dsn(url))
    ids: list[UUID] = []
    try:
        for _ in range(2):
            # Esquema de `0044`: aún no existen `email_cipher` ni `email_idx` (A2).
            ident = uuid4()
            await conexion.execute(
                "INSERT INTO auth.users (id, email, role, member_id, created_by) "
                "VALUES ($1, $2, 'member', $3, $4)",
                ident,
                f"u-{uuid4().hex[:12]}@test.apex",
                socio,
                SYSTEM_USER_ID,
            )
            ids.append(ident)
    finally:
        await conexion.close()
    return ids


async def _borrar(url: str, ids: list[UUID]) -> None:
    conexion = await asyncpg.connect(_dsn(url))
    try:
        await conexion.execute("DELETE FROM auth.users WHERE id = ANY($1::uuid[])", ids)
    finally:
        await conexion.close()


def test_upgrade_aborta_con_duplicados_y_no_nombra_al_socio(
    alembic_config: Config, base: str
) -> None:
    socio = uuid4()
    command.downgrade(alembic_config, PADRE)
    ids = asyncio.run(_sembrar_duplicados(base, socio))
    try:
        with pytest.raises(Exception, match=r"0045: 1 socio") as error:
            command.upgrade(alembic_config, REVISION)
        assert str(socio) not in str(error.value)
        (version,) = consultar(base, "SELECT version_num FROM public.alembic_version")
        assert version["version_num"] == PADRE  # DDL transaccional: nada quedó a medias
    finally:
        asyncio.run(_borrar(base, ids))
        command.upgrade(alembic_config, "head")


def test_ciclo_downgrade_upgrade(alembic_config: Config, base: str) -> None:
    command.downgrade(alembic_config, PADRE)
    try:
        assert consultar(base, "SELECT 1 FROM pg_indexes WHERE indexname = $1", INDICE) == []
    finally:
        command.upgrade(alembic_config, "head")
    assert len(consultar(base, "SELECT 1 FROM pg_indexes WHERE indexname = $1", INDICE)) == 1
