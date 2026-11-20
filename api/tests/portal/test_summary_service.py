"""`portal.service.summary` y `wod_today` con base real (S10-B1, US-187; S10-D29, S10-D30).

Hoy es 2026-10-21 (`reloj`), `expiring_days` 7. Cada estado compone los services dueños y cuesta, a
lo sumo, ocho sentencias (el peor caso: el socio con un WOD hoy, su marca y los medios de pago).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import MemberSession
from app.modules.portal import service
from tests.conftest import ContadorDeConsultas, CrearUsuario
from tests.factories.members import make_member, unique_document
from tests.factories.memberships import make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_movement, make_wod
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

TOPE_SENTENCIAS = 8


def _dueno(socio: object) -> MemberSession:
    return MemberSession(user_id=socio.usuario.id, member_id=socio.member_id)  # type: ignore[attr-defined]


async def test_socio_al_dia_con_pago_wod_y_sin_marca(
    session: AsyncSession, dos_socios: DosSocios, contador_de_consultas: ContadorDeConsultas
) -> None:
    with contador_de_consultas.midiendo() as contador:
        salida = await service.summary_for(session, _dueno(dos_socios.a))
    assert len(contador.sentencias) <= TOPE_SENTENCIAS, contador.sentencias
    assert (salida.first_name, salida.status) == ("Ana", "active")
    assert salida.membership is not None and salida.membership.plan_name == "Plan Ana"
    assert salida.membership.end_date == date(2026, 10, 31)
    assert salida.last_payment is not None and salida.last_payment.amount_cop == 111_000
    assert salida.balance_cop is None and salida.payment_methods == []
    assert salida.wod_today is not None and salida.wod_today.title == "Fran"
    assert salida.my_result is None


async def test_la_marca_propia_del_wod_de_hoy_sale_con_su_estado(
    session: AsyncSession, dos_socios: DosSocios, contador_de_consultas: ContadorDeConsultas
) -> None:
    with contador_de_consultas.midiendo() as contador:
        salida = await service.summary_for(session, _dueno(dos_socios.b))
    assert len(contador.sentencias) <= TOPE_SENTENCIAS, contador.sentencias
    assert salida.my_result is not None
    assert (salida.my_result.seconds, salida.my_result.status) == (555, "validated")


async def test_sin_membresia_ni_pagos_ni_wod(
    session: AsyncSession, usuario_real: CrearUsuario, contador_de_consultas: ContadorDeConsultas
) -> None:
    socio = await make_member(
        session, first_name="Juan", document=unique_document(), phone=None, email=None
    )
    usuario = await usuario_real("member", member_id=socio.id)
    with contador_de_consultas.midiendo() as contador:
        salida = await service.summary_for(session, MemberSession(usuario.id, socio.id))
    assert len(contador.sentencias) <= TOPE_SENTENCIAS, contador.sentencias
    assert (salida.status, salida.membership, salida.future_membership) == ("none", None, None)
    assert salida.last_payment is None and salida.wod_today is None and salida.my_result is None
    assert salida.payment_methods == [] and salida.balance_cop is None


async def test_vencida_trae_los_medios_de_pago_para_renovar(
    session: AsyncSession, usuario_real: CrearUsuario, contador_de_consultas: ContadorDeConsultas
) -> None:
    socio = await make_member(
        session, first_name="Vera", document=unique_document(), phone=None, email=None
    )
    usuario = await usuario_real("member", member_id=socio.id)
    plan = await make_plan(session)
    membresia = await make_membership(
        session, socio, plan, status="active", start=date(2026, 8, 1), end=date(2026, 8, 31)
    )
    await make_payment(session, membresia, amount=120_000, method="nequi")
    coach = (await make_user(session, role="coach")).id
    movimiento = await make_movement(session, coach, name=f"M {uuid4().hex[:6]}", unit="kg")
    wod = await make_wod(session, coach, [movimiento.id], date="2026-10-21", title="Cindy")
    await make_result(session, coach, wod.id, socio.id, seconds=500)
    with contador_de_consultas.midiendo() as contador:
        salida = await service.summary_for(session, MemberSession(usuario.id, socio.id))
    assert len(contador.sentencias) <= TOPE_SENTENCIAS, contador.sentencias
    assert salida.status == "expired"
    assert [m.code for m in salida.payment_methods] == ["cash", "nequi", "breb"]
    assert salida.last_payment is not None and salida.last_payment.method == "nequi"
    assert salida.my_result is not None


async def test_pendiente_de_pago_con_saldo_dentro_del_tope(
    session: AsyncSession, usuario_real: CrearUsuario, contador_de_consultas: ContadorDeConsultas
) -> None:
    socio = await make_member(
        session, first_name="Pedro", document=unique_document(), phone=None, email=None
    )
    usuario = await usuario_real("member", member_id=socio.id)
    plan = await make_plan(session)
    membresia = await make_membership(
        session, socio, plan, status="pending_payment", start=date(2026, 10, 21), price=120_000
    )
    await make_payment(session, membresia, amount=20_000)
    coach = (await make_user(session, role="coach")).id
    movimiento = await make_movement(session, coach, name=f"M {uuid4().hex[:6]}", unit="kg")
    wod = await make_wod(session, coach, [movimiento.id], date="2026-10-21", title="Helen")
    await make_result(session, coach, wod.id, socio.id, seconds=400)
    with contador_de_consultas.midiendo() as contador:
        salida = await service.summary_for(session, MemberSession(usuario.id, socio.id))
    assert len(contador.sentencias) <= TOPE_SENTENCIAS, contador.sentencias
    assert (salida.status, salida.balance_cop) == ("pending_payment", 100_000)


async def test_el_ultimo_pago_ignora_los_anulados_y_toma_el_mas_reciente(
    session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    socio = await make_member(
        session, first_name="Rita", document=unique_document(), phone=None, email=None
    )
    usuario = await usuario_real("member", member_id=socio.id)
    plan = await make_plan(session)
    membresia = await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    await make_payment(session, membresia, amount=1_000, paid_at=datetime(2026, 10, 2, tzinfo=UTC))
    await make_payment(session, membresia, amount=2_000, paid_at=datetime(2026, 10, 5, tzinfo=UTC))
    await make_payment(
        session, membresia, amount=9_999, paid_at=datetime(2026, 10, 9, tzinfo=UTC), voided=True
    )
    salida = await service.summary_for(session, MemberSession(usuario.id, socio.id))
    assert salida.last_payment is not None and salida.last_payment.amount_cop == 2_000


async def test_wod_de_hoy_completo_sin_conteos_ni_ids_de_movimiento(
    session: AsyncSession, dos_socios: DosSocios
) -> None:
    salida = await service.wod_today(session, _dueno(dos_socios.a))
    assert salida is not None
    assert (salida.title, salida.score_type, salida.date) == ("Fran", "time", date(2026, 10, 21))
    assert salida.movements and salida.movements[0].is_primary
    dump = salida.model_dump()
    assert "result_count" not in dump
    assert all("movement_id" not in m and "id" not in m for m in dump["movements"])


async def test_sin_wod_hoy_devuelve_none(session: AsyncSession, usuario_real: CrearUsuario) -> None:
    socio = await make_member(
        session, first_name="Zoe", document=unique_document(), phone=None, email=None
    )
    usuario = await usuario_real("member", member_id=socio.id)
    assert await service.wod_today(session, MemberSession(usuario.id, socio.id)) is None
