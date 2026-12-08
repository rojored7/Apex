"""Validar y descartar un envío del socio (S10-C2, US-190; S10-D32, S10-D34; M-5, L-7). Privado.

Orden de candados (el del registro y la anulación, S8-D36): el socio (`lock_member`) y luego el
resultado `FOR UPDATE` con datos frescos; una corrección, validación o descarte concurrente que ya
confirmó da 409 y nunca se aplica dos veces.
- `validate`: un `pending` vigente pasa a `validated` con `validated_by = by`; emite
  `WodResultValidated` UNA vez (el handler de `athletes` deriva el RM con el validador como actor;
  si deriva mal es un fallo blando de `athletes`, no revierte). Quien valida con un `member_id`
  igual al del resultado (coach o admin, SEC-L4) recibe 403 `forbidden` (L-7; `by_member_id` lo
  pasa el router).
- `reject`: un `pending` vigente del portal se apaga SIN sucesor, con el motivo de la lista
  cerrada. No emite eventos y el motivo no va al log (M-5); queda en la auditoría.
"""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.core.clock import current_clock
from app.core.errors import ForbiddenError
from app.core.locks import lock_member
from app.modules.results.events import WodResultValidated
from app.modules.results.exceptions import ResultNotFound, ResultNotPending, ResultNotRejectable
from app.modules.results.models import WodResult
from app.modules.results.rules import can_reject, can_validate
from app.modules.results.schemas import RejectIn, ResultOut
from app.modules.results.void import _locked

logger = logging.getLogger("app.results")

SELF_VALIDATION_MESSAGE = "No puedes validar ni descartar tu propio resultado."


async def _member_of(session: AsyncSession, result_id: UUID) -> UUID:
    miembro = await session.scalar(select(WodResult.member_id).where(WodResult.id == result_id))
    if miembro is None:
        raise ResultNotFound()
    return miembro


async def validate(
    session: AsyncSession, result_id: UUID, *, by: UUID, by_member_id: UUID | None = None
) -> ResultOut:
    miembro = await _member_of(session, result_id)
    if by_member_id is not None and by_member_id == miembro:
        raise ForbiddenError("forbidden", SELF_VALIDATION_MESSAGE)  # L-7
    await lock_member(session, miembro)
    fila = await _locked(session, result_id)
    if not can_validate(status=fila.status, is_current=fila.is_current):
        raise ResultNotPending()
    fila.status = "validated"
    fila.validated_by = by
    fila.validated_at = current_clock().now_utc()
    await session.flush()
    await events.emit(
        WodResultValidated(result_id=fila.id, member_id=fila.member_id, wod_id=fila.wod_id),
        session,
    )
    logger.info("results: resultado validado", extra={"result_id": str(fila.id)})
    return ResultOut.model_validate(fila)


async def reject(
    session: AsyncSession,
    result_id: UUID,
    data: RejectIn,
    *,
    by: UUID,
    by_member_id: UUID | None = None,
) -> ResultOut:
    miembro = await _member_of(session, result_id)
    if by_member_id is not None and by_member_id == miembro:
        raise ForbiddenError("forbidden", SELF_VALIDATION_MESSAGE)  # L-7 también al descartar
    await lock_member(session, miembro)
    fila = await _locked(session, result_id)
    if not can_reject(status=fila.status, is_current=fila.is_current, source=fila.source):
        raise ResultNotRejectable()
    fila.is_current = False
    fila.rejected_by = by
    fila.rejected_at = current_clock().now_utc()
    fila.reject_reason = data.reason
    await session.flush()
    logger.info("results: envío descartado", extra={"result_id": str(fila.id)})  # sin el motivo
    return ResultOut.model_validate(fila)
