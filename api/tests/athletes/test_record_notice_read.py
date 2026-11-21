"""`athletes.service.record_notice` (S10-D8, S10-D42): lo que `notifications` lee de un récord para
armar el texto del push, sin que el evento lleve el valor. # Rojo D8

Un récord vivo da su tipo, el nombre del movimiento o benchmark, el valor y el tipo de marca; uno
invalidado o inexistente da `None`. Dos consultas a lo sumo (el récord y el nombre del catálogo).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.athletes import service
from app.modules.athletes.schemas import RecordNotice
from tests.athletes._apoyo import alta_record, cuerpo_benchmark, cuerpo_rm
from tests.athletes._apoyo_invalidar import escena_serie
from tests.factories.wods import make_benchmark

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def test_un_rm_vivo_da_movimiento_y_valor(session: AsyncSession) -> None:
    e = await escena_serie(session, "2026-10-12")
    rm = await alta_record(
        session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0], value_g=87_500)
    )

    aviso = await service.record_notice(session, rm.id)

    assert isinstance(aviso, RecordNotice)
    assert (aviso.member_id, aviso.kind, aviso.value_g) == (e.socio_id, "rm", 87_500)
    assert aviso.name == rm.movement_name and aviso.score_type is None


async def test_un_benchmark_vivo_da_nombre_tipo_de_marca_y_nivel(session: AsyncSession) -> None:
    e = await escena_serie(session, "2026-10-12")
    fran = await make_benchmark(session, e.coach, name="Fran", score_type="time")
    bm = await alta_record(
        session, e.coach, e.socio_id, cuerpo_benchmark(fran.id, seconds=702, level="rx_plus")
    )

    aviso = await service.record_notice(session, bm.id)

    assert aviso is not None
    assert (aviso.kind, aviso.name, aviso.score_type) == ("benchmark", "Fran", "time")
    assert (aviso.level, aviso.seconds, aviso.value_g) == ("rx_plus", 702, None)


async def test_un_record_invalidado_o_inexistente_da_none(session: AsyncSession) -> None:
    e = await escena_serie(session, "2026-10-12")
    rm = await alta_record(session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0]))
    with actor_scope(e.coach):
        await service.invalidate_manual_record(session, e.socio_id, rm.id, by=e.coach, role="admin")

    assert await service.record_notice(session, rm.id) is None
    assert await service.record_notice(session, uuid4()) is None


async def test_la_lectura_hace_dos_consultas_a_lo_sumo(
    session: AsyncSession, contador_de_consultas: object
) -> None:
    from tests.conftest import ContadorDeConsultas

    assert isinstance(contador_de_consultas, ContadorDeConsultas)
    e = await escena_serie(session, "2026-10-12")
    rm = await alta_record(session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0]))
    session.expunge_all()

    with contador_de_consultas.midiendo():
        await service.record_notice(session, rm.id)

    assert len(contador_de_consultas.sentencias) <= 2
