"""Reemplazar un `pending` del portal desde el escritorio y el quiosco (S10-C3; S10-D33; S10-P7).

Un `pending` vigente de origen `portal` no tiene clase: quien lo reemplaza (admin, coach o la
tablet) toma la suya y en quiosco no da 403 `kiosk_mode`. Los eventos salen `Superseded`,
`Recorded`, `Validated`. Un `pending` que no es del portal conserva las reglas de hoy. Base real.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.context import actor_scope
from app.core.errors import DomainError
from app.modules.results import service
from app.modules.results.events import (
    WodResultRecorded,
    WodResultSuperseded,
    WodResultValidated,
)
from app.modules.results.models import WodResult
from app.modules.results.schemas import ResultIn
from tests.conftest import CapturarEventos
from tests.factories.classes import make_attendance, make_session
from tests.results._apoyo import CLASE_HOY, Escena, escena, registrar
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

TRES = (WodResultSuperseded, WodResultRecorded, WodResultValidated)


async def _falla(coro: Any) -> DomainError:
    with pytest.raises(DomainError) as info:
        await coro
    return info.value


async def _fila(session: AsyncSession, result_id: UUID) -> dict[str, Any]:
    consulta = text("SELECT * FROM results.wod_results WHERE id = :i")
    return dict((await session.execute(consulta, {"i": result_id})).mappings().one())


async def _pendiente_ajeno(
    session: AsyncSession, e: Escena, *, source: str, validado: bool = False
) -> UUID:
    """Un `pending` vigente que NO es del portal (no lo crea ninguna ruta: se siembra directo)."""
    fila = WodResult(
        wod_id=e.wod_id,
        member_id=e.socio_id,
        session_id=e.clase_id,
        wod_date=current_clock().today_bogota(),
        level="rx",
        seconds=300,
        capped=False,
        scaled_movement_ids=[],
        status="validated" if validado else "pending",
        validated_by=e.coach if validado else None,
        validated_at=current_clock().now_utc() if validado else None,
        recorded_by=e.coach,
        is_current=True,
        source=source,
        created_by=e.coach,
    )
    with actor_scope(e.coach):
        session.add(fila)
        await session.flush()
    return fila.id


async def _reemplazar(
    session: AsyncSession, e: Escena, previo: UUID, *, source: str, **cambios: Any
) -> Any:
    return await registrar(session, e, source=source, supersedes_id=previo, seconds=280, **cambios)


async def test_el_escritorio_reemplaza_con_la_clase_de_la_tablet(session: AsyncSession) -> None:
    e = await escena(session)
    pendiente = await enviar_pendiente(session, e)
    assert pendiente.status == "pending"

    nuevo = await _reemplazar(session, e, pendiente.id, source="desk")

    assert nuevo.status == "validated" and nuevo.source == "desk"
    assert nuevo.session_id == e.clase_id and nuevo.supersedes_id == pendiente.id
    viejo = await _fila(session, pendiente.id)
    assert viejo["is_current"] is False and viejo["status"] == "pending"
    assert viejo["validated_by"] is None and viejo["session_id"] is None


async def test_el_quiosco_reemplaza_un_pending_del_portal(session: AsyncSession) -> None:
    e = await escena(session)
    pendiente = await enviar_pendiente(session, e)

    nuevo = await _reemplazar(session, e, pendiente.id, source="kiosk")

    assert nuevo.source == "kiosk" and nuevo.status == "validated"
    assert nuevo.session_id == e.clase_id
    assert (await _fila(session, pendiente.id))["is_current"] is False


async def test_el_orden_de_los_eventos_es_superseded_recorded_validated(
    session: AsyncSession, capturar_eventos: CapturarEventos
) -> None:
    e = await escena(session)
    pendiente = await enviar_pendiente(session, e)
    recibidos = capturar_eventos(*TRES)

    nuevo = await _reemplazar(session, e, pendiente.id, source="kiosk")

    assert [type(ev) for ev in recibidos] == list(TRES)
    assert recibidos[0].old_result_id == pendiente.id
    assert recibidos[0].new_result_id == nuevo.id
    assert recibidos[1].result_id == nuevo.id == recibidos[2].result_id


async def test_sin_clase_el_escritorio_sigue_reemplazando(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    nuevo = await _reemplazar(session, e, pendiente.id, source="desk")
    assert nuevo.session_id is None and nuevo.status == "validated"


async def test_el_quiosco_no_gana_permiso_sobre_un_resultado_vigente_de_escritorio(
    session: AsyncSession,
) -> None:
    e = await escena(session)
    de_escritorio = await registrar(session, e, source="desk")
    error = await _falla(_reemplazar(session, e, de_escritorio.id, source="kiosk"))
    assert error.code == "kiosk_mode"


async def test_un_pending_del_portal_se_reemplaza_una_sola_vez(session: AsyncSession) -> None:
    e = await escena(session)
    pendiente = await enviar_pendiente(session, e)
    await _reemplazar(session, e, pendiente.id, source="kiosk")
    error = await _falla(_reemplazar(session, e, pendiente.id, source="kiosk"))
    assert error.code == "invalid_supersedes"


async def test_la_excepcion_no_alcanza_a_un_pending_que_no_es_del_portal(
    session: AsyncSession,
) -> None:
    """Un `pending` de quiosco de OTRA clase sigue dando 403."""
    e = await escena(session)
    previo = await _pendiente_ajeno(session, e, source="kiosk")
    otra = await make_session(session, starts_at=CLASE_HOY.replace(hour=22))
    await make_attendance(session, otra, e.socio_id)
    with actor_scope(e.coach):
        quiosco = await _falla(
            service.record_result(
                session,
                ResultIn.model_validate(
                    {
                        "wod_id": e.wod_id,
                        "member_id": e.socio_id,
                        "session_id": otra.id,
                        "level": "rx",
                        "seconds": 280,
                        "supersedes_id": previo,
                    }
                ),
                by=e.coach,
                source="kiosk",
            )
        )
    assert quiosco.code == "kiosk_mode"


async def test_un_pending_de_escritorio_exige_la_misma_clase(session: AsyncSession) -> None:
    e = await escena(session)
    previo = await _pendiente_ajeno(session, e, source="desk")
    with actor_scope(e.coach):
        error = await _falla(
            service.record_result(
                session,
                ResultIn.model_validate(
                    {
                        "wod_id": e.wod_id,
                        "member_id": e.socio_id,
                        "level": "rx",
                        "seconds": 280,
                        "supersedes_id": previo,
                    }
                ),
                by=e.coach,
                source="desk",
            )
        )
    assert error.code == "validation_error" and error.field == "session_id"


async def test_un_validated_de_origen_portal_no_gana_la_excepcion(session: AsyncSession) -> None:
    """La excepción es solo del `pending`: un `validated` del portal sigue dando 403 en quiosco."""
    e = await escena(session)
    previo = await _pendiente_ajeno(session, e, source="portal", validado=True)
    error = await _falla(_reemplazar(session, e, previo, source="kiosk"))
    assert error.code == "kiosk_mode"
