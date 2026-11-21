"""El canal `push` en `settings.channels` (S10-D5, US-194 CA4; S10-D39; S10-P16). # Rojo D5

- `push {enabled=false, send_interval_s=300}` con cota de 60 a 3.600 y cerrado (`extra="forbid"`).
- Las filas guardadas sin `push` validan por el valor por defecto (filas viejas).
- El `PATCH` del panel NO cambia `send_interval_s`: lo conserva el guardado (o 300 si no hay valor
  válido); solo la consola lo cambia (S10-D7).
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.settings.exceptions import SettingsValidationError
from app.modules.settings.schemas import ChannelsSettings, SectionKey
from app.modules.settings.service import (
    defaults_for,
    get,
    get_section,
    update_section,
    validate_section,
)
from tests.conftest import Cabeceras, CrearUsuario, UsuarioPrueba
from tests.settings._apoyo import ADMIN_ID, API, CHANNELS_OK, fila

RUTA = f"{API}/settings/channels"
VIEJO: dict[str, Any] = {k: v for k, v in CHANNELS_OK.items() if k != "push"}


def _con_push(**push: Any) -> dict[str, Any]:
    valor = copy.deepcopy(CHANNELS_OK)
    valor["push"] = {"enabled": False, "send_interval_s": 300, **push}
    return valor


async def _forzar(session: AsyncSession, valor: dict[str, Any]) -> None:
    """Escribe el `value` guardado directo en la base (lo que un operador haría), sin tocar la
    versión."""
    await session.execute(
        text(
            "UPDATE settings.settings_sections SET value = CAST(:v AS jsonb) WHERE key = 'channels'"
        ),
        {"v": json.dumps(valor)},
    )
    await session.commit()


# Esquema ----------------------------------------------------------------------------------------


def test_el_valor_por_defecto_de_push_esta_apagado_con_300_segundos() -> None:
    assert ChannelsSettings().push.model_dump() == {"enabled": False, "send_interval_s": 300}
    assert defaults_for(SectionKey.channels)["push"] == {"enabled": False, "send_interval_s": 300}


def test_una_fila_vieja_sin_push_valida_por_el_valor_por_defecto() -> None:
    valido = validate_section(SectionKey.channels, VIEJO)
    assert isinstance(valido, ChannelsSettings)
    assert valido.push.model_dump() == {"enabled": False, "send_interval_s": 300}


@pytest.mark.parametrize("segundos", [60, 300, 3600])
def test_el_intervalo_dentro_de_cota_valida(segundos: int) -> None:
    valido = validate_section(SectionKey.channels, _con_push(send_interval_s=segundos))
    assert isinstance(valido, ChannelsSettings) and valido.push.send_interval_s == segundos


@pytest.mark.parametrize("segundos", [59, 0, -1, 3601, 10**9, True, "300", 300.5, None])
def test_el_intervalo_fuera_de_cota_o_de_otro_tipo_da_422_con_el_campo(segundos: object) -> None:
    with pytest.raises(SettingsValidationError) as capturado:
        validate_section(SectionKey.channels, _con_push(send_interval_s=segundos))
    assert capturado.value.field == "value.push.send_interval_s"


@pytest.mark.parametrize(
    ("push", "campo"),
    [
        ({"enabled": "si"}, "value.push.enabled"),
        ({"vapid_private_key": "x"}, "value.push.vapid_private_key"),
        ({"endpoint": "https://fcm.googleapis.com/x"}, "value.push.endpoint"),
    ],
)
def test_push_es_cerrado_y_enabled_es_booleano(push: dict[str, Any], campo: str) -> None:
    with pytest.raises(SettingsValidationError) as capturado:
        validate_section(SectionKey.channels, _con_push(**push))
    assert capturado.value.field == campo


# Lectura ----------------------------------------------------------------------------------------


async def test_sin_fila_la_seccion_muestra_push_apagado(session: AsyncSession) -> None:
    with actor_scope(ADMIN_ID):
        salida = await get_section(session, "channels")
    assert salida.value["push"] == {"enabled": False, "send_interval_s": 300}


async def test_una_fila_guardada_sin_push_se_lee_con_el_valor_por_defecto(
    session: AsyncSession,
) -> None:
    with actor_scope(ADMIN_ID):
        await update_section(session, "channels", VIEJO, 0, ADMIN_ID)
        await _forzar(session, VIEJO)
        leido = await get(session, SectionKey.channels)
    assert isinstance(leido, ChannelsSettings)
    assert leido.push.model_dump() == {"enabled": False, "send_interval_s": 300}


# El PATCH no cambia el intervalo -----------------------------------------------------------------


async def test_el_primer_guardado_ignora_el_intervalo_del_cuerpo(session: AsyncSession) -> None:
    with actor_scope(ADMIN_ID):
        salida = await update_section(
            session, "channels", _con_push(enabled=True, send_interval_s=120), 0, ADMIN_ID
        )
    assert salida.value["push"] == {"enabled": True, "send_interval_s": 300}
    guardado = await fila(session, "channels")
    assert guardado is not None and guardado["value"]["push"]["send_interval_s"] == 300


async def test_un_guardado_posterior_conserva_el_intervalo_de_la_consola(
    session: AsyncSession,
) -> None:
    with actor_scope(ADMIN_ID):
        await update_section(session, "channels", _con_push(), 0, ADMIN_ID)
        await _forzar(session, _con_push(send_interval_s=600))
        salida = await update_section(
            session, "channels", _con_push(enabled=True, send_interval_s=90), 1, ADMIN_ID
        )
    assert salida.version == 2
    assert salida.value["push"] == {"enabled": True, "send_interval_s": 600}
    guardado = await fila(session, "channels")
    assert guardado is not None and guardado["value"]["push"]["send_interval_s"] == 600


@pytest.mark.parametrize(
    "push_guardado",
    [None, {"enabled": False, "send_interval_s": 10}, {"enabled": False}, "basura"],
    ids=["sin_push", "fuera_de_cota", "sin_intervalo", "no_es_objeto"],
)
async def test_sin_un_intervalo_guardado_valido_el_panel_deja_300(
    session: AsyncSession, push_guardado: object
) -> None:
    with actor_scope(ADMIN_ID):
        await update_section(session, "channels", _con_push(), 0, ADMIN_ID)
        crudo = dict(VIEJO)
        if push_guardado is not None:
            crudo["push"] = push_guardado
        await _forzar(session, crudo)
        salida = await update_section(
            session, "channels", _con_push(send_interval_s=900), 1, ADMIN_ID
        )
    assert salida.value["push"]["send_interval_s"] == 300


async def test_un_cuerpo_con_intervalo_fuera_de_cota_se_rechaza_aunque_se_ignore(
    session: AsyncSession,
) -> None:
    with actor_scope(ADMIN_ID), pytest.raises(SettingsValidationError):
        await update_section(session, "channels", _con_push(send_interval_s=5), 0, ADMIN_ID)


async def test_por_http_el_patch_conserva_el_intervalo_y_responde_con_el_valor_guardado(
    app_http: AsyncClient, usuario_real: CrearUsuario, cabeceras: Cabeceras
) -> None:
    admin: UsuarioPrueba = await usuario_real("admin")
    r = await app_http.patch(
        RUTA,
        headers=cabeceras(admin),
        json={"value": _con_push(enabled=True, send_interval_s=61), "version": 0},
    )
    assert r.status_code == 200, r.text
    assert r.json()["value"]["push"] == {"enabled": True, "send_interval_s": 300}
    leido = await app_http.get(RUTA, headers=cabeceras(admin))
    assert leido.json()["value"]["push"] == {"enabled": True, "send_interval_s": 300}
