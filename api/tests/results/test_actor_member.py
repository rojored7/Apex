"""Un actor `member` en los resultados del WOD (S10-A2, S10-D64). Rojo A2.

`recorded_by_name` de un resultado registrado por una cuenta `member` es el nombre del socio
(por `MemberPort.names`), nunca un error por correo nulo.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.members.service as _members  # noqa: F401  (registra el puerto)
from app.core.pagination import PageParams
from app.modules.results import service
from tests.factories.members import make_member
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_movement, make_wod

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def test_recorded_by_name_de_una_cuenta_member_es_el_nombre_del_socio(
    session: AsyncSession,
) -> None:
    coach = await make_user(session, role="coach")
    mov = await make_movement(session, coach.id, name=f"Mov {uuid4().hex[:6]}", unit="kg")
    wod = await make_wod(
        session, coach.id, [mov.id], date="2026-10-21", score_type="time", time_cap_s=600
    )
    socio = await make_member(session, first_name="Ana", last_name="Ríos", document="9300000001")
    cuenta = await make_user(session, role="member", member_id=socio.id)
    await make_result(session, cuenta.id, wod.id, socio.id, seconds=240)
    pagina = await service.list_wod_results(session, wod.id, PageParams())
    assert [f.recorded_by_name for f in pagina.items] == ["Ana Ríos"]
