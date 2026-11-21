"""La lectura de `channels` de los avisos tolera un `send_interval_s` fuera de cota (S10-D88).

La puerta del push ya lo trata como 300 con UNA alerta (`push_interval_invalid`); el envío, la
generación y `wa_link` leían la sección con el esquema estricto y habrían fallado con una edición
directa en la base. Ahora los tres usan `settings.service.channels`, tolerante igual que la
puerta: 300, una sola alerta hasta que vuelve un valor válido, y el resto de la sección intacto.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID
from app.modules.notifications import generate, sending
from app.modules.settings import service as settings_service
from app.modules.settings.schemas import ChannelsSettings
from tests.core._cripto_apoyo import GrabadoraDeAlertas, alertas
from tests.settings._apoyo import CHANNELS_OK

__all__ = ["alertas"]


@pytest.fixture(autouse=True)
def _rearmar_alerta() -> None:
    settings_service._channels_interval_alerted[0] = False


async def _forzar(session: AsyncSession, push: object) -> None:
    valor = {**CHANNELS_OK, "push": push}
    await session.execute(
        text(
            "INSERT INTO settings.settings_sections "
            "(id, key, value, version, created_by, updated_by) "
            "VALUES (gen_random_uuid(), 'channels', CAST(:v AS jsonb), 1, :u, :u) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"v": json.dumps(valor), "u": SYSTEM_USER_ID},
    )


def _fabrica(session: AsyncSession) -> Any:
    @asynccontextmanager
    async def abrir() -> AsyncIterator[AsyncSession]:
        yield session

    return abrir


@pytest.mark.parametrize("malo", [0, 59, 3601, "300", True, None])
async def test_channels_da_300_y_conserva_el_resto(session: AsyncSession, malo: object) -> None:
    await _forzar(session, {"enabled": True, "send_interval_s": malo})

    valor = await settings_service.channels(session)

    assert isinstance(valor, ChannelsSettings)
    assert (valor.push.enabled, valor.push.send_interval_s) == (True, 300)
    assert valor.whatsapp.country_code == CHANNELS_OK["whatsapp"]["country_code"]


async def test_un_valor_valido_o_sin_fila_se_lee_igual_que_antes(session: AsyncSession) -> None:
    assert (await settings_service.channels(session)).push.enabled is False  # sin fila
    await _forzar(session, {"enabled": True, "send_interval_s": 120})
    assert (await settings_service.channels(session)).push.send_interval_s == 120


async def test_el_envio_la_generacion_y_wa_link_leen_con_la_tolerante(
    session: AsyncSession, alertas: GrabadoraDeAlertas
) -> None:
    await _forzar(session, {"enabled": True, "send_interval_s": 5})

    config = await sending._channels_config(_fabrica(session))
    habilitados = await generate._enabled_channels(session)

    assert config.push.send_interval_s == 300 and habilitados["push"] is True
    assert alertas.codigos.count("push_interval_invalid") == 1, "una sola alerta entre lecturas"


async def test_corregir_el_valor_rearma_la_alerta(
    session: AsyncSession, alertas: GrabadoraDeAlertas
) -> None:
    await _forzar(session, {"enabled": True, "send_interval_s": 5})
    await settings_service.channels(session)
    await _forzar(session, {"enabled": True, "send_interval_s": 120})
    await settings_service.channels(session)
    await _forzar(session, {"enabled": True, "send_interval_s": 4})
    await settings_service.channels(session)

    assert alertas.codigos.count("push_interval_invalid") == 2


async def test_otro_error_de_validacion_sigue_siendo_estricto(session: AsyncSession) -> None:
    await _forzar(session, {"enabled": True, "send_interval_s": 120})
    await session.execute(
        text(
            "UPDATE settings.settings_sections SET value = jsonb_set(value, '{whatsapp,x}', '1') "
            "WHERE key = 'channels'"
        )
    )
    with pytest.raises(Exception, match="whatsapp"):
        await settings_service.channels(session)
