"""`cbom [--format json|cyclonedx] [--out <archivo>] [--as <correo>]` (S10-Q1; S10-D57). Rojo Q1.

Por omisión escribe a la salida estándar y NADA más; `--out` crea con `O_EXCL` (no pisa). Audita
`export` sobre `crypto.crypto_keys`. En producción exige `--as` de un admin. No lleva material ni
referencias de llaves. Base real con commit.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.cli import app
from app.core.audit import AuditEntry
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID
from app.core.crypto.models import CryptoKey
from tests.cli._apoyo import correr
from tests.conftest import CLAVE_PRUEBA, limpiar_tras_dos_sesiones
from tests.crypto._cyclonedx import errores_de_esquema
from tests.crypto.conftest import limpiar_llaves_con_commit
from tests.factories.users import make_user

Fabrica = async_sessionmaker[AsyncSession]
CLASE = "cbom.prueba"
MATERIAL = b"vault:v1:QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo0123456789+/=="

pytestmark = pytest.mark.usefixtures("reloj")


@pytest.fixture
async def fabrica(engine: AsyncEngine) -> AsyncIterator[Fabrica]:
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    fabrica = async_sessionmaker(engine, expire_on_commit=False)
    await limpiar_llaves_con_commit(engine)  # `crypto_keys` nunca se borra: solo con triggers off
    async with fabrica() as sesion:
        for proposito, algoritmo, estado, version in (
            ("encrypt", "A256GCM", "decrypt_only", 1),
            ("encrypt", "A256GCM", "active", 2),
            ("sign", "Ed25519", "active", 1),
        ):
            sesion.add(
                CryptoKey(
                    purpose=proposito,
                    data_class=CLASE,
                    algorithm=algoritmo,
                    provider="openbao" if proposito == "sign" else "local",
                    version=version,
                    state=estado,
                    wrapped_material=MATERIAL,
                    # `0056`: la forma del material (`vault:v`) manda sobre el proveedor de la fila
                    wrap_algorithm="reference" if proposito == "sign" else "transit-aes256-gcm96",
                    public_key="A" * 43 + "=" if proposito == "sign" else None,
                    created_by=SYSTEM_USER_ID,
                )
            )
        await sesion.commit()
    try:
        yield fabrica
    finally:
        await limpiar_llaves_con_commit(engine)
        await limpiar_tras_dos_sesiones(engine, ultima or 0)


def _correr(settings: Settings, mp: pytest.MonkeyPatch, *args: str, env: str = "dev") -> Any:
    return correr(app, ["cbom", *args], env, base=settings, monkeypatch=mp)  # type: ignore[arg-type]


async def _exports(fabrica: Fabrica) -> list[Any]:
    async with fabrica() as sesion:
        return list(
            (
                await sesion.execute(
                    text(
                        "SELECT after, user_id FROM audit.audit_log "
                        "WHERE table_name = 'crypto.crypto_keys' AND action = 'export' ORDER BY seq"
                    )
                )
            ).mappings()
        )


# Formatos ---------------------------------------------------------------------------------------


async def test_por_omision_es_el_json_interno_en_la_salida_estandar(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch)

    assert r.exit_code == 0, r.output
    cuerpo = json.loads(r.stdout)
    assert cuerpo["format"] == "apex-cbom/1"
    assert {k["data_class"] for k in cuerpo["keys"]} >= {CLASE}


async def test_format_json_explicito_igual_al_defecto(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--format", "json")

    assert r.exit_code == 0, r.output
    assert json.loads(r.stdout)["format"] == "apex-cbom/1"


async def test_format_cyclonedx_es_un_bom_valido_en_la_salida_estandar(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--format", "cyclonedx")

    assert r.exit_code == 0, r.output
    bom = json.loads(r.stdout)
    assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.6"
    assert errores_de_esquema(bom) == []
    refs = {c["bom-ref"] for c in bom["components"]}
    assert sum(1 for ref in refs if re.fullmatch(r"[0-9a-f-]{36}", ref)) >= 3


async def test_un_formato_desconocido_sale_con_2_y_no_audita(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--format", "xml")

    assert r.exit_code == 2, r.output
    assert await _exports(fabrica) == []


@pytest.mark.parametrize("formato", ["json", "cyclonedx"])
async def test_ningun_formato_trae_material_ni_referencias(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch, formato: str
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--format", formato)

    assert r.exit_code == 0, r.output
    for prohibido in ("vault:", "QUJDREVG", "wrapped", "public_key", "A" * 43):
        assert prohibido not in r.stdout, prohibido


# Auditoría --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formato", "etiqueta"), [("json", "apex-cbom/1"), ("cyclonedx", "CycloneDX/1.6")]
)
async def test_deja_una_fila_export_con_el_conteo_y_el_formato(
    fabrica: Fabrica,
    settings_prueba: Settings,
    monkeypatch: pytest.MonkeyPatch,
    formato: str,
    etiqueta: str,
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--format", formato)

    assert r.exit_code == 0, r.output
    (fila,) = await _exports(fabrica)
    assert fila["after"]["format"] == etiqueta
    assert fila["after"]["count"] >= 3
    assert fila["user_id"] == SYSTEM_USER_ID


async def test_as_atribuye_la_exportacion_a_esa_persona(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    r = _correr(settings_prueba, monkeypatch, "--as", admin.email)

    assert r.exit_code == 0, r.output
    (fila,) = await _exports(fabrica)
    assert fila["user_id"] == admin.id
    assert admin.email not in r.stdout


async def test_as_que_no_es_admin_sale_con_2_sin_cuerpo_ni_auditoria(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        coach = await make_user(sesion, role="coach", password=CLAVE_PRUEBA)
    r = _correr(settings_prueba, monkeypatch, "--as", coach.email)

    assert r.exit_code == 2, r.output
    assert "apex-cbom" not in r.stdout
    assert await _exports(fabrica) == []


# Producción -------------------------------------------------------------------------------------


async def test_en_produccion_sin_as_sale_con_2_sin_cuerpo_ni_auditoria(
    fabrica: Fabrica, settings_produccion: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_produccion, monkeypatch, env="production")

    assert r.exit_code == 2, r.output
    assert "--as" in r.output
    assert "apex-cbom" not in r.stdout
    assert await _exports(fabrica) == []


async def test_en_produccion_con_as_admin_funciona(
    fabrica: Fabrica, settings_produccion: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    r = _correr(
        settings_produccion,
        monkeypatch,
        "--format",
        "cyclonedx",
        "--as",
        admin.email,
        env="production",
    )

    assert r.exit_code == 0, r.output
    assert json.loads(r.stdout)["bomFormat"] == "CycloneDX"


async def test_en_produccion_rechaza_db_timeouts_off(
    fabrica: Fabrica, settings_produccion: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with fabrica() as sesion:
        admin = await make_user(sesion, role="admin", password=CLAVE_PRUEBA)
    r = correr(
        app,
        ["--db-timeouts", "off", "cbom", "--as", admin.email],
        "production",
        base=settings_produccion,
        monkeypatch=monkeypatch,
    )

    assert r.exit_code == 2, r.output
    assert await _exports(fabrica) == []


# --out ------------------------------------------------------------------------------------------


async def test_out_crea_el_archivo_y_no_escribe_el_cuerpo_en_la_salida(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    destino = tmp_path / "cbom.cdx.json"
    r = _correr(settings_prueba, monkeypatch, "--format", "cyclonedx", "--out", str(destino))

    assert r.exit_code == 0, r.output
    assert "bomFormat" not in r.stdout
    assert errores_de_esquema(json.loads(destino.read_text(encoding="utf-8"))) == []
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(destino).st_mode) == 0o600
    assert len(await _exports(fabrica)) == 1


async def test_out_no_pisa_un_archivo_existente_y_no_audita(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    destino = tmp_path / "ya-existe.json"
    destino.write_text("intacto", encoding="utf-8")
    r = _correr(settings_prueba, monkeypatch, "--out", str(destino))

    assert r.exit_code == 2, r.output
    assert destino.read_text(encoding="utf-8") == "intacto"
    assert await _exports(fabrica) == []


async def test_out_en_una_carpeta_inexistente_sale_con_2_y_no_audita(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--out", str(tmp_path / "no" / "esta.json"))

    assert r.exit_code == 2, r.output
    assert await _exports(fabrica) == []


# Salida -----------------------------------------------------------------------------------------


async def test_la_salida_de_error_no_lleva_correos_ni_material(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _correr(settings_prueba, monkeypatch, "--as", "nadie@ejemplo.local")

    assert r.exit_code == 2, r.output
    assert "vault:" not in r.output


async def test_el_numero_de_serie_cambia_en_cada_corrida_cyclonedx(
    fabrica: Fabrica, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    primera = json.loads(_correr(settings_prueba, monkeypatch, "--format", "cyclonedx").stdout)
    segunda = json.loads(_correr(settings_prueba, monkeypatch, "--format", "cyclonedx").stdout)

    assert primera["serialNumber"] != segunda["serialNumber"]


def test_la_salida_no_sigue_enlaces_simbolicos() -> None:
    """PY-L6 (V7, S10-D106): `--out` abre con O_EXCL y O_NOFOLLOW (donde el sistema lo da)."""
    import os

    from app.cli_ops import cbom

    nofollow = getattr(os, "O_NOFOLLOW", 0)
    assert cbom.NOFOLLOW == nofollow
    assert cbom.OUT_FLAGS & nofollow == nofollow
    assert cbom.OUT_FLAGS & os.O_EXCL
