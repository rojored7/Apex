"""Aviso de récord nuevo (US-195; S10-D8, S10-D42, S10-P18). Privado: solo `service.py` lo
importa (y suscribe sus dos handlers al importarse la fachada).

- `on_personal_record_set(event, session)`: si hay una regla ACTIVA de `personal_record_set`
  (canal `push`, desfase 0), crea UN aviso por regla con `record_id` y `membership_id` nulo en la
  MISMA transacción del récord (N-37): el worker lo envía después. La reposición
  (`event.restored`) no avisa. El aviso nace `skipped` con su motivo (`canal_no_configurado`,
  `sin_consentimiento`, `sin_suscripcion`, `canal_desactivado_socio`, `plantilla_invalida`) cuando
  toca. `target_date` es el día del aviso (hoy en Bogotá), no `achieved_on`. El texto lo arma una
  lectura (`athletes.service.record_notice`) y la pura `record_mark_text`: ni el evento ni el
  worker ven el valor ni el nombre (el worker no lee `athletes`).
- `on_personal_record_invalidated(event, session)`: cierra como `skipped` (`record_invalidado`)
  los avisos `pending` o `failed` de ese récord; uno `sent` no se toca.
- Fallo BLANDO propio (corrige N-37 para este efecto secundario): cada handler corre en SU
  `begin_nested()`; se re-lanzan `DatabaseBusy`, `EventDepthExceeded`, un `DBAPIError` «ocupado»
  y un fallo de conexión (503); un 23505 de `uq_notifications_rule_record` es un no-op (el evento
  llegó dos veces); cualquier otra excepción deja el récord, registra los ids en el log y alerta
  `notifications_record_skipped` (solo el tipo del error).
- Sin candados propios: el emisor ya tiene `lock_member`; cerrar un aviso es un UPDATE por ORM.
- La consulta de avisos existentes es la suya (`existing_for_record`, por `(rule_id, record_id)`
  y el índice parcial `uq_notifications_rule_record` de `0052`): la clave por membresía no sirve.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.core.alerts import alert
from app.core.clock import current_clock
from app.core.db import DatabaseBusy, is_connection_error, translate_busy, violated_constraint
from app.core.events import EventDepthExceeded
from app.modules.athletes import service as athletes_service
from app.modules.athletes.schemas import RecordNotice
from app.modules.members import service as members_service
from app.modules.notifications import rules
from app.modules.notifications.events import NotificationQueued, NotificationSkipped
from app.modules.notifications.exceptions import TemplateError
from app.modules.notifications.generate import INVALID_SUBJECT, INVALID_TEMPLATE
from app.modules.notifications.models import (
    RECORD_KEY,
    RECORD_TRIGGER,
    Notification,
    NotificationRule,
    NotificationTemplate,
)
from app.modules.settings import service as settings_service

logger = logging.getLogger("app.notifications")

ALERT_CODE: Final = "notifications_record_skipped"
CLOSE_ALERT_CODE: Final = "notifications_record_close_failed"
SKIP_CHANNEL_NOT_CONFIGURED: Final = "canal_no_configurado"
SKIP_NO_CONSENT: Final = "sin_consentimiento"
SKIP_NO_SUBSCRIPTION: Final = "sin_suscripcion"
SKIP_MEMBER_CHANNEL_OFF: Final = "canal_desactivado_socio"
SKIP_RECORD_INVALIDATED: Final = "record_invalidado"
CLOSABLE_STATUSES: Final = ("pending", "failed")
_LEVELS: Final = {"rx": "RX", "rx_plus": "RX+", "scaled": "Scaled"}
_NO_MARK: Final = "El récord no trae una marca que se pueda decir."


def _kilos(grams: int) -> str:
    """`85000 -> "85"`, `87500 -> "87,5"`, `500 -> "0,5"` (coma decimal)."""
    kilos, resto = divmod(grams, 1000)
    if resto == 0:
        return str(kilos)
    return f"{kilos},{resto:03d}".rstrip("0")


def _clock(seconds: int) -> str:
    """`702 -> "11:42"`, `59 -> "0:59"`, `3725 -> "1:02:05"`."""
    horas, resto = divmod(seconds, 3600)
    minutos, segundos = divmod(resto, 60)
    if horas:
        return f"{horas}:{minutos:02d}:{segundos:02d}"
    return f"{minutos}:{segundos:02d}"


def _benchmark_mark(aviso: RecordNotice) -> str | None:
    if aviso.capped and aviso.reps is not None:
        return f"{aviso.reps} reps (time cap)"
    if aviso.score_type == "time" and aviso.seconds is not None:
        return _clock(aviso.seconds)
    if aviso.score_type == "rounds_reps" and aviso.rounds is not None and aviso.reps is not None:
        return f"{aviso.rounds}+{aviso.reps}"
    if aviso.score_type == "reps" and aviso.reps is not None:
        return f"{aviso.reps} reps"
    if aviso.score_type == "load" and aviso.load_g is not None:
        return f"{_kilos(aviso.load_g)} kg"
    return None


def record_mark_text(aviso: RecordNotice) -> str:
    """`{marca}` del aviso (S10-D8): «85 kg» para un RM, «11:42 RX» para un tiempo. Pura: solo
    cifras y palabras fijas, sin el nombre del socio ni ids. `ValueError` si el récord no trae
    marca (un error de programación o de datos, nunca un caso normal)."""
    if aviso.kind == "rm":
        if aviso.value_g is None:
            raise ValueError(_NO_MARK)
        return f"{_kilos(aviso.value_g)} kg"
    marca = _benchmark_mark(aviso)
    if marca is None:
        raise ValueError(_NO_MARK)
    nivel = _LEVELS.get(aviso.level or "")
    return f"{marca} {nivel}" if nivel else marca


async def existing_for_record(
    session: AsyncSession, rule_ids: list[UUID], record_id: UUID
) -> set[UUID]:
    """Las reglas que YA tienen aviso de ese récord (índice parcial `uq_notifications_rule_record`):
    la clave `(rule_id, membership_id, target_date)` de la generación diaria no aplica aquí."""
    if not rule_ids:
        return set()
    consulta = select(Notification.rule_id).where(
        Notification.record_id.is_not(None),
        Notification.record_id == record_id,
        Notification.rule_id.in_(rule_ids),
    )
    return set(await session.scalars(consulta))


def _skip(member_id: UUID, record_id: UUID, error: Exception, code: str = ALERT_CODE) -> None:
    """Fallo blando: ids solo en el log; la alerta, sin ids y en su propio `try`."""
    logger.warning(
        "notifications: aviso de récord omitido",
        extra={
            "member_id": str(member_id),
            "record_id": str(record_id),
            "error_type": type(error).__name__,
        },
    )
    try:
        alert(code, error_type=type(error).__name__)
    except Exception as fallo:
        logger.warning("notifications: alerta omitida", extra={"error_type": type(fallo).__name__})


async def _soft(
    session: AsyncSession,
    member_id: UUID,
    record_id: UUID,
    work: Callable[[], Awaitable[None]],
    code: str = ALERT_CODE,
) -> None:
    """`work` en SU savepoint con la clasificación del módulo `athletes` (S9-D57)."""
    try:
        async with session.begin_nested():
            await work()
    except (DatabaseBusy, EventDepthExceeded):
        raise
    except DBAPIError as error:
        if translate_busy(error) is not None or is_connection_error(error):
            raise
        if isinstance(error, IntegrityError) and violated_constraint(error) == RECORD_KEY:
            return  # el evento llegó dos veces: no-op, sin alerta
        _skip(member_id, record_id, error, code)
    except Exception as error:
        if is_connection_error(error):
            raise
        _skip(member_id, record_id, error, code)


async def _skip_reason(session: AsyncSession, member_id: UUID, push_enabled: bool) -> str | None:
    """Por qué el aviso nace `skipped`; `None` si puede enviarse. Sin descifrar nada."""
    if not push_enabled:
        return SKIP_CHANNEL_NOT_CONFIGURED
    estado = (await members_service.channels_for(session, [member_id])).get(member_id)
    if estado is None or not estado.has_consent:
        return SKIP_NO_CONSENT
    if "push" in estado.channels:
        return None
    if not await members_service.push_targets_for(session, member_id):
        return SKIP_NO_SUBSCRIPTION
    return SKIP_MEMBER_CHANNEL_OFF


def _render(
    plantilla: NotificationTemplate, nombre: str, aviso: RecordNotice
) -> tuple[str, str] | None:
    contexto: dict[str, str | int] = {
        "nombre": nombre,
        "movimiento": aviso.name,
        "marca": record_mark_text(aviso),
    }
    try:
        return rules.render_subject(plantilla.subject, contexto), rules.render(
            plantilla.body, contexto
        )
    except TemplateError:
        return None


async def _create(event: athletes_service.PersonalRecordSet, session: AsyncSession) -> None:
    activas = list(
        await session.scalars(
            select(NotificationRule)
            .where(NotificationRule.trigger == RECORD_TRIGGER, NotificationRule.is_active.is_(True))
            .order_by(NotificationRule.id)
        )
    )
    if not activas:
        return
    ya = await existing_for_record(session, [r.id for r in activas], event.record_id)
    nuevas = [r for r in activas if r.id not in ya]
    if not nuevas:
        return
    aviso = await athletes_service.record_notice(session, event.record_id)
    if aviso is None:  # el récord ya no está vivo: nadie avisa de él
        return
    plantillas = {
        p.id: p
        for p in await session.scalars(
            select(NotificationTemplate).where(
                NotificationTemplate.id.in_([r.template_id for r in nuevas])
            )
        )
    }
    socio = (await members_service.names_for(session, [event.member_id])).get(event.member_id)
    config = await settings_service.channels(session)
    motivo = await _skip_reason(session, event.member_id, config.push.enabled)
    await _insert(
        session, event, nuevas, plantillas, socio.first_name if socio else "", aviso, motivo
    )


async def _insert(
    session: AsyncSession,
    event: athletes_service.PersonalRecordSet,
    nuevas: list[NotificationRule],
    plantillas: dict[UUID, NotificationTemplate],
    nombre: str,
    aviso: RecordNotice,
    motivo: str | None,
) -> None:
    """Una fila por regla nueva; `NotificationQueued` solo para las `pending`."""
    hoy = current_clock().today_bogota()
    for regla in nuevas:
        textos = _render(plantillas[regla.template_id], nombre, aviso)
        pendiente = textos is not None and motivo is None
        fila = Notification(
            rule_id=regla.id,
            member_id=event.member_id,
            membership_id=None,
            record_id=event.record_id,
            target_date=hoy,
            channel=regla.channel,
            status="pending" if pendiente else "skipped",
            rendered_subject=textos[0] if textos else INVALID_SUBJECT,
            rendered_body=textos[1] if textos else "",
            attempts=0,
            skip_reason=None if pendiente else (motivo or INVALID_TEMPLATE),
        )
        session.add(fila)
        await session.flush()
        if pendiente:
            await events.emit(
                NotificationQueued(
                    notification_id=fila.id,
                    member_id=fila.member_id,
                    rule_id=regla.id,
                    channel="push",
                    target_date=hoy,
                ),
                session,
            )


async def on_personal_record_set(
    event: athletes_service.PersonalRecordSet, session: AsyncSession
) -> None:
    """Crea el aviso `push` del récord nuevo (US-195). La reposición no avisa."""
    if event.restored:
        return
    await _soft(session, event.member_id, event.record_id, lambda: _create(event, session))


async def _close(event: athletes_service.PersonalRecordInvalidated, session: AsyncSession) -> None:
    abiertos = await session.scalars(
        select(Notification)
        .where(
            Notification.rule_id.in_(
                select(NotificationRule.id).where(NotificationRule.trigger == RECORD_TRIGGER)
            ),
            Notification.record_id == event.record_id,
            Notification.status.in_(CLOSABLE_STATUSES),
        )
        .with_for_update(skip_locked=True)  # el aviso que el worker envía ahora no se pisa
        .execution_options(populate_existing=True)
    )
    for fila in abiertos.all():
        fila.status = "skipped"
        fila.skip_reason = SKIP_RECORD_INVALIDATED
        await session.flush()
        await events.emit(
            NotificationSkipped(
                notification_id=fila.id,
                member_id=fila.member_id,
                channel="push",
            ),
            session,
        )


async def on_personal_record_invalidated(
    event: athletes_service.PersonalRecordInvalidated, session: AsyncSession
) -> None:
    """Cierra el aviso pendiente de un récord que dejó de valer (el worker no lee `athletes`)."""
    await _soft(
        session, event.member_id, event.record_id, lambda: _close(event, session), CLOSE_ALERT_CODE
    )


def subscribe_handlers() -> None:
    """`notifications/service.py` lo llama al importarse (S10-D8)."""
    events.subscribe(athletes_service.PersonalRecordSet, on_personal_record_set)
    events.subscribe(athletes_service.PersonalRecordInvalidated, on_personal_record_invalidated)
