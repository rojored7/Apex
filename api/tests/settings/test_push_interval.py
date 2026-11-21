"""Intervalo del envío push por consola (S10-D7; S10-D4, S10-D39, S10-P16). Rojo D7.

- `set_push_interval(session, seconds, *, by)`: cota de 60 a 3.600, `FOR UPDATE`, sube `version`,
  conserva `enabled` y lo demás, queda auditado.
- `push_schedule(session)`: lee la fila; un valor fuera de cota (edición directa) vale 300.
- `push_send_gate(session_factory, ttl_s=30)`: caché de 30 s con el reloj, último valor leído ante
  un fallo (o apagado si nunca leyó) y UNA alerta `push_interval_invalid` por valor inválido.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import actor_scope
from app.modules.settings import service as settings_service
from app.modules.settings.exceptions import SettingsValidationError
from app.modules.settings.schemas import ChannelsSettings, SectionKey
from app.modules.settings.service import (
    PushSchedule,
    get,
    push_schedule,
    push_send_gate,
    set_push_interval,
    update_section,
)
from tests.core._cripto_apoyo import GrabadoraDeAlertas, alertas
from tests.settings._apoyo import ADMIN_ID, CHANNELS_OK, fila, filas_de_auditoria

__all__ = ["alertas"]

APAGADO_300 = PushSchedule(enabled=False, interval_s=300)
UN_TTL_MAS = timedelta(seconds=31)


@pytest.fixture
async def db(session: AsyncSession) -> AsyncIterator[AsyncSession]:
    with actor_scope(ADMIN_ID):
        yield session


def _fabrica(session: AsyncSession) -> Any:
    @asynccontextmanager
    async def abrir() -> AsyncIterator[AsyncSession]:
        yield session

    return abrir


async def _forzar(session: AsyncSession, push: object) -> None:
    """Escribe `channels.push` directo en la base, sin pasar por el service (edición a mano)."""
    valor = {**CHANNELS_OK, "push": push}
    await session.execute(
        text(
            "INSERT INTO settings.settings_sections "
            "(id, key, value, version, created_by, updated_by) "
            "VALUES (gen_random_uuid(), 'channels', CAST(:v AS jsonb), 1, :u, :u) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"v": json.dumps(valor), "u": ADMIN_ID},
    )


# set_push_interval ------------------------------------------------------------------------------


@pytest.mark.parametrize("segundos", [60, 120, 3600])
async def test_guarda_un_intervalo_dentro_de_cota(db: AsyncSession, segundos: int) -> None:
    salida = await set_push_interval(db, segundos, by=ADMIN_ID)

    assert salida.value["push"] == {"enabled": False, "send_interval_s": segundos}
    leido = await get(db, SectionKey.channels)
    assert isinstance(leido, ChannelsSettings) and leido.push.send_interval_s == segundos


@pytest.mark.parametrize("segundos", [59, 0, -5, 3601, 10**9])
async def test_fuera_de_cota_da_422_con_el_campo_y_no_escribe(
    db: AsyncSession, segundos: int
) -> None:
    with pytest.raises(SettingsValidationError) as capturado:
        await set_push_interval(db, segundos, by=ADMIN_ID)

    assert capturado.value.field == "value.push.send_interval_s"
    assert await fila(db, "channels") is None


async def test_un_booleano_no_es_un_intervalo(db: AsyncSession) -> None:
    with pytest.raises(SettingsValidationError):
        await set_push_interval(db, True, by=ADMIN_ID)


async def test_sin_fila_inserta_con_version_1_y_los_defaults_del_resto(db: AsyncSession) -> None:
    salida = await set_push_interval(db, 120, by=ADMIN_ID)

    assert salida.version == 1 and salida.updated_by == ADMIN_ID
    guardado = await fila(db, "channels")
    assert guardado is not None and guardado["version"] == 1
    assert guardado["value"]["email"]["enabled"] is False
    assert guardado["value"]["push"] == {"enabled": False, "send_interval_s": 120}


async def test_con_fila_sube_la_version_y_conserva_lo_demas(db: AsyncSession) -> None:
    await update_section(db, "channels", {**CHANNELS_OK, "push": {"enabled": True}}, 0, ADMIN_ID)

    salida = await set_push_interval(db, 90, by=ADMIN_ID)

    assert salida.version == 2
    assert salida.value["push"] == {"enabled": True, "send_interval_s": 90}
    assert salida.value["email"] == CHANNELS_OK["email"]
    assert salida.value["whatsapp"] == CHANNELS_OK["whatsapp"]


async def test_un_guardado_del_panel_despues_no_lo_reinicia(db: AsyncSession) -> None:
    await set_push_interval(db, 90, by=ADMIN_ID)
    cuerpo = {**CHANNELS_OK, "push": {"enabled": True, "send_interval_s": 300}}

    salida = await update_section(db, "channels", cuerpo, 1, ADMIN_ID)

    assert salida.value["push"] == {"enabled": True, "send_interval_s": 90}


async def test_el_cambio_queda_auditado_a_nombre_de_quien_lo_hizo(db: AsyncSession) -> None:
    await set_push_interval(db, 90, by=ADMIN_ID)
    await set_push_interval(db, 120, by=ADMIN_ID)

    filas = await filas_de_auditoria(db)

    assert [f["action"] for f in filas] == ["insert", "update"]
    assert all(f["user_id"] == ADMIN_ID for f in filas)
    assert "120" in json.dumps(filas[-1]["after"], default=str)


async def test_dos_cambios_seguidos_dejan_el_ultimo(db: AsyncSession) -> None:
    await set_push_interval(db, 90, by=ADMIN_ID)
    salida = await set_push_interval(db, 600, by=ADMIN_ID)

    assert salida.version == 2 and salida.value["push"]["send_interval_s"] == 600


# push_schedule ----------------------------------------------------------------------------------


async def test_sin_fila_el_horario_es_apagado_con_300(db: AsyncSession) -> None:
    assert await push_schedule(db) == APAGADO_300


async def test_con_fila_lee_enabled_y_el_intervalo(db: AsyncSession) -> None:
    await _forzar(db, {"enabled": True, "send_interval_s": 120})

    assert await push_schedule(db) == PushSchedule(enabled=True, interval_s=120)


async def test_una_fila_vieja_sin_push_vale_apagado_con_300(db: AsyncSession) -> None:
    viejo = {k: v for k, v in CHANNELS_OK.items() if k != "push"}
    await _forzar(db, None)
    await db.execute(
        text(
            "UPDATE settings.settings_sections SET value = CAST(:v AS jsonb) WHERE key='channels'"
        ),
        {"v": json.dumps(viejo)},
    )

    assert await push_schedule(db) == APAGADO_300


@pytest.mark.parametrize("malo", [0, 59, 3601, -1, 10**9, "300", 300.5, True, None])
async def test_un_valor_fuera_de_cota_en_la_fila_se_trata_como_300(
    db: AsyncSession, malo: object
) -> None:
    await _forzar(db, {"enabled": True, "send_interval_s": malo})

    assert await push_schedule(db) == PushSchedule(enabled=True, interval_s=300)


@pytest.mark.parametrize("malo", ["si", 1, None, []])
async def test_un_enabled_que_no_es_booleano_vale_apagado(db: AsyncSession, malo: object) -> None:
    await _forzar(db, {"enabled": malo, "send_interval_s": 120})

    assert await push_schedule(db) == PushSchedule(enabled=False, interval_s=120)


# push_send_gate ---------------------------------------------------------------------------------


@pytest.mark.usefixtures("reloj")
async def test_la_puerta_sin_fila_dice_apagado_con_300(db: AsyncSession) -> None:
    assert await push_send_gate(_fabrica(db))() == APAGADO_300


async def test_la_puerta_cachea_30_segundos_y_despues_ve_el_cambio(
    db: AsyncSession, reloj: FrozenClock
) -> None:
    await _forzar(db, {"enabled": True, "send_interval_s": 300})
    puerta = push_send_gate(_fabrica(db))
    assert await puerta() == PushSchedule(True, 300)

    await set_push_interval(db, 90, by=ADMIN_ID)
    reloj.set(reloj.now_utc() + timedelta(seconds=29))
    assert await puerta() == PushSchedule(True, 300)  # sigue en caché

    reloj.set(reloj.now_utc() + timedelta(seconds=2))
    assert await puerta() == PushSchedule(True, 90)  # rige sin reiniciar


async def test_el_ttl_se_puede_cambiar(db: AsyncSession, reloj: FrozenClock) -> None:
    puerta = push_send_gate(_fabrica(db), ttl_s=5.0)
    assert await puerta() == APAGADO_300
    await set_push_interval(db, 90, by=ADMIN_ID)
    reloj.set(reloj.now_utc() + timedelta(seconds=6))

    assert (await puerta()).interval_s == 90


@pytest.mark.usefixtures("reloj")
async def test_si_nunca_leyo_y_la_base_falla_la_puerta_dice_apagado() -> None:
    @asynccontextmanager
    async def rota() -> AsyncIterator[AsyncSession]:
        raise ConnectionError("base caída")
        yield  # pragma: no cover

    assert await push_send_gate(rota)() == APAGADO_300


async def test_ante_un_fallo_de_lectura_devuelve_el_ultimo_valor_leido(
    db: AsyncSession, reloj: FrozenClock
) -> None:
    await _forzar(db, {"enabled": True, "send_interval_s": 120})
    estado = {"roto": False}

    @asynccontextmanager
    async def intermitente() -> AsyncIterator[AsyncSession]:
        if estado["roto"]:
            raise ConnectionError("base caída")
        yield db

    puerta = push_send_gate(intermitente)
    assert await puerta() == PushSchedule(True, 120)

    estado["roto"] = True
    reloj.set(reloj.now_utc() + UN_TTL_MAS)
    assert await puerta() == PushSchedule(True, 120)


@pytest.mark.usefixtures("reloj")
async def test_un_fallo_de_lectura_se_cachea_el_mismo_ttl(reloj: FrozenClock) -> None:
    llamadas = {"n": 0}

    @asynccontextmanager
    async def contada() -> AsyncIterator[AsyncSession]:
        llamadas["n"] += 1
        raise ConnectionError("base caída")
        yield  # pragma: no cover

    puerta = push_send_gate(contada)
    await puerta()
    await puerta()
    assert llamadas["n"] == 1
    reloj.set(reloj.now_utc() + UN_TTL_MAS)
    await puerta()
    assert llamadas["n"] == 2


async def test_un_valor_fuera_de_cota_da_300_y_una_sola_alerta(
    db: AsyncSession, reloj: FrozenClock, alertas: GrabadoraDeAlertas
) -> None:
    await _forzar(db, {"enabled": True, "send_interval_s": 5})
    puerta = push_send_gate(_fabrica(db))

    for _ in range(3):  # tres lecturas reales (el caché vence cada vez)
        assert await puerta() == PushSchedule(True, 300)
        reloj.set(reloj.now_utc() + UN_TTL_MAS)

    assert alertas.codigos.count("push_interval_invalid") == 1
    assert settings_service.PUSH_INTERVAL_INVALID_ALERT == "push_interval_invalid"
    assert alertas.enviadas[0][1] == {}  # sin valores ni datos


async def test_un_valor_valido_no_alerta_y_corregirlo_rearma_la_alerta(
    db: AsyncSession, reloj: FrozenClock, alertas: GrabadoraDeAlertas
) -> None:
    puerta = push_send_gate(_fabrica(db))

    async def leer_con(valor: int) -> PushSchedule:
        await _forzar(db, {"enabled": True, "send_interval_s": valor})
        reloj.set(reloj.now_utc() + UN_TTL_MAS)
        return await puerta()

    assert await leer_con(120) == PushSchedule(True, 120)
    assert alertas.codigos == []
    await leer_con(5)
    assert await leer_con(120) == PushSchedule(True, 120)
    await leer_con(4)

    assert alertas.codigos.count("push_interval_invalid") == 2
