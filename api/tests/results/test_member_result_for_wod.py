"""`results.service.member_result_for_wod` (S10-B1, US-187; S10-D29). Rojo B1.

La marca VIGENTE de un socio en un WOD, como dato plano y en UNA sentencia: sin título del WOD,
sin nombres ni ids de quien la registró.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.results import service
from app.modules.results.schemas import MemberWodResult
from tests.conftest import ContadorDeConsultas
from tests.factories.members import make_members
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_movement, make_wod

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def _wod(session: AsyncSession, coach: UUID, fecha: str = "2026-10-21") -> UUID:
    mov = await make_movement(session, coach, name=f"Mov {uuid4().hex[:6]}", unit="kg")
    return (await make_wod(session, coach, [mov.id], date=fecha, title="Fran")).id


async def test_sin_resultado_devuelve_none(session: AsyncSession) -> None:
    coach = (await make_user(session, role="coach")).id
    (socio,) = await make_members(session, 1)
    wod = await _wod(session, coach)
    assert await service.member_result_for_wod(session, socio.id, wod) is None


async def test_devuelve_la_marca_vigente_con_su_estado(session: AsyncSession) -> None:
    coach = (await make_user(session, role="coach")).id
    (socio,) = await make_members(session, 1)
    wod = await _wod(session, coach)
    await make_result(session, coach, wod, socio.id, seconds=300)
    marca = await service.member_result_for_wod(session, socio.id, wod)
    assert marca is not None
    assert (marca.level, marca.seconds, marca.status, marca.capped) == (
        "rx",
        300,
        "validated",
        False,
    )
    assert (marca.rounds, marca.reps, marca.load_g) == (None, None, None)


async def test_una_correccion_reemplaza_a_la_anterior(session: AsyncSession) -> None:
    coach = (await make_user(session, role="coach")).id
    (socio,) = await make_members(session, 1)
    wod = await _wod(session, coach)
    primero = await make_result(session, coach, wod, socio.id, seconds=300)
    await make_result(session, coach, wod, socio.id, seconds=250, supersedes_id=primero.id)
    marca = await service.member_result_for_wod(session, socio.id, wod)
    assert marca is not None and marca.seconds == 250


async def test_no_mezcla_socios_ni_wods(session: AsyncSession) -> None:
    coach = (await make_user(session, role="coach")).id
    uno, otro = await make_members(session, 2)
    wod, otro_wod = await _wod(session, coach), await _wod(session, coach, "2026-10-20")
    await make_result(session, coach, wod, otro.id, seconds=111)
    await make_result(session, coach, otro_wod, uno.id, seconds=222)
    assert await service.member_result_for_wod(session, uno.id, wod) is None


async def test_el_contrato_no_lleva_ids_ni_quien_registro() -> None:
    campos = set(MemberWodResult.__dataclass_fields__)
    assert campos == {"level", "seconds", "rounds", "reps", "load_g", "capped", "status"}


async def test_es_una_sola_sentencia(
    session: AsyncSession, contador_de_consultas: ContadorDeConsultas
) -> None:
    coach = (await make_user(session, role="coach")).id
    (socio,) = await make_members(session, 1)
    wod = await _wod(session, coach)
    await make_result(session, coach, wod, socio.id, seconds=300)
    with contador_de_consultas.midiendo() as contador:
        await service.member_result_for_wod(session, socio.id, wod)
    assert len(contador.sentencias) == 1, contador.sentencias
