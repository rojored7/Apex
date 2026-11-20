"""`GET /wods/{id}/results?status=pending` (S10-C2, US-190 CA5): la bandeja «Por validar».

Lista los pendientes vigentes del WOD, paginada; un validado, un apagado o un descartado no
entran. El descartado se ve con su motivo en el historial (`include_superseded`).
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.pagination import PageParams
from app.modules.results import service
from app.modules.results.schemas import RejectIn
from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.members import make_members
from tests.results._apoyo import Escena, escena, registrar
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def _con_dos_socios(session: AsyncSession) -> tuple[Escena, Escena]:
    uno = await escena(session, con_clase=False)
    otro = Escena(**{**uno.__dict__, "socio": (await make_members(session, 1))[0]})
    otro.socio_id = otro.socio.id
    return uno, otro


async def test_la_bandeja_solo_trae_pendientes_vigentes(session: AsyncSession) -> None:
    uno, otro = await _con_dos_socios(session)
    primero = await enviar_pendiente(session, uno)
    segundo = await enviar_pendiente(session, otro)
    otro_wod = await escena(session, con_clase=False, fecha="2026-10-20")
    await registrar(session, otro_wod)  # validado de otro WOD: no cuenta

    salida = await service.list_wod_results(session, uno.wod_id, PageParams(), status="pending")

    assert salida.total == 2
    assert {f.id for f in salida.items} == {primero.id, segundo.id}
    assert all(f.status == "pending" and f.is_current for f in salida.items)


async def test_un_validado_y_un_descartado_salen_de_la_bandeja(session: AsyncSession) -> None:
    uno, otro = await _con_dos_socios(session)
    validado = await enviar_pendiente(session, uno)
    descartado = await enviar_pendiente(session, otro)
    with actor_scope(uno.coach):
        await service.validate_result(session, validado.id, by=uno.coach)
        await service.reject_result(
            session, descartado.id, RejectIn.model_validate({"reason": "duplicado"}), by=uno.coach
        )

    bandeja = await service.list_wod_results(session, uno.wod_id, PageParams(), status="pending")
    historial = await service.list_wod_results(
        session, uno.wod_id, PageParams(), include_superseded=True
    )

    assert bandeja.total == 0
    por_id = {f.id: f for f in historial.items}
    assert por_id[descartado.id].reject_reason == "duplicado"
    assert por_id[descartado.id].is_current is False
    assert por_id[validado.id].reject_reason is None


async def test_la_ruta_pagina_y_filtra_por_status(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
) -> None:
    uno, otro = await _con_dos_socios(session)
    await enviar_pendiente(session, uno)
    await enviar_pendiente(session, otro)
    coach = await usuario_real("coach")
    h = cabeceras(coach)

    r = await app_http.get(f"/api/v1/wods/{uno.wod_id}/results?status=pending&limit=1", headers=h)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert (cuerpo["total"], len(cuerpo["items"]), cuerpo["limit"]) == (2, 1, 1)
    assert cuerpo["items"][0]["status"] == "pending"
    r = await app_http.get(f"/api/v1/wods/{uno.wod_id}/results?status=otro", headers=h)
    assert r.status_code == 422
