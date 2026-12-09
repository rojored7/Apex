"""Rendimiento de las lecturas del portal y de la bandeja del Sprint 10 (V6). Marcada `perf`.

No es gate. Corre aparte: `uv run pytest -m perf tests/results/test_portal_reads_perf.py -q -s`.
Sobre la siembra de `test_mixed_reads_perf` (30 WODs con unos 100 resultados de mostrador cada
uno), los socios sin marca en los 7 WODs de la ventana envían la suya por el portal (`pending`), y
uno de cada dos se descarta. Mide tras un calentamiento:

- (a) «mis resultados» con descartados (`member_results(include_rejected=True)`), la lectura del
  portal que sirve el índice parcial `ix_wod_results_member_rejected` de `0058` (DB-M1);
- (b) la bandeja del coach (`wod_results(status="pending")` de un WOD).

Imprime el `EXPLAIN (ANALYZE, BUFFERS)` de cada una. Ninguna hace `Seq Scan` sobre `wod_results`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.pagination import PageParams
from app.modules.results import service
from app.modules.results.reads import member_results, wod_results
from app.modules.results.schemas import RejectIn, SubmitIn
from tests.factories.users import make_user
from tests.results.test_mixed_reads_perf import (
    SEQ_SCAN_WOD_RESULTS,
    TOPE_MS,
    WODS,
    _medir,
    _sembrar,
)

pytestmark = [pytest.mark.perf, pytest.mark.usefixtures("reloj", "bus_listo")]

VENTANA = 7  # el socio envía el WOD de hoy y de hasta 7 días atrás (N-47)
INDICE_0058 = "ix_wod_results_member_rejected"
SIN_MARCA = text(
    "SELECT m.id FROM members.members m WHERE m.deleted_at IS NULL AND NOT EXISTS "
    "(SELECT 1 FROM results.wod_results r WHERE r.wod_id = :w AND r.member_id = m.id) "
    "ORDER BY m.id"
)
MAS_DESCARTES = text(
    "SELECT member_id FROM results.wod_results WHERE rejected_at IS NOT NULL "
    "GROUP BY member_id ORDER BY count(*) DESC, member_id LIMIT 1"
)
CUENTA = "SELECT count(*) FROM results.wod_results WHERE "


async def _envios_del_portal(session: AsyncSession, wods: list[UUID]) -> UUID:
    """Envía por el portal la marca de cada socio sin resultado en los 7 WODs de la ventana y
    descarta uno de cada dos. Devuelve el socio con más descartes."""
    coach = (await make_user(session, role="coach")).id
    for wod in wods[WODS - VENTANA :]:
        sin_marca = [f[0] for f in await session.execute(SIN_MARCA, {"w": wod})]
        for i, socio in enumerate(sin_marca):
            with actor_scope(coach):
                envio = await service.submit_result(
                    session, socio, SubmitIn(wod_id=wod, level="rx", seconds=200 + i), by=coach
                )
                if i % 2 == 0:
                    await service.reject_result(
                        session, envio.id, RejectIn(reason="duplicado"), by=coach
                    )
                await session.commit()
    await session.execute(text("ANALYZE results.wod_results"))
    socio = await session.scalar(MAS_DESCARTES)
    assert socio is not None
    return socio


async def test_lecturas_del_portal_y_de_la_bandeja(session: AsyncSession) -> None:
    _clave, wods, wod_hoy = await _sembrar(session)
    socio = await _envios_del_portal(session, wods)
    pendientes = await session.scalar(text(CUENTA + "status = 'pending' AND source = 'portal'"))
    descartados = await session.scalar(text(CUENTA + "rejected_at IS NOT NULL"))
    del_socio = await session.scalar(
        text(CUENTA + "member_id = :m AND rejected_at IS NOT NULL"), {"m": socio}
    )
    print(f"siembra: pending={pendientes} descartados={descartados} del socio={del_socio}")
    assert descartados and pendientes

    async def mis_resultados() -> Any:
        return await member_results(session, socio, PageParams(limit=25), include_rejected=True)

    async def bandeja() -> Any:
        return await wod_results(session, wod_hoy, PageParams(limit=50), status="pending")

    ms_a, planes_a = await _medir(session, "mis resultados con descartados", mis_resultados)
    ms_b, planes_b = await _medir(session, "bandeja pending de un WOD", bandeja)
    usa_0058 = any(INDICE_0058 in plan for plan in planes_a)
    print(f"RESUMEN ms: mis={ms_a:.1f} bandeja={ms_b:.1f}; {INDICE_0058}: {usa_0058}")

    assert ms_a < TOPE_MS and ms_b < TOPE_MS
    for plan in (*planes_a, *planes_b):
        assert not SEQ_SCAN_WOD_RESULTS.search(plan), f"Seq Scan sobre wod_results: {plan}"
