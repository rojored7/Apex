"""Fachada de `notifications` (S5-B6, US-120 y US-121; S5-D23): lo único que importan otros
módulos, el worker y el CLI.

- Plantillas: `list_templates`, `get_template`, `create_template` (409 `template_name_taken`),
  `update_template`, `preview`.
- Reglas: `list_rules`, `get_rule`, `create_rule` y `update_rule` (409 `duplicate_active_rule`).
- `seed_defaults(session) -> SeedResult`: tres plantillas y seis reglas por defecto (S5-D25; la de
  récord por push, S10-D8), idempotente y auditada. Las plantillas se igualan por nombre y las
  reglas por
  `(trigger, offset_days, channel)` sin mirar nombre ni estado (S5-D214): lo que ya existe no se
  toca, no se reactiva y no se duplica. Solo inserta; la auditoría la escribe el listener.
- S5-B7 (US-124, US-127 a US-130): `generate_today` (avisos del día, idempotente), `today_list`,
  `today_count`, `list`, `get`, `list_for_member`, `wa_link` (descifra el teléfono con
  `members.service.contact_for_notification`, el ÚNICO llamador, S5-D32; marca `sent` una sola
  vez) y `skip` (motivo de 3 a 500). Los cuatro eventos se definen en `events.py` y salen de aquí.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Final
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import events
from app.core.clock import current_clock
from app.core.config import Settings, get_settings
from app.core.context import get_actor
from app.core.pagination import Page, PageParams
from app.modules.members import service as members_service
from app.modules.members.service import Contact
from app.modules.notifications import queries, records, sending
from app.modules.notifications.channels.base import NotificationChannel
from app.modules.notifications.channels.email import EmailChannel
from app.modules.notifications.channels.webpush import WebPushChannel
from app.modules.notifications.events import (
    NotificationFailed,
    NotificationQueued,
    NotificationSent,
    NotificationSkipped,
)
from app.modules.notifications.exceptions import (
    ChannelDisabled,
    InvalidPhone,
    MemberWithoutPhone,
    NotificationClosed,
    NotificationInFlight,
    NotificationNotFound,
    PushUnavailable,
    SeedInProgress,
    WrongChannel,
)
from app.modules.notifications.generate import generate_today
from app.modules.notifications.models import (
    Notification,
    NotificationRule,
    NotificationTemplate,
)
from app.modules.notifications.queries import today_count
from app.modules.notifications.rules import (
    DEFAULT_RULES,
    DEFAULT_TEMPLATES,
    can_skip,
)
from app.modules.notifications.rules_crud import (
    create_rule,
    get_rule,
    list_rules,
    update_rule,
)
from app.modules.notifications.schemas import (
    NotificationFilters,
    NotificationOut,
    SeedResult,
    SendResult,
    WaLinkOut,
)
from app.modules.notifications.sending import NOTIFY_MAX_ATTEMPTS
from app.modules.notifications.sending_email import EmailDelivery
from app.modules.notifications.sending_push import PushDelivery
from app.modules.notifications.templates import (
    create_template,
    get_template,
    list_templates,
    preview,
    update_template,
)
from app.modules.notifications.whatsapp import build_link
from app.modules.settings import service as settings_service
from app.modules.settings.schemas import WhatsappChannel

logger = logging.getLogger("app.notifications")

# S10-D8: el aviso de récord se suscribe a los eventos de `athletes` al importarse la fachada.
records.subscribe_handlers()

SEED_LOCK_SQL: Final = "SELECT pg_advisory_xact_lock(hashtext(:k))"
SEED_LOCK_KEY: Final = "apex:seed:notifications"

__all__ = [
    "NotificationFailed",
    "NotificationQueued",
    "NotificationSent",
    "NotificationSkipped",
    "SeedResult",
    "create_rule",
    "create_template",
    "generate_today",
    "get",
    "get_rule",
    "get_template",
    "list_",
    "list_for_member",
    "list_rules",
    "list_sent_for_member",
    "list_templates",
    "preview",
    "seed_defaults",
    "send_pending",
    "send_pending_push",
    "skip",
    "today_count",
    "today_list",
    "update_rule",
    "update_template",
    "vapid_public_key",
    "wa_link",
]


async def seed_defaults(session: AsyncSession) -> SeedResult:
    """Crea lo que falte de las plantillas y reglas por defecto; la segunda corrida da `(0, 0)`.
    El actor lo pone quien llama (`unit_of_work` del CLI); `created_by` es `get_actor()`.

    Toma `pg_advisory_xact_lock(hashtext('apex:seed:notifications'))` al inicio (S5-D215): dos
    siembras a la vez se serializan y la segunda ve lo que creó la primera. Un `IntegrityError`
    residual es `SeedInProgress` (409, texto fijo, reintentable)."""
    await session.execute(text(SEED_LOCK_SQL), {"k": SEED_LOCK_KEY})
    try:
        return await _seed(session, get_actor())
    except IntegrityError:
        logger.warning("notifications: la siembra chocó con otra concurrente")
        raise SeedInProgress from None


async def _seed(session: AsyncSession, actor: UUID) -> SeedResult:
    consulta = select(NotificationTemplate.name, NotificationTemplate.id)
    ids = {nombre: plantilla_id for nombre, plantilla_id in (await session.execute(consulta)).all()}
    plantillas_creadas = 0
    for nombre, (asunto, cuerpo) in DEFAULT_TEMPLATES.items():
        if nombre in ids:
            continue
        plantilla = NotificationTemplate(name=nombre, subject=asunto, body=cuerpo, created_by=actor)
        session.add(plantilla)
        await session.flush()
        ids[nombre] = plantilla.id
        plantillas_creadas += 1
    claves_q = select(
        NotificationRule.trigger, NotificationRule.offset_days, NotificationRule.channel
    )
    claves = {tuple(f) for f in (await session.execute(claves_q)).all()}
    reglas_creadas = 0
    for definida in DEFAULT_RULES:
        if (definida.trigger, definida.offset_days, definida.channel) in claves:
            continue
        session.add(
            NotificationRule(
                name=definida.name,
                trigger=definida.trigger,
                offset_days=definida.offset_days,
                channel=definida.channel,
                template_id=ids[definida.template],
                is_active=True,
                created_by=actor,
            )
        )
        reglas_creadas += 1
    await session.flush()
    logger.info(
        "notifications: siembra",
        extra={"templates_created": plantillas_creadas, "rules_created": reglas_creadas},
    )
    return SeedResult(templates_created=plantillas_creadas, rules_created=reglas_creadas)


async def wa_link(session: AsyncSession, notification_id: UUID, by: UUID) -> WaLinkOut:
    """El enlace de WhatsApp del aviso y su marca de `sent` (S5-D27, S5-D59, M-9).

    409 `notification_closed` si está `skipped`; 409 `wrong_channel` si el canal no es
    `whatsapp_link`; 409 `channel_disabled` si `channels.whatsapp.enabled` es falso (S5-D265b,
    antes de descifrar: sin `reveal`); 422 `member_without_phone` si el socio no tiene teléfono;
    422 `invalid_phone` si el número no vale para `channels.whatsapp.country_code` (S5-D265c;
    confirma el rastro antes de rechazar). Llama
    `members.service.contact_for_notification(session, member_id, "notify", fields={"phone"})` en
    CADA llamada (auditoría `reveal` y `crypto_ops`), marca `sent`, `sent_at` y `sent_by` solo la
    primera vez y confirma antes de responder."""
    aviso = await _locked(session, notification_id)
    if aviso.status == "skipped":
        raise NotificationClosed()
    if aviso.channel != "whatsapp_link":
        raise WrongChannel()
    whatsapp = await _whatsapp_config(session)
    if not whatsapp.enabled:
        raise ChannelDisabled()  # S5-D265b: antes de descifrar, sin `reveal`
    contacto = await members_service.contact_for_notification(
        session, aviso.member_id, "notify", fields={"phone"}
    )
    if not contacto.phone:
        raise MemberWithoutPhone()
    try:
        url = build_link(contacto.phone, aviso.rendered_body, country_code=whatsapp.country_code)
    except ValueError:
        # Ya se descifró: se confirma el rastro (`reveal` y `decrypt`) antes de rechazar.
        await session.commit()
        raise InvalidPhone() from None
    if aviso.status != "sent":
        aviso.status = "sent"
        aviso.sent_at = current_clock().now_utc()
        aviso.sent_by = by
        await session.flush()
        await events.emit(
            NotificationSent(
                notification_id=aviso.id, member_id=aviso.member_id, channel="whatsapp_link"
            ),
            session,
        )
    await session.commit()
    return WaLinkOut(url=url)


async def _whatsapp_enabled(session: AsyncSession) -> bool:
    """`channels.whatsapp.enabled`, leído UNA vez por página con la lectura de `wa_link`.

    Para las LISTAS falla cerrado (S9-X1, revisión M1): una sección guardada que ya no valida da
    `False` y un aviso sin datos, nunca un 500 (en `skip` deshacería la omisión). `wa_link` sigue
    estricta."""
    try:
        return (await _whatsapp_config(session)).enabled
    except (ValidationError, TypeError):
        logger.warning("notifications: la sección channels guardada no valida")
        return False


async def get(session: AsyncSession, notification_id: UUID) -> NotificationOut:
    """Un aviso con `can_whatsapp` (S9-X1)."""
    return await queries.get(
        session, notification_id, whatsapp_enabled=await _whatsapp_enabled(session)
    )


async def list_(
    session: AsyncSession, filters: NotificationFilters, page: PageParams
) -> Page[NotificationOut]:
    """El historial con `can_whatsapp` (S9-X1)."""
    return await queries.list_(
        session, filters, page, whatsapp_enabled=await _whatsapp_enabled(session)
    )


async def today_list(
    session: AsyncSession, today: date, page: PageParams, q: str | None = None
) -> Page[NotificationOut]:
    """«Por avisar hoy» con `can_whatsapp` (S9-X1)."""
    return await queries.today_list(
        session, today, page, q, whatsapp_enabled=await _whatsapp_enabled(session)
    )


async def list_for_member(
    session: AsyncSession, member_id: UUID, page: PageParams
) -> Page[NotificationOut]:
    """La pestaña de avisos del socio con `can_whatsapp` (S9-X1)."""
    return await queries.list_for_member(
        session, member_id, page, whatsapp_enabled=await _whatsapp_enabled(session)
    )


async def list_sent_for_member(
    session: AsyncSession, member_id: UUID, page: PageParams
) -> Page[NotificationOut]:
    """Los avisos `sent` del socio para el portal (S10-D3, US-193): solo ese estado y sin evaluar
    `can_whatsapp` (el portal no lo muestra); el portal proyecta sin `skip_reason` ni
    `last_error`."""
    return await queries.list_for_member(session, member_id, page, statuses=("sent",))


async def _whatsapp_config(session: AsyncSession) -> WhatsappChannel:
    return (await settings_service.channels(session)).whatsapp


async def _locked(session: AsyncSession, notification_id: UUID) -> Notification:
    aviso = await session.scalar(
        select(Notification)
        .where(Notification.id == notification_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if aviso is None:
        raise NotificationNotFound()
    return aviso


async def skip(
    session: AsyncSession, notification_id: UUID, reason: str, by: UUID
) -> NotificationOut:
    """Omite un aviso `pending` o `failed` con motivo (US-129). 409 `notification_closed` si ya
    está `sent` o `skipped`; 409 `notification_in_flight` si una pasada del job lo está enviando
    (S9-D45: se prueba el candado de aviso, que esta transacción conserva hasta confirmar, así
    ningún envío empieza mientras se omite); emite `NotificationSkipped` sin el motivo."""
    if not await sending.try_in_flight_lock(session, notification_id):
        raise NotificationInFlight()
    aviso = await _locked(session, notification_id)
    if not can_skip(aviso.status):
        raise NotificationClosed()
    aviso.status = "skipped"
    aviso.skip_reason = reason.strip()
    await session.flush()
    await events.emit(
        NotificationSkipped(
            notification_id=aviso.id,
            member_id=aviso.member_id,
            channel=aviso.channel,  # type: ignore[arg-type]
        ),
        session,
    )
    logger.info("notifications: aviso omitido", extra={"notification_id": str(aviso.id)})
    return await get(session, aviso.id)


async def send_pending(
    session_factory: async_sessionmaker[AsyncSession],
    today: date,
    *,
    settings: Settings | None = None,
    channel: NotificationChannel | None = None,
    max_attempts: int = NOTIFY_MAX_ATTEMPTS,
) -> SendResult:
    """Envía los avisos `email` pendientes (S5-B8, S5-D35).

    Arma el `EmailDelivery` (S10-D4) con el cargador de contacto
    (`contact_for_notification(session, member_id, "notify", fields={"email"})`) y el canal:
    `channel` si se pasa (pruebas), si no `EmailChannel(settings or get_settings())`; el motor
    `sending.send_pending` lo recorre. Lee la
    sección `channels` de `settings.service` (arista `notifications -> settings`, S5-D212)."""
    canal = channel if channel is not None else EmailChannel(settings or get_settings())
    return await sending.send_pending(
        session_factory,
        today,
        delivery=EmailDelivery(_load_email, canal),
        max_attempts=max_attempts,
    )


async def send_pending_push(
    session_factory: async_sessionmaker[AsyncSession],
    today: date,
    *,
    settings: Settings | None = None,
    channel: NotificationChannel | None = None,
    max_attempts: int = NOTIFY_MAX_ATTEMPTS,
) -> SendResult:
    """Envía los avisos `push` pendientes por web push (US-194; S10-D6, S10-D38).

    Arma el `PushDelivery` con `channel` (pruebas) o `WebPushChannel(settings or get_settings())`.
    No descifra nada (a diferencia del correo): funciona con el custodio sellado. El motor es el
    mismo `sending.send_pending`; los avisos `push` se cierran `sent` si al menos una suscripción
    aceptó el envío y las que respondieron 404 o 410 se dan de baja (`gone`)."""
    canal = channel if channel is not None else WebPushChannel(settings or get_settings())
    return await sending.send_pending(
        session_factory, today, delivery=PushDelivery(canal), max_attempts=max_attempts
    )


async def _load_email(session: AsyncSession, member_id: UUID) -> Contact:
    return await members_service.contact_for_notification(
        session, member_id, "notify", fields={"email"}
    )


def vapid_public_key(settings: Settings | None = None) -> str:
    """La llave pública VAPID (US-194, S10-D2); `PushUnavailable` (503) si no está configurada.

    Solo la pública (no es secreta, M-7): la privada la lee únicamente el worker. El api nunca
    la carga.
    """
    configuracion = settings if settings is not None else get_settings()
    publica = configuracion.VAPID_PUBLIC_KEY
    if not publica:
        raise PushUnavailable()
    return publica
