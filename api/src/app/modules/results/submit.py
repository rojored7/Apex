"""Envío de un resultado por el socio (S10-C1, US-189; S10-D32, S10-P12). Privado.

`submit(session, member_id, data, *, by)` reutiliza los pasos de `record.py` (mismo orden de
candados, S8-D36): el socio `FOR UPDATE`-lock (`lock_member`), el WOD `FOR SHARE`, `validate_score`
y el `INSERT` en savepoint. Diferencias con `record_result`:
- el socio sale de la sesión (`member_id`), nunca del cuerpo; sin clase ni corrección;
- ventana de 0 a 7 días (`can_submit`); fuera de ella, 422 `field = "wod_id"`;
- un vigente previo, del portal o de la tablet, da 409 `result_exists` SIN revelar su id;
- nace `pending`, sin `validated_*`, con `source = "portal"` y `recorded_by = by`;
- emite SOLO `WodResultRecorded`: ni `Validated` (no deriva récords) ni `Superseded`. Un `pending`
  no entra al leaderboard, la TV ni `member_marks` (todos filtran `validated`).
"""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.core.clock import current_clock
from app.modules.results.events import WodResultRecorded
from app.modules.results.exceptions import ResultExists, ResultValidationError
from app.modules.results.models import WodResult
from app.modules.results.record import _checked_targets, _current, _insert
from app.modules.results.rules import ScoreValues, can_submit, validate_score
from app.modules.results.schemas import ResultIn, ResultOut, SubmitIn
from app.modules.wods import service as wods_service

logger = logging.getLogger("app.results")

OUT_OF_WINDOW: str = "Solo puedes enviar el resultado del WOD de hoy o de los últimos 7 días."


def _pending_row(
    member_id: UUID, data: SubmitIn, wod: wods_service.WodScoring, score: ScoreValues, by: UUID
) -> WodResult:
    return WodResult(
        wod_id=data.wod_id,
        member_id=member_id,
        session_id=None,
        wod_date=wod.date,
        benchmark_id=wod.benchmark_id,
        level=data.level,
        seconds=score.seconds,
        rounds=score.rounds,
        reps=score.reps,
        load_g=score.load_g,
        capped=score.capped,
        scaled_movement_ids=list(score.scaled_movement_ids),
        status="pending",
        recorded_by=by,
        validated_by=None,
        validated_at=None,
        supersedes_id=None,
        is_current=True,
        source="portal",
        created_by=by,
    )


async def submit(session: AsyncSession, member_id: UUID, data: SubmitIn, *, by: UUID) -> ResultOut:
    objetivo = ResultIn(wod_id=data.wod_id, member_id=member_id, level=data.level)
    _clase, wod = await _checked_targets(session, objetivo, "desk")
    if not can_submit(wod.date, current_clock().today_bogota()):
        raise ResultValidationError(message=OUT_OF_WINDOW, field="wod_id")
    score = validate_score(
        score_type=wod.score_type,
        time_cap_s=wod.time_cap_s,
        level=data.level,
        seconds=data.seconds,
        rounds=data.rounds,
        reps=data.reps,
        load_g=data.load_g,
        capped=data.capped,
        scaled_movement_ids=data.scaled_movement_ids,
        wod_movement_ids=wod.movement_ids,
    )
    if await _current(session, data.wod_id, member_id) is not None:
        raise ResultExists(None)
    fila = _pending_row(member_id, data, wod, score, by)
    try:
        await _insert(session, fila)
    except ResultExists:  # carrera: el único parcial saltó; tampoco aquí se revela el id
        raise ResultExists(None) from None
    recorded = WodResultRecorded(
        result_id=fila.id,
        member_id=member_id,
        wod_id=fila.wod_id,
        level=fila.level,
        load_g=fila.load_g,
        primary_movement_id=wod.primary_movement_id,
    )
    await events.emit(recorded, session)
    logger.info("results: resultado enviado por el socio", extra={"result_id": str(fila.id)})
    return ResultOut.model_validate(fila)
