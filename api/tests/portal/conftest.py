"""Fixtures de `tests/portal` (S10-B1; US-187, S10-D29).

- `dos_socios`: dos socios A («Ana») y B («Beto») con cuenta de portal, plan, membresía vigente,
  un pago y, para B, una marca en el WOD de hoy. Todo lo de B lleva marcas reconocibles
  (nombre, plan, importes) para que la prueba anti IDOR las busque en las respuestas de A.
  El WOD de hoy («Fran», tiempo) lo crea un coach.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.members.models import Member
from tests.conftest import CrearUsuario, UsuarioPrueba
from tests.factories.members import make_member, unique_document
from tests.factories.memberships import make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_movement, make_wod

HOY = date(2026, 10, 21)


@dataclass(frozen=True)
class Socio:
    member: Member
    member_id: UUID
    usuario: UsuarioPrueba
    nombre: str
    plan: str
    importe: int
    pago_id: UUID


@dataclass(frozen=True)
class DosSocios:
    a: Socio
    b: Socio
    wod_id: UUID


async def _socio(
    session: AsyncSession, crear: CrearUsuario, nombre: str, plan: str, importe: int
) -> Socio:
    miembro = await make_member(
        session,
        first_name=nombre,
        last_name="Portal",
        document=unique_document(),
        phone=None,
        email=None,
    )
    usuario = await crear("member", member_id=miembro.id)
    catalogo = await make_plan(session, name=plan, price_cop=importe)
    membresia = await make_membership(
        session,
        miembro,
        catalogo,
        status="active",
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        price=importe,
    )
    pago = await make_payment(session, membresia, amount=importe, method="cash")
    return Socio(miembro, miembro.id, usuario, nombre, plan, importe, pago.id)


@pytest.fixture
async def dos_socios(session: AsyncSession, usuario_real: CrearUsuario) -> DosSocios:
    coach = (await make_user(session, role="coach")).id
    movimiento = await make_movement(session, coach, name=f"Mov {uuid4().hex[:6]}", unit="kg")
    wod = await make_wod(
        session, coach, [movimiento.id], date=HOY.isoformat(), title="Fran", score_type="time"
    )
    a = await _socio(session, usuario_real, "Ana", "Plan Ana", 111_000)
    b = await _socio(session, usuario_real, "Beto", "Plan Beto", 222_000)
    await make_result(session, coach, wod.id, b.member_id, seconds=555)
    return DosSocios(a, b, wod.id)
