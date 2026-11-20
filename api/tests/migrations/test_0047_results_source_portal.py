"""`0047_results_source_portal` (S10-C1, S10-D32): el origen `portal` de un resultado.

Padre `0046_auth_users_login_cipher`. `ck_wod_results_source` admite `desk`, `kiosk` y `portal`.
La guarda de `0040` sigue impidiendo cambiar `source` (en cualquier sentido), un `pending` del
portal nace sin validación y no exige sucesor mientras sigue vigente. `downgrade` aborta si ya hay
filas `portal`: no se reescribe el origen de un resultado.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.conftest import LIMPIAR_WOD_RESULTS
from tests.migrations._apoyo_notificaciones import consultar, existe, resultados
from tests.migrations.test_0023_attachments import _ejecutar
from tests.migrations.test_0036_results_wod_results import TABLA, fila
from tests.migrations.test_0037_results_immutability import GUARDA, _upd

REVISION = "0047_results_source_portal"
PADRE = "0046_auth_users_login_cipher"
CHECK_VIOLATION = "23514"
CHECK_SOURCE = "ck_wod_results_source"


def _pendiente_del_portal(**cambios: object) -> tuple[str, list[object]]:
    valores: dict[str, object] = {
        "status": "pending",
        "vby": None,
        "vat": None,
        "source": "portal",
    }
    valores.update(cambios)
    return fila(**valores)


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    try:
        yield migrated_database
    finally:
        if existe(migrated_database, TABLA):
            _ejecutar(migrated_database, LIMPIAR_WOD_RESULTS)


def test_cuelga_de_0046_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_el_check_de_source_admite_portal(base: str) -> None:
    (c,) = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS definicion FROM pg_constraint "
        "WHERE conname = $1 AND conrelid = 'results.wod_results'::regclass",
        CHECK_SOURCE,
    )
    assert "portal" in c["definicion"] and "kiosk" in c["definicion"]


def test_un_pending_del_portal_se_inserta_sin_validacion(base: str) -> None:
    assert resultados(base, [[_pendiente_del_portal()]]) == [("", None)]


def test_un_origen_desconocido_sigue_violando_el_check(base: str) -> None:
    salidas = resultados(base, [[fila(source="web")], [fila(source="portal")]])
    assert salidas == [(CHECK_VIOLATION, CHECK_SOURCE), ("", None)]


@pytest.mark.parametrize(
    "origen,destino", [("portal", "desk"), ("desk", "portal"), ("kiosk", "portal")]
)
def test_la_guarda_sigue_impidiendo_cambiar_source(base: str, origen: str, destino: str) -> None:
    rid = uuid4()
    cambio = _upd(rid, f"source = '{destino}'")
    previa = _pendiente_del_portal(id=rid) if origen == "portal" else fila(id=rid, source=origen)
    assert resultados(base, [[previa, cambio]]) == [(GUARDA, None)]


def test_un_pending_del_portal_pasa_a_validated_sin_cambiar_su_origen(base: str) -> None:
    from app.core.context import SYSTEM_USER_ID

    rid = uuid4()
    validar = _upd(
        rid, "status = 'validated', validated_by = $2, validated_at = now()", SYSTEM_USER_ID
    )
    assert resultados(base, [[_pendiente_del_portal(id=rid), validar]]) == [("", None)]


def test_downgrade_aborta_con_filas_del_portal(alembic_config: Config, base: str) -> None:
    insertar, args = _pendiente_del_portal()

    async def sembrar() -> None:
        import asyncpg

        from tests.migrations._apoyo_notificaciones import _dsn

        conexion = await asyncpg.connect(_dsn(base))
        try:
            await conexion.execute(insertar, *args)
        finally:
            await conexion.close()

    asyncio.run(sembrar())
    with pytest.raises(Exception, match=CHECK_SOURCE):
        command.downgrade(alembic_config, PADRE)
    revision = consultar(base, "SELECT version_num FROM public.alembic_version")
    cabeza = ScriptDirectory.from_config(alembic_config).get_current_head()
    assert [r["version_num"] for r in revision] == [cabeza]


def test_ciclo_downgrade_upgrade_sin_filas_del_portal(alembic_config: Config, base: str) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        assert resultados(base, [[_pendiente_del_portal()]])[0][0] == CHECK_VIOLATION
    finally:
        command.upgrade(alembic_config, "head")
    assert resultados(base, [[_pendiente_del_portal()]]) == [("", None)]
