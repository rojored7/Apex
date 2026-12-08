"""Lo propio del web push en el envío de avisos (S10-D6; S10-D38, S10-D85; M-6, L-3). Privado:
solo `service.py` lo importa.

`PushDelivery(channel)` es el `Delivery` del canal `push`; el motor de `sending.py` lo recorre.

- `prepare`: primero la consulta que NO descifra (`channels_for`): sin autorización de datos
  `sin_consentimiento`; sin `push` entre los canales efectivos del socio (preferencia apagada o
  sin suscripción viva) `canal_desactivado_socio`; luego los destinos vivos
  (`members.push_targets_for`: a lo sumo 10, solo de socios vivos y con autorización): ninguno
  (la baja ocurrió entre las dos lecturas) `sin_suscripcion`. No descifra nada: funciona con el
  custodio sellado y el aviso no pide `crypto_classes`.
- `deliver`: un `channel.send` por suscripción, en paralelo. El aviso sale `sent` si al menos una
  lo aceptó. Si TODAS responden 404 o 410 el resultado es `failed`/`invalid_recipient` y `final`:
  el motor agota los intentos (reintentar no sirve). Los códigos 404 y 410 de cualquier
  suscripción quedan en `PushTargets.dead`.
- `after`: da de baja (`gone`) las que murieron, en la misma pasada y antes del cierre del aviso.

El título es el asunto del aviso y el cuerpo su texto ya renderizado; la `url` la arma el servidor
(`/mi/progreso` para un aviso de récord, `/mi` para lo demás), nunca la plantilla (L-3).
Ningún `endpoint`, llave ni cuerpo se registra.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.modules.members import service as members_service
from app.modules.members.schemas import PushTarget
from app.modules.notifications.channels.base import (
    ChannelPayload,
    ChannelResult,
    NotificationChannel,
    PushKeys,
)
from app.modules.notifications.events import ChannelName
from app.modules.notifications.models import Notification
from app.modules.notifications.sending_queries import SessionFactory
from app.modules.settings.schemas import ChannelsSettings

logger = logging.getLogger("app.notifications")

SKIP_NO_CONSENT: Final = "sin_consentimiento"
SKIP_MEMBER_CHANNEL_OFF: Final = "canal_desactivado_socio"
SKIP_NO_SUBSCRIPTION: Final = "sin_suscripcion"
GONE: Final = "gone"
MAX_CONCURRENT_SENDS: Final = 4
"""Envíos simultáneos por aviso (revisión de seguridad de D6, MEDIUM 1): cada uno ocupa un hilo."""
DEAD_CODE: Final = "invalid_recipient"
RECORD_URL: Final = "/mi/progreso"
HOME_URL: Final = "/mi"
_FAILURE_ORDER: Final = ("auth", "refused", "timeout", "unknown")
"""Cuál código resume un fallo mixto: el primero de esta lista que haya aparecido."""


@dataclass
class PushTargets:
    """Lo que `prepare` entrega a `deliver` y `after`. Mutable a propósito: `deliver` anota en
    `dead` las suscripciones que el servicio push dio por muertas. Sin `repr` de secretos."""

    notification_id: UUID
    title: str = field(repr=False)
    body: str = field(repr=False)
    url: str
    subscriptions: list[PushTarget] = field(repr=False)
    dead: list[UUID] = field(default_factory=list)


def _summary(results: list[ChannelResult]) -> ChannelResult:
    if any(r.ok for r in results):
        return ChannelResult(ok=True)
    codigos = [r.error_code for r in results]
    if codigos and all(c == DEAD_CODE for c in codigos):
        return ChannelResult(ok=False, error_code=DEAD_CODE, final=True)
    for codigo in _FAILURE_ORDER:
        if codigo in codigos:
            return ChannelResult(ok=False, error_code=codigo)
    return ChannelResult(ok=False, error_code="unknown")


class PushDelivery:
    """`Delivery` del web push: el motor de `sending.py` lo recorre aviso por aviso."""

    channel_name: ChannelName = "push"

    def __init__(self, channel: NotificationChannel) -> None:
        self._channel = channel

    def enabled(self, config: ChannelsSettings) -> bool:
        return config.push.enabled

    @property
    def configured(self) -> bool:
        return self._channel.configured

    async def prepare(
        self, session: AsyncSession, aviso: Notification, config: ChannelsSettings
    ) -> PushTargets | str:
        estado = (await members_service.channels_for(session, [aviso.member_id])).get(
            aviso.member_id
        )
        if estado is None or not estado.has_consent:
            return SKIP_NO_CONSENT
        if "push" not in estado.channels:
            return SKIP_MEMBER_CHANNEL_OFF
        destinos = await members_service.push_targets_for(session, aviso.member_id)
        if not destinos:
            return SKIP_NO_SUBSCRIPTION
        return PushTargets(
            notification_id=aviso.id,
            title=aviso.rendered_subject,
            body=aviso.rendered_body,
            url=RECORD_URL if aviso.record_id is not None else HOME_URL,
            subscriptions=destinos,
        )

    async def _send_one(self, target: PushTargets, destino: PushTarget) -> ChannelResult:
        try:
            return await self._channel.send(
                ChannelPayload(
                    to=destino.endpoint,
                    subject=target.title,
                    body=target.body,
                    keys=PushKeys(p256dh=destino.p256dh, auth=destino.auth),
                    url=target.url,
                )
            )
        except Exception as error:  # un canal con un bug cuenta como `unknown`, no tumba el lote
            logger.warning(
                "notifications: el canal push lanzó al enviar",
                extra={
                    "notification_id": str(target.notification_id),
                    "error_type": type(error).__name__,
                },
            )
            return ChannelResult(ok=False, error_code="unknown")

    async def deliver(self, target: object) -> ChannelResult:
        if not isinstance(target, PushTargets):
            raise TypeError("push")
        limite = asyncio.Semaphore(MAX_CONCURRENT_SENDS)  # `to_thread` no mata hilos: acotar

        async def uno(destino: PushTarget) -> ChannelResult:
            async with limite:
                return await self._send_one(target, destino)

        resultados = await asyncio.gather(*(uno(destino) for destino in target.subscriptions))
        target.dead = [
            destino.id
            for destino, resultado in zip(target.subscriptions, resultados, strict=True)
            if resultado.error_code == DEAD_CODE
        ]
        return _summary(list(resultados))

    async def after(self, sf: SessionFactory, target: object, result: ChannelResult) -> None:
        """Da de baja (`gone`) las suscripciones muertas: filas `update` auditadas sin secretos."""
        if not isinstance(target, PushTargets) or not target.dead:
            return
        with actor_scope(SYSTEM_USER_ID):
            async with sf() as session, session.begin():
                await members_service.disable_push_subscriptions(session, target.dead, GONE)
