"""De punta a punta: el socio envía, el coach valida y sale un push de récord (US-195, US-194;
S10-D8). # Rojo D8

Commit real (fábrica propia): el socio envía su marca (`pending`), el coach la valida, `athletes`
deriva el RM y `notifications` deja el aviso `push` `pending` con `record_id`; después el tic del
worker (`PushTick` con la puerta real de `settings`) corre `send_pending_push` con el emisor
SUSTITUIDO (nada sale a internet) y el aviso queda `sent` con el título, el texto y la dirección
fija `/mi/progreso`. Una segunda pasada no reenvía.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import actor_scope
from app.modules.notifications import service as notifications_service
from app.modules.notifications.schemas import SendResult
from app.modules.results import service as results_service
from app.modules.settings.service import push_send_gate
from app.worker.push import PushTick
from tests.athletes._apoyo_derivar import escena_carga, records_de
from tests.factories.members import make_push_subscription
from tests.factories.notifications import make_rule, make_template
from tests.notifications._apoyo_avisos import ANTES, canales
from tests.notifications._apoyo_envio import estado_de
from tests.notifications._apoyo_push import CanalPushFalso, habilitar_push
from tests.notifications.conftest import bus_confirmado, fabrica  # noqa: F401
from tests.results._apoyo_validar import enviar_pendiente

Fabrica = async_sessionmaker[AsyncSession]

pytestmark = pytest.mark.usefixtures("bus_confirmado", "reloj")


class _Reloj:
    def __call__(self) -> float:
        return 1_000.0


async def test_el_socio_envia_el_coach_valida_y_el_tic_envia_el_push(fabrica: Fabrica) -> None:  # noqa: F811
    await habilitar_push(fabrica)
    async with fabrica() as sesion:
        plantilla = await make_template(
            sesion,
            name="Récord nuevo",
            subject="¡Récord nuevo!",
            body="{nombre}, nuevo récord en {movimiento}: {marca}.",
        )
        await make_rule(
            sesion,
            plantilla,
            name="Récord",
            trigger="personal_record_set",
            offset_days=0,
            channel="push",
        )
        e = await escena_carga(sesion)
        await sesion.execute(
            text("UPDATE members.members SET data_consent_at = :t WHERE id = :i"),
            {"t": ANTES, "i": e.socio_id},
        )
        await make_push_subscription(sesion, member_id=e.socio_id)
        await canales(sesion, e.socio, push=True)
        pendiente = await enviar_pendiente(sesion, e, seconds=None, load_g=100_000)
        await sesion.commit()
    async with fabrica() as sesion:
        with actor_scope(e.coach):
            await results_service.validate_result(
                sesion, pendiente.id, by=e.coach, by_member_id=None
            )
            await sesion.commit()
    async with fabrica() as sesion:
        (record,) = await records_de(sesion, e.socio_id)
        avisos = (
            await sesion.execute(
                text(
                    "SELECT id, status, record_id FROM notifications.notifications "
                    "WHERE record_id IS NOT NULL"
                )
            )
        ).all()
    assert [(a.status, a.record_id) for a in avisos] == [("pending", record["id"])]

    canal = CanalPushFalso()

    async def envio(sf: Fabrica, today: date, *, settings: Any = None) -> SendResult:
        return await notifications_service.send_pending_push(sf, today, channel=canal)

    tic = PushTick(fabrica, push_send_gate(fabrica), send=envio, monotonic=_Reloj())
    assert await tic() == "sent"

    (enviado,) = canal.enviados
    assert enviado.subject == "¡Récord nuevo!"
    assert "100 kg" in enviado.body and enviado.url == "/mi/progreso"
    assert (await estado_de(fabrica, avisos[0].id))["status"] == "sent"

    assert await tic() == "waiting"  # el intervalo (300 s) aún no pasó: no reenvía
    assert len(canal.enviados) == 1
