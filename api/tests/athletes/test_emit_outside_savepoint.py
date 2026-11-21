"""`PersonalRecordSet` y `PersonalRecordInvalidated` se emiten FUERA del savepoint del récord
(S10-D8, S10-D42, US-195; hallazgo 3 de la exploración del portal). # Rojo D8

- Un suscriptor que lanza ya no borra el récord en silencio: el récord y el resultado quedan y
  el fallo es blando (alerta `athletes_event_skipped` con solo el tipo del error, sin ids).
- `restored=True` solo en la reposición (tras anular o corregir un resultado, o invalidar un
  manual); la derivación y el alta manual emiten `restored=False`.
- `PersonalRecordInvalidated(record_id, member_id)` sale al corregir, al anular y al invalidar un
  manual; si la invalidación no tocó ningún récord no sale nada. Sin valores ni nombres.
"""

from __future__ import annotations

import dataclasses

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.core.context import actor_scope
from app.modules.athletes import service
from app.modules.athletes.events import PersonalRecordInvalidated, PersonalRecordSet
from tests.athletes._apoyo import alta_record, cuerpo_rm
from tests.athletes._apoyo_derivar import AlertasCapturadas, records_de
from tests.athletes._apoyo_invalidar import (
    anular_resultado,
    cargar,
    escena_serie,
    por_resultado,
)
from tests.conftest import CapturarEventos
from tests.results._apoyo import Escena

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


@pytest.fixture
async def e(session: AsyncSession) -> Escena:
    return await escena_serie(session, "2026-10-12")


async def test_un_suscriptor_que_lanza_no_borra_el_record_y_alerta_sin_ids(
    session: AsyncSession, e: Escena, alertas: AlertasCapturadas
) -> None:
    async def _roto(evento: PersonalRecordSet, sesion: AsyncSession) -> None:
        raise RuntimeError("fallo forzado fuera del savepoint")

    events.subscribe(PersonalRecordSet, _roto)

    resultado = await cargar(session, e, e.wod_id, 100_000)

    filas = await records_de(session, e.socio_id)
    assert [f["result_id"] for f in filas] == [resultado.id], "el récord sobrevive al suscriptor"
    assert alertas.de("athletes_event_skipped") == [{"error_type": "RuntimeError"}]
    assert alertas.de("athletes_derive_skipped") == [], "no es una derivación omitida"


async def test_restored_es_true_solo_en_la_reposicion(
    session: AsyncSession, e: Escena, capturar_eventos: CapturarEventos
) -> None:
    """Un manual de 100 kg tapa un resultado de 60 kg (sin récord); invalidarlo repone el 60."""
    recibidos = capturar_eventos(PersonalRecordSet)
    manual = await alta_record(
        session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0], value_g=100_000)
    )
    await cargar(session, e, e.wod_id, 60_000)
    assert [(x.source, x.restored) for x in recibidos] == [("manual", False)]

    with actor_scope(e.coach):
        await service.invalidate_manual_record(
            session, e.socio_id, manual.id, by=e.coach, role="admin"
        )

    assert [(x.source, x.restored) for x in recibidos] == [("manual", False), ("derived", True)]


async def test_derivar_emite_restored_false(
    session: AsyncSession, e: Escena, capturar_eventos: CapturarEventos
) -> None:
    recibidos = capturar_eventos(PersonalRecordSet)
    await cargar(session, e, e.wod_id, 100_000)
    assert [(x.source, x.restored) for x in recibidos] == [("derived", False)]
    assert dataclasses.fields(PersonalRecordSet)[-1].name == "restored"


async def test_corregir_emite_invalidated_con_el_record_del_resultado_anterior(
    session: AsyncSession, e: Escena, capturar_eventos: CapturarEventos
) -> None:
    malo = await cargar(session, e, e.wod_id, 1_000_000)
    viejo = por_resultado(await records_de(session, e.socio_id), malo.id)
    cerrados = capturar_eventos(PersonalRecordInvalidated)

    await cargar(session, e, e.wod_id, 100_000, anterior_id=malo.id)

    assert [(x.record_id, x.member_id) for x in cerrados] == [(viejo["id"], e.socio_id)]


async def test_anular_emite_invalidated_y_sin_record_no_emite(
    session: AsyncSession, e: Escena, capturar_eventos: CapturarEventos
) -> None:
    con_record = await cargar(session, e, e.wod_id, 100_000)
    viejo = por_resultado(await records_de(session, e.socio_id), con_record.id)
    cerrados = capturar_eventos(PersonalRecordInvalidated)

    await anular_resultado(session, e.coach, con_record.id)
    assert [(x.record_id, x.member_id) for x in cerrados] == [(viejo["id"], e.socio_id)]

    cerrados.clear()
    sin_record = await cargar(session, e, e.wod_id, 100_000, level="scaled")
    await anular_resultado(session, e.coach, sin_record.id)
    assert cerrados == []


async def test_invalidar_un_manual_emite_invalidated(
    session: AsyncSession, e: Escena, capturar_eventos: CapturarEventos
) -> None:
    manual = await alta_record(
        session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0], value_g=100_000)
    )
    cerrados = capturar_eventos(PersonalRecordInvalidated)

    with actor_scope(e.coach):
        await service.invalidate_manual_record(
            session, e.socio_id, manual.id, by=e.coach, role="admin"
        )

    assert [(x.record_id, x.member_id) for x in cerrados] == [(manual.id, e.socio_id)]


async def test_un_suscriptor_roto_de_invalidated_no_tumba_la_anulacion(
    session: AsyncSession, e: Escena, alertas: AlertasCapturadas
) -> None:
    async def _roto(evento: PersonalRecordInvalidated, sesion: AsyncSession) -> None:
        raise RuntimeError("fallo forzado")

    events.subscribe(PersonalRecordInvalidated, _roto)
    r = await cargar(session, e, e.wod_id, 100_000)

    await anular_resultado(session, e.coach, r.id)

    fila = por_resultado(await records_de(session, e.socio_id), r.id)
    assert fila["invalidated_reason"] == "voided", "la invalidación (falla cerrado) sí quedó"
    assert alertas.de("athletes_event_skipped") == [{"error_type": "RuntimeError"}]
