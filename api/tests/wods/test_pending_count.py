"""`pending_count` de los WODs (S10-C2, US-190): «Por validar (n)». Base real.

El puerto `ResultsProbe` cuenta los resultados `pending` vigentes por WOD; el detalle, la lista y
la tarjeta de hoy lo llevan. Un validado, un apagado o un descartado no cuentan.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.pagination import PageParams
from app.modules.results import service as results_service
from app.modules.results.schemas import RejectIn
from app.modules.wods import service as wods_service
from app.modules.wods.schemas import WodListQuery
from tests.factories.members import make_members
from tests.results._apoyo import escena
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def test_el_conteo_distingue_pendientes_de_resultados(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    otro = (await make_members(session, 1))[0]
    uno = await enviar_pendiente(session, e)
    e2 = type(e)(**{**e.__dict__, "socio": otro, "socio_id": otro.id})
    await enviar_pendiente(session, e2)

    detalle = await wods_service.get_wod(session, e.wod_id)
    assert (detalle.result_count, detalle.pending_count) == (2, 2)

    with actor_scope(e.coach):
        await results_service.validate_result(session, uno.id, by=e.coach)
    detalle = await wods_service.get_wod(session, e.wod_id)
    assert (detalle.result_count, detalle.pending_count) == (2, 1)


async def test_un_descartado_no_cuenta(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    with actor_scope(e.coach):
        await results_service.reject_result(
            session, pendiente.id, RejectIn.model_validate({"reason": "otro"}), by=e.coach
        )
    detalle = await wods_service.get_wod(session, e.wod_id)
    assert (detalle.result_count, detalle.pending_count) == (0, 0)


async def test_la_lista_y_la_tarjeta_de_hoy_llevan_el_conteo(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    await enviar_pendiente(session, e)

    pagina = await wods_service.list_wods(session, WodListQuery(), PageParams(), q=None)
    fila = next(f for f in pagina.items if f.id == e.wod_id)
    assert fila.pending_count == 1

    hoy = await wods_service.today_card(session, fila.date)
    assert hoy is not None and hoy.pending_count == 1


async def test_sin_pendientes_el_conteo_es_cero(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    detalle = await wods_service.get_wod(session, e.wod_id)
    assert detalle.pending_count == 0
