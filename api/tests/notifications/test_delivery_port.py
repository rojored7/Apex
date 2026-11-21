"""Puerto `Delivery` del motor de envío (S10-D4; S10-D38). # Rojo D4

Un `Delivery` doble (sin correo, sin contactos) recorre el motor de `sending.py`: omisión por
canal apagado, omisión por motivo de `prepare`, envío, fallo, intento contado y evento con el
`channel_name` del `Delivery`. Es la red del motor; el comportamiento del correo lo cubren las
pruebas existentes de `test_sending*.py`, que no cambian de afirmaciones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.notifications.channels.base import ChannelResult
from app.modules.notifications.models import Notification
from app.modules.notifications.sending import Delivery, send_pending
from app.modules.notifications.service import NotificationFailed, NotificationSent
from app.modules.settings.schemas import ChannelsSettings
from tests.notifications._apoyo_avisos import HOY, eventos_de
from tests.notifications._apoyo_envio import (
    OK,
    aviso_correo,
    estado_de,
    fallo,
    habilitar_correo,
    regla_correo,
    socio_con_correo,
)

Fabrica = async_sessionmaker[AsyncSession]

pytestmark = pytest.mark.usefixtures("bus_confirmado", "reloj")


@dataclass
class DeliveryDoble:
    """Un `Delivery` de prueba: `prepare` devuelve `objetivo` (o el motivo de omisión)."""

    channel_name: str = "email"
    habilitado: bool = True
    configured: bool = True
    objetivo: object | str = ("destino",)
    resultados: list[ChannelResult] = field(default_factory=lambda: [OK])
    llamadas: list[str] = field(default_factory=list)
    enviados: list[object] = field(default_factory=list)
    cerrados: list[tuple[object, ChannelResult]] = field(default_factory=list)

    def enabled(self, config: ChannelsSettings) -> bool:
        self.llamadas.append("enabled")
        return self.habilitado

    async def prepare(
        self, session: AsyncSession, aviso: Notification, config: ChannelsSettings
    ) -> object | str:
        self.llamadas.append("prepare")
        return self.objetivo

    async def deliver(self, target: object) -> ChannelResult:
        self.llamadas.append("deliver")
        self.enviados.append(target)
        return self.resultados[min(len(self.enviados) - 1, len(self.resultados) - 1)]

    async def after(self, sf: Any, target: object, result: ChannelResult) -> None:
        self.llamadas.append("after")
        self.cerrados.append((target, result))


async def _aviso(fabrica: Fabrica, **cambios: Any) -> Notification:
    await habilitar_correo(fabrica)
    miembro = await socio_con_correo(fabrica)
    return await aviso_correo(fabrica, await regla_correo(fabrica), miembro, **cambios)


async def test_el_doble_cumple_el_puerto_y_el_motor_envia_lo_que_prepare_devuelve(
    fabrica: Fabrica,
) -> None:
    aviso = await _aviso(fabrica)
    doble: Delivery = DeliveryDoble(objetivo=("el", "destino"))  # type: ignore[assignment]
    enviado = eventos_de(NotificationSent)

    resultado = await send_pending(fabrica, HOY, delivery=doble)

    assert (resultado.enviados, resultado.fallidos, resultado.omitidos) == (1, 0, 0)
    assert doble.enviados == [("el", "destino")]  # type: ignore[attr-defined]
    assert doble.cerrados == [(("el", "destino"), OK)]  # type: ignore[attr-defined]
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("sent", 1, None)
    assert [(e.notification_id, e.channel) for e in enviado.vistos] == [(aviso.id, "email")]


async def test_un_motivo_de_prepare_omite_el_aviso_sin_gastar_intento_ni_enviar(
    fabrica: Fabrica,
) -> None:
    aviso = await _aviso(fabrica)
    doble = DeliveryDoble(objetivo="sin_suscripcion")

    resultado = await send_pending(fabrica, HOY, delivery=doble)  # type: ignore[arg-type]

    assert (resultado.enviados, resultado.omitidos) == (0, 1)
    assert doble.enviados == []
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["skip_reason"], fila["attempts"]) == (
        "skipped",
        "sin_suscripcion",
        0,
    )


async def test_un_delivery_apagado_omite_como_canal_no_configurado_sin_preparar(
    fabrica: Fabrica,
) -> None:
    aviso = await _aviso(fabrica)
    doble = DeliveryDoble(habilitado=False)

    resultado = await send_pending(fabrica, HOY, delivery=doble)  # type: ignore[arg-type]

    assert resultado.omitidos == 1
    assert "prepare" not in doble.llamadas
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["skip_reason"]) == ("skipped", "canal_no_configurado")


async def test_un_delivery_sin_credenciales_deja_el_lote_esperando(fabrica: Fabrica) -> None:
    aviso = await _aviso(fabrica)
    doble = DeliveryDoble(configured=False)

    resultado = await send_pending(fabrica, HOY, delivery=doble)  # type: ignore[arg-type]

    assert resultado.sin_credenciales is True
    assert doble.llamadas == ["enabled"]
    assert (await estado_de(fabrica, aviso.id))["status"] == "pending"


async def test_un_fallo_cuenta_el_intento_y_el_tercero_emite_el_evento_con_su_canal(
    fabrica: Fabrica,
) -> None:
    aviso = await _aviso(fabrica, attempts=2)
    doble = DeliveryDoble(resultados=[fallo("refused")])
    caido = eventos_de(NotificationFailed)

    resultado = await send_pending(fabrica, HOY, delivery=doble)  # type: ignore[arg-type]

    assert (resultado.enviados, resultado.fallidos) == (0, 1)
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("failed", 3, "refused")
    assert [(e.notification_id, e.channel) for e in caido.vistos] == [(aviso.id, "email")]


async def test_un_delivery_que_lanza_al_enviar_cuenta_unknown(fabrica: Fabrica) -> None:
    aviso = await _aviso(fabrica)

    class Roto(DeliveryDoble):
        async def deliver(self, target: object) -> ChannelResult:
            raise RuntimeError("bug del canal")

    resultado = await send_pending(fabrica, HOY, delivery=Roto())  # type: ignore[arg-type]

    assert resultado.fallidos == 1
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("failed", 1, "unknown")
