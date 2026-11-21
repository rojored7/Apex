"""`0050_channel_prefs_push` (S10-D3, US-193; S10-D37). Rojo D3.

Padre `0049_members_push_subscriptions`. `ck_member_channel_preferences_channel` pasa de
`email|whatsapp_link` a `email|whatsapp_link|push`:
- una fila `push` entra; un canal desconocido (`sms`, `telegram`) sigue violando el CHECK;
- el único `(member_id, channel)` y el resto de la tabla no cambian;
- `downgrade` borra las preferencias `push` (un interruptor del socio, no un dato de negocio; la
  auditoría queda intacta) y
  repone el CHECK de dos valores; las de `email` y `whatsapp_link` sobreviven;
- la cabeza sigue siendo una sola.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    SYSTEM_USER_ID,
    UNIQUE_VIOLATION,
    _dsn,
    consultar,
    insert,
    resultados,
)
from tests.migrations.test_0049_members_push_subscriptions import _socio, insert_members

REVISION = "0050_channel_prefs_push"
PADRE = "0049_members_push_subscriptions"
TABLA = "members.member_channel_preferences"
CHECK = "ck_member_channel_preferences_channel"
UNICO = "uq_member_channel_preferences_member_id_channel"


def _preferencia(member_id: object, canal: str, activo: bool = True) -> tuple[str, list[object]]:
    sql, args = insert(
        "x",
        {
            "id": uuid4(),
            "created_by": SYSTEM_USER_ID,
            "member_id": member_id,
            "channel": canal,
            "active": activo,
        },
    )
    return sql.replace("notifications.x", TABLA), args


def _escenario(canales: list[str]) -> list[tuple[str, list[object]]]:
    socio = _socio()
    return [insert_members(socio), *[_preferencia(socio["id"], c) for c in canales]]


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    yield migrated_database


def test_cuelga_de_0049_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_el_check_de_canal_admite_push(base: str) -> None:
    (c,) = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS definicion FROM pg_constraint "
        "WHERE conname = $1 AND conrelid = 'members.member_channel_preferences'::regclass",
        CHECK,
    )
    for canal in ("email", "whatsapp_link", "push"):
        assert f"'{canal}'" in c["definicion"]


def test_una_preferencia_push_entra_y_las_demas_siguen_entrando(base: str) -> None:
    salidas = resultados(
        base,
        [
            _escenario(["push"]),
            _escenario(["email", "whatsapp_link", "push"]),
        ],
    )
    assert salidas == [("", None), ("", None)]


@pytest.mark.parametrize("canal", ["sms", "telegram", "PUSH", ""])
def test_un_canal_desconocido_sigue_violando_el_check(base: str, canal: str) -> None:
    assert resultados(base, [_escenario([canal])]) == [(CHECK_VIOLATION, CHECK)]


def test_el_unico_por_socio_y_canal_sigue_vigente_para_push(base: str) -> None:
    assert resultados(base, [_escenario(["push", "push"])]) == [(UNIQUE_VIOLATION, UNICO)]


def test_ciclo_downgrade_upgrade_borra_solo_las_preferencias_push(
    alembic_config: Config, base: str
) -> None:
    socio = _socio()
    pasos = [
        insert_members(socio),
        _preferencia(socio["id"], "email"),
        _preferencia(socio["id"], "push"),
    ]

    async def sembrar() -> None:
        conexion = await asyncpg.connect(_dsn(base))
        try:
            for sql, args in pasos:
                await conexion.execute(sql, *args)
        finally:
            await conexion.close()

    asyncio.run(sembrar())
    try:
        command.downgrade(alembic_config, PADRE)
        quedan = consultar(
            base,
            "SELECT channel FROM members.member_channel_preferences WHERE member_id = $1",
            socio["id"],
        )
        assert [r["channel"] for r in quedan] == ["email"]
        assert resultados(base, [_escenario(["push"])]) == [(CHECK_VIOLATION, CHECK)]
    finally:
        command.upgrade(alembic_config, "head")
        consultar(
            base, "DELETE FROM members.member_channel_preferences WHERE member_id = $1", socio["id"]
        )
        consultar(base, "DELETE FROM members.members WHERE id = $1", socio["id"])
    assert resultados(base, [_escenario(["push"])]) == [("", None)]
