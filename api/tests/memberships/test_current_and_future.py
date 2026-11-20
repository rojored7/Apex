"""`memberships.service.current_and_future` (S10-B1, US-187; S10-D30). Rojo B1.

Hoy es 2026-10-21 (`reloj`), `expiring_days` 7. La lectura del portal: la membresía que decide el
estado del socio (`current`: vigente, pendiente de pago o vencida) y, aparte, la próxima
(`future`: futura o renovación pendiente de pago). Solo datos de la membresía: ningún id.

- Sin membresías (o solo anuladas): `current` y `future` nulos.
- Vigente: estado EFECTIVO con la política (por vencer, congelada, por clases con las que quedan).
- Vigente y renovación futura: ambas, sin solaparse.
- Renovación pendiente de pago tras una vigente: sale en `future` con su `paid_cop`.
- Solo futura: `current` nulo, `future` con ella.
- Solo vencida: `current` con estado `expired`.
- `paid_cop` solo se calcula para `pending_payment` (el saldo); en el resto es `None`.
- Ajena: un socio nunca ve las del otro.
- Cuatro sentencias a lo sumo y una sola a `payments.payments`.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.memberships import service
from app.modules.memberships.schemas import MemberPlan, MemberPlans
from tests.conftest import ContadorDeConsultas
from tests.factories.members import make_member, unique_document
from tests.factories.memberships import make_freeze, make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan
from tests.memberships._apoyo import TABLA_MEMBRESIAS

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

HOY = date(2026, 10, 21)


async def _socio(session: AsyncSession, nombre: str = "Laura", **cambios: Any) -> Any:
    return await make_member(
        session,
        first_name=nombre,
        last_name="Portal",
        document=unique_document(),
        phone=None,
        email=None,
        **cambios,
    )


async def test_sin_membresias_no_hay_ni_vigente_ni_futura(session: AsyncSession) -> None:
    socio = await _socio(session)
    assert await service.current_and_future(session, socio.id) == MemberPlans(None, None)


async def test_solo_anuladas_equivale_a_ninguna(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(session, socio, plan, status="cancelled", start=HOY - timedelta(days=60))
    assert await service.current_and_future(session, socio.id) == MemberPlans(None, None)


async def test_una_vigente_trae_el_estado_efectivo_y_los_datos_del_plan(
    session: AsyncSession,
) -> None:
    socio, plan = await _socio(session), await make_plan(session, name="Mensual")
    await make_membership(
        session,
        socio,
        plan,
        status="active",
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        price=120_000,
    )
    resultado = await service.current_and_future(session, socio.id)
    assert resultado.future is None
    assert resultado.current == MemberPlan(
        plan_name="Mensual",
        status="active",
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 31),
        classes_remaining=None,
        agreed_price_cop=120_000,
        paid_cop=None,
    )


async def test_por_vencer_con_la_politica_de_siete_dias(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 9, 26), end=date(2026, 10, 26)
    )
    actual = (await service.current_and_future(session, socio.id)).current
    assert actual is not None and actual.status == "expiring"


async def test_congelada_hoy_se_ve_congelada(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    membresia = await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 11, 15)
    )
    await make_freeze(session, membresia, date(2026, 10, 20), date(2026, 10, 23))
    actual = (await service.current_and_future(session, socio.id)).current
    assert actual is not None and actual.status == "frozen"


async def test_por_clases_trae_las_que_quedan(session: AsyncSession) -> None:
    socio = await _socio(session)
    plan = await make_plan(session, kind="classes", duration_days=90, class_count=12)
    await make_membership(
        session,
        socio,
        plan,
        status="active",
        start=date(2026, 10, 1),
        end=date(2026, 12, 31),
        classes_remaining=7,
    )
    actual = (await service.current_and_future(session, socio.id)).current
    assert actual is not None and actual.classes_remaining == 7


async def test_vigente_y_futura_salen_las_dos(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 11, 1), end=date(2026, 11, 30)
    )
    resultado = await service.current_and_future(session, socio.id)
    assert resultado.current is not None and resultado.current.end_date == date(2026, 10, 31)
    assert resultado.future is not None and resultado.future.start_date == date(2026, 11, 1)


async def test_la_renovacion_pendiente_de_pago_sale_como_futura_con_su_pagado(
    session: AsyncSession,
) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    renovacion = await make_membership(
        session,
        socio,
        plan,
        status="pending_payment",
        start=date(2026, 11, 1),
        end=date(2026, 11, 30),
        price=120_000,
    )
    await make_payment(session, renovacion, amount=50_000)
    await make_payment(session, renovacion, amount=10_000, voided=True)
    resultado = await service.current_and_future(session, socio.id)
    assert resultado.current is not None and resultado.current.paid_cop is None
    assert resultado.future is not None
    assert (resultado.future.status, resultado.future.paid_cop) == ("pending_payment", 50_000)


async def test_solo_una_futura_deja_current_vacio(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 11, 1), end=date(2026, 11, 30)
    )
    resultado = await service.current_and_future(session, socio.id)
    assert resultado.current is None
    assert resultado.future is not None and resultado.future.status == "active"


async def test_solo_vencida_se_ve_como_current_vencida(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 8, 1), end=date(2026, 8, 31)
    )
    resultado = await service.current_and_future(session, socio.id)
    assert resultado.current is not None and resultado.current.status == "expired"
    assert resultado.future is None


async def test_la_pendiente_de_pago_sin_vigente_es_current_con_su_saldo(
    session: AsyncSession,
) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    membresia = await make_membership(
        session, socio, plan, status="pending_payment", start=HOY, price=120_000
    )
    await make_payment(session, membresia, amount=20_000)
    actual = (await service.current_and_future(session, socio.id)).current
    assert actual is not None
    assert (actual.status, actual.paid_cop, actual.agreed_price_cop) == (
        "pending_payment",
        20_000,
        120_000,
    )


async def test_el_hoy_pedido_manda_sobre_el_reloj(session: AsyncSession) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    actual = (await service.current_and_future(session, socio.id, today=date(2026, 11, 5))).current
    assert actual is not None and actual.status == "expired"


async def test_nunca_mezcla_las_membresias_de_otro_socio(session: AsyncSession) -> None:
    uno, otro = await _socio(session, "Uno"), await _socio(session, "Otro")
    plan = await make_plan(session)
    await make_membership(
        session, otro, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    assert await service.current_and_future(session, uno.id) == MemberPlans(None, None)


def test_el_contrato_no_lleva_ningun_id() -> None:
    campos = {*MemberPlan.__dataclass_fields__, *MemberPlans.__dataclass_fields__}
    assert not [c for c in campos if c == "id" or c.endswith("_id")]


async def test_el_costo_son_a_lo_sumo_cuatro_sentencias_y_una_a_pagos(
    session: AsyncSession, contador_de_consultas: ContadorDeConsultas
) -> None:
    socio, plan = await _socio(session), await make_plan(session)
    await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 31)
    )
    renovacion = await make_membership(
        session,
        socio,
        plan,
        status="pending_payment",
        start=date(2026, 11, 1),
        end=date(2026, 11, 30),
    )
    await make_payment(session, renovacion, amount=1_000)
    with contador_de_consultas.midiendo() as contador:
        await service.current_and_future(session, socio.id)
    assert len(contador.sentencias) <= 4, contador.sentencias
    assert contador.de("payments.payments") == 1
    assert contador.de(TABLA_MEMBRESIAS) == 1
