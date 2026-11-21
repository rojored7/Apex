"""Lo propio del correo en el envío de avisos (S10-D4; S10-D38; sale de `sending.py`). Privado: solo
`sending.py` y `service.py` lo importan.

`EmailDelivery(load_contact, channel)` es el `Delivery` del canal `email`: decide si el correo está
activo (`channels.email.enabled`), prepara el `ChannelPayload` y entrega por `channel`.

`prepare` conserva el orden de siempre: (1) un asunto con salto de línea no se enviará nunca
(`core.mail` lo rechaza siempre): `Rejected`, sin gastar reintentos (LOW 6 de B8); (2) primero la
consulta que NO descifra (`channels_for`) y solo si el correo sigue activo se descifra (S9-D46: un
socio apagado no deja filas `decrypt`); (3) sin autorización o con `MemberNotContactable`:
`sin_consentimiento`; correo apagado por el socio: `canal_desactivado_socio` (S5-D31); sin correo
guardado: `sin_correo`. Un `str` es el motivo de omisión; el motor cierra el aviso.

`load_contact` se inyecta desde `service.py`, único llamador de `contact_for_notification`
(S5-D32).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.members import service as members_service
from app.modules.members.exceptions import MemberNotContactable
from app.modules.members.service import Contact
from app.modules.notifications.channels.base import (
    ChannelPayload,
    ChannelResult,
    NotificationChannel,
    Rejected,
)
from app.modules.notifications.events import ChannelName
from app.modules.notifications.models import Notification
from app.modules.settings.schemas import ChannelsSettings

logger = logging.getLogger("app.notifications")

LoadContact = Callable[[AsyncSession, UUID], Awaitable[Contact]]

SKIP_NO_CONSENT: Final = "sin_consentimiento"
SKIP_NO_EMAIL: Final = "sin_correo"
SKIP_MEMBER_CHANNEL_OFF: Final = "canal_desactivado_socio"
_LINE_BREAKS: Final = ("\r", "\n", chr(0x2028), chr(0x2029), chr(0x85))


def _has_line_break(texto: str) -> bool:
    return any(salto in texto for salto in _LINE_BREAKS)


async def _deliverable_contact(
    session: AsyncSession, aviso: Notification, load_contact: LoadContact
) -> tuple[str | None, str | None]:
    """`(correo, None)` si el aviso aún se puede enviar; si no, `(None, motivo de omisión)`."""
    estado = (await members_service.channels_for(session, [aviso.member_id])).get(aviso.member_id)
    if estado is None or not estado.has_consent:
        return None, SKIP_NO_CONSENT
    if "email" not in estado.channels:
        return None, SKIP_MEMBER_CHANNEL_OFF
    try:
        contacto = await load_contact(session, aviso.member_id)
    except MemberNotContactable:
        return None, SKIP_NO_CONSENT
    if not contacto.email:
        return None, SKIP_NO_EMAIL
    return contacto.email, None


class EmailDelivery:
    """`Delivery` del correo: el motor de `sending.py` lo recorre aviso por aviso."""

    channel_name: ChannelName = "email"

    def __init__(self, load_contact: LoadContact, channel: NotificationChannel) -> None:
        self._load_contact = load_contact
        self._channel = channel

    def enabled(self, config: ChannelsSettings) -> bool:
        return config.email.enabled

    @property
    def configured(self) -> bool:
        return self._channel.configured

    async def prepare(
        self, session: AsyncSession, aviso: Notification, config: ChannelsSettings
    ) -> ChannelPayload | str | Rejected:
        if _has_line_break(aviso.rendered_subject):
            # `core.mail` rechaza siempre este asunto: no se gastan reintentos (LOW 6 de B8).
            logger.warning(
                "notifications: asunto con salto de línea, no se envía",
                extra={"notification_id": str(aviso.id)},
            )
            return Rejected()
        correo, motivo = await _deliverable_contact(session, aviso, self._load_contact)
        if correo is None:
            return motivo or SKIP_NO_EMAIL
        return ChannelPayload(
            to=correo,
            subject=aviso.rendered_subject,
            body=aviso.rendered_body,
            reply_to=config.email.reply_to,
            from_name=config.email.sender_name,
        )

    async def deliver(self, target: object) -> ChannelResult:
        if not isinstance(target, ChannelPayload):
            raise TypeError("email")
        return await self._channel.send(target)

    async def after(self, sf: Any, target: object, result: ChannelResult) -> None:
        """El correo no tiene nada que hacer tras enviar."""
        return None
