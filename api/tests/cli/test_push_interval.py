"""`push-interval [--set <segundos>] [--as <correo>]` (S10-D7; S10-D4, S10-D39). Rojo D7.

Sin opciones muestra el valor vigente; `--set` lo cambia (60 a 3.600, código 2 fuera de cota con el
rango en el mensaje). En producción `--set` exige `--as` de un admin. Base real con commit.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.cli import app
from app.core.audit import AuditEntry
from app.core.config import Settings
from tests.cli._apoyo import correr
from tests.conftest import CLAVE_PRUEBA, limpiar_tras_dos_sesiones
from tests.factories.users import make_user

Fabrica = async_sessionmaker[AsyncSession]
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
LEER = (
    "SELECT value #>> '{push,send_interval_s}' "
    "FROM settings.settings_sections WHERE key = 'channels'"
)

pytestmark = pytest.mark.usefixtures("reloj")


@pytest.fixture
async def fabrica(engine: AsyncEngine) -> AsyncIterator[Fabrica]:
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        async with engine.begin() as conexion:
            await conexion.execute(text("DELETE FROM settings.settings_sections"))
        await limpiar_tras_dos_sesiones(engine, ultima or 0)


async def _intervalo_guardado(fabrica: Fabrica) -> int | None:
    async with fabrica() as sesion:
        valor = await sesion.scalar(text(LEER))
    return None if valor is None else int(valor)


def _correr(settings: Settings, mp: pytest.MonkeyPatch, *args: str, env: str = "dev") -> Any:
    return correr(app, ["push-interval", *args], env, base=settings, monkeypatch=mp)  # type: ignore[arg-type]


async def test_sin_opciones_muestra_el_valor_por_defecto_y_no_escribe(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch)

    assert r.exit_code == 0, r.output
    assert "push-interval: 300 s" in r.output
    assert "apagado" in r.output
    assert await _intervalo_guardado(fabrica) is None


async def test_set_cambia_el_valor_y_el_siguiente_show_lo_muestra(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--set", "120")

    assert r.exit_code == 0, r.output
    assert "120 s" in r.output
    assert await _intervalo_guardado(fabrica) == 120
    assert "120 s" in _correr(settings_prueba, monkeypatch).output


async def test_set_300_vuelve_al_valor_por_defecto(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _correr(settings_prueba, monkeypatch, "--set", "120")
    r = _correr(settings_prueba, monkeypatch, "--set", "300")

    assert r.exit_code == 0, r.output
    assert await _intervalo_guardado(fabrica) == 300


@pytest.mark.parametrize("segundos", ["59", "3601", "0", "-1", "abc"])
async def test_fuera_de_cota_sale_con_2_y_dice_el_rango_sin_escribir(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch, segundos: str
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--set", segundos)

    assert r.exit_code == 2, r.output
    if segundos != "abc":
        assert "60" in r.output and "3600" in r.output
    assert await _intervalo_guardado(fabrica) is None


async def test_los_limites_60_y_3600_se_aceptan(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _correr(settings_prueba, monkeypatch, "--set", "60").exit_code == 0
    assert await _intervalo_guardado(fabrica) == 60
    assert _correr(settings_prueba, monkeypatch, "--set", "3600").exit_code == 0
    assert await _intervalo_guardado(fabrica) == 3600


async def test_as_atribuye_el_cambio_a_esa_persona_y_lo_audita(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    r = _correr(settings_prueba, monkeypatch, "--set", "90", "--as", admin.email)

    assert r.exit_code == 0, r.output
    async with fabrica() as sesion:
        autor = await sesion.scalar(
            text("SELECT updated_by FROM settings.settings_sections WHERE key = 'channels'")
        )
        filas = await sesion.scalar(
            text("SELECT count(*) FROM audit.audit_log WHERE table_name = :t"),
            {"t": "settings.settings_sections"},
        )
    assert autor == admin.id
    assert filas == 1


async def test_as_que_no_es_admin_activo_sale_con_2_y_no_escribe(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        coach = await make_user(sesion, role="coach", password=CLAVE_PRUEBA)
    r = _correr(settings_prueba, monkeypatch, "--set", "90", "--as", coach.email)

    assert r.exit_code == 2, r.output
    assert await _intervalo_guardado(fabrica) is None


async def test_en_produccion_set_sin_as_sale_con_2(
    fabrica: Fabrica, settings_produccion: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_produccion, monkeypatch, "--set", "90", env="production")

    assert r.exit_code == 2, r.output
    assert "--as" in r.output
    assert await _intervalo_guardado(fabrica) is None


async def test_en_produccion_set_con_as_admin_funciona_y_mostrar_no_pide_as(
    fabrica: Fabrica, settings_produccion: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    args = ("--set", "90", "--as", admin.email)
    r = _correr(settings_produccion, monkeypatch, *args, env="production")
    assert r.exit_code == 0, r.output
    assert await _intervalo_guardado(fabrica) == 90

    r = _correr(settings_produccion, monkeypatch, env="production")
    assert r.exit_code == 0, r.output
    assert "90 s" in r.output


async def test_la_salida_no_lleva_uuid_ni_correos(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    r = _correr(settings_prueba, monkeypatch, "--set", "90", "--as", admin.email)

    assert not UUID_RE.search(r.output) and admin.email not in r.output
