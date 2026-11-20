"""`portal.summary.build` (S10-B1, US-187; S10-D29). Pura: sin base, sin reloj, sin red.

Estados: vigente; vigente y futura; sin membresía; `pending_payment` con saldo; por clases; vencida
(trae los medios de pago para renovar); WOD de hoy con y sin marca propia.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

from app.modules.memberships.schemas import MemberPlan, MemberPlans
from app.modules.payments.schemas import PaymentMethodOut
from app.modules.payments.service import LastPayment
from app.modules.portal import summary
from app.modules.results.schemas import MemberWodResult
from app.modules.wods.service import WodTitle

HOY = date(2026, 10, 21)
METODOS = [
    PaymentMethodOut(code="cash", label="Efectivo", hint=""),
    PaymentMethodOut(code="nequi", label="Nequi", hint="300 000 0000"),
]


def _plan(**cambios: object) -> MemberPlan:
    base: dict[str, object] = {
        "plan_name": "Mensual",
        "status": "active",
        "start_date": date(2026, 10, 1),
        "end_date": date(2026, 10, 31),
        "classes_remaining": None,
        "agreed_price_cop": 120_000,
        "paid_cop": None,
    }
    base.update(cambios)
    return MemberPlan(**base)  # type: ignore[arg-type]


PAGO = LastPayment(amount_cop=120_000, method="cash", paid_at=datetime(2026, 10, 1, 15, tzinfo=UTC))
WOD = WodTitle(uuid4(), "Fran", HOY, "time", None)
MARCA = MemberWodResult("rx", 300, None, None, None, False, "validated")


def _build(
    plans: MemberPlans,
    *,
    pago: LastPayment | None = PAGO,
    wod: WodTitle | None = WOD,
    marca: MemberWodResult | None = None,
) -> summary.MeSummaryOut:
    return summary.build("Laura", plans, pago, wod, marca, METODOS)


def test_vigente_al_dia() -> None:
    salida = _build(MemberPlans(_plan(), None))
    assert (salida.first_name, salida.status) == ("Laura", "active")
    assert salida.membership is not None and salida.membership.plan_name == "Mensual"
    assert salida.future_membership is None and salida.balance_cop is None
    assert salida.last_payment is not None and salida.last_payment.amount_cop == 120_000
    assert salida.payment_methods == []  # al día: nada que renovar


def test_vigente_y_futura() -> None:
    futura = _plan(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))
    salida = _build(MemberPlans(_plan(), futura))
    assert salida.future_membership is not None
    assert salida.future_membership.start_date == date(2026, 11, 1)
    assert salida.status == "active"


def test_sin_membresia_es_none_sin_medios_de_pago() -> None:
    salida = _build(MemberPlans(None, None), pago=None)
    assert (salida.status, salida.membership, salida.future_membership) == ("none", None, None)
    assert salida.last_payment is None and salida.payment_methods == []
    assert salida.balance_cop is None


def test_solo_futura_deja_el_estado_en_none() -> None:
    salida = _build(MemberPlans(None, _plan(start_date=date(2026, 11, 1))))
    assert salida.status == "none" and salida.membership is None
    assert salida.future_membership is not None


def test_pending_payment_trae_el_saldo() -> None:
    plan = _plan(status="pending_payment", agreed_price_cop=120_000, paid_cop=20_000)
    salida = _build(MemberPlans(plan, None))
    assert (salida.status, salida.balance_cop) == ("pending_payment", 100_000)


def test_el_saldo_de_una_renovacion_pendiente_sale_de_la_futura() -> None:
    futura = _plan(status="pending_payment", paid_cop=50_000, start_date=date(2026, 11, 1))
    salida = _build(MemberPlans(_plan(), futura))
    assert (salida.status, salida.balance_cop) == ("active", 70_000)


def test_el_saldo_nunca_es_negativo() -> None:
    plan = _plan(status="pending_payment", paid_cop=999_999)
    assert _build(MemberPlans(plan, None)).balance_cop == 0


def test_por_clases_lleva_las_que_quedan() -> None:
    salida = _build(MemberPlans(_plan(classes_remaining=7), None))
    assert salida.membership is not None and salida.membership.classes_remaining == 7


def test_vencida_y_por_vencer_traen_los_medios_para_renovar() -> None:
    for estado in ("expired", "expiring"):
        salida = _build(MemberPlans(_plan(status=estado), None))
        assert [m.code for m in salida.payment_methods] == ["cash", "nequi"], estado
        assert salida.payment_methods[1].hint == "300 000 0000"


def test_wod_de_hoy_y_marca_propia() -> None:
    salida = _build(MemberPlans(_plan(), None), marca=MARCA)
    assert salida.wod_today is not None
    assert (salida.wod_today.title, salida.wod_today.score_type) == ("Fran", "time")
    assert salida.my_result is not None
    assert (salida.my_result.seconds, salida.my_result.status) == (300, "validated")


def test_sin_wod_no_hay_marca_aunque_se_pase() -> None:
    salida = _build(MemberPlans(_plan(), None), wod=None, marca=MARCA)
    assert salida.wod_today is None and salida.my_result is None


def test_wod_sin_marca() -> None:
    salida = _build(MemberPlans(_plan(), None), marca=None)
    assert salida.wod_today is not None and salida.my_result is None
