"""Armado puro del resumen del inicio (S10-B1, US-187; S10-D29, S10-D30). Privado del módulo.

`build` no lee nada: recibe lo que los services dueños ya entregaron y lo proyecta campo a campo en
`MeSummaryOut`. Reglas:
- `status` es el de la membresía vigente (`current`) o `none` (sin ella, aunque haya una futura).
- `balance_cop` es `agreed_price_cop - paid_cop` (nunca negativo) de la primera membresía
  `pending_payment` entre la vigente y la futura; sin ninguna, `None`.
- `payment_methods` (los medios y su pista, para «Para renovar») solo con el estado `expired` o
  `expiring`; en los demás va vacía.
- `my_result` solo existe si hay WOD hoy.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, TypeGuard, get_args

from app.modules.memberships.schemas import MemberPlan, MemberPlans
from app.modules.payments.schemas import LastPayment, PaymentMethodOut
from app.modules.portal.schemas import (
    PAYMENT_METHOD_STATUSES,
    MeLastPaymentOut,
    MeMarkOut,
    MePaymentMethodOut,
    MePlanOut,
    MeStatus,
    MeSummaryOut,
    MeWodBriefOut,
)
from app.modules.results.schemas import MemberWodResult
from app.modules.wods.service import WodTitle


def plan_out(plan: MemberPlan | None) -> MePlanOut | None:
    if plan is None:
        return None
    return MePlanOut(
        plan_name=plan.plan_name,
        status=str(plan.status),
        start_date=plan.start_date,
        end_date=plan.end_date,
        classes_remaining=plan.classes_remaining,
        agreed_price_cop=plan.agreed_price_cop,
        paid_cop=plan.paid_cop,
    )


_ME_STATUSES: Final[frozenset[str]] = frozenset(get_args(MeStatus))


def _is_me_status(valor: str) -> TypeGuard[MeStatus]:
    return valor in _ME_STATUSES


def status_of(plans: MemberPlans) -> MeStatus:
    """Estado del socio: el de la membresía vigente o `none`. Se valida contra el `Literal`
    `MeStatus` (PY-L5, S10-D106): un estado nuevo de `memberships` debe tratarse a propósito, no
    pasar de largo hasta un fallo de validación del esquema de salida."""
    if plans.current is None:
        return "none"
    valor = str(plans.current.status)
    if not _is_me_status(valor):
        raise ValueError(f"estado de membresía no visible para el socio: {valor!r}")
    return valor


def _balance(plans: MemberPlans) -> int | None:
    for plan in (plans.current, plans.future):
        if plan is not None and str(plan.status) == "pending_payment":
            return max(plan.agreed_price_cop - (plan.paid_cop or 0), 0)
    return None


def build(
    first_name: str,
    plans: MemberPlans,
    last_payment: LastPayment | None,
    wod: WodTitle | None,
    my_result: MemberWodResult | None,
    methods: Sequence[PaymentMethodOut],
) -> MeSummaryOut:
    status = status_of(plans)
    return MeSummaryOut(
        first_name=first_name,
        status=status,
        membership=plan_out(plans.current),
        future_membership=plan_out(plans.future),
        balance_cop=_balance(plans),
        last_payment=(
            MeLastPaymentOut(
                amount_cop=last_payment.amount_cop,
                method=last_payment.method,
                paid_at=last_payment.paid_at,
            )
            if last_payment is not None
            else None
        ),
        payment_methods=(
            [MePaymentMethodOut(code=m.code, label=m.label, hint=m.hint) for m in methods]
            if status in PAYMENT_METHOD_STATUSES
            else []
        ),
        wod_today=(
            MeWodBriefOut(title=wod.title, score_type=wod.score_type) if wod is not None else None
        ),
        my_result=(
            MeMarkOut(
                level=my_result.level,
                seconds=my_result.seconds,
                rounds=my_result.rounds,
                reps=my_result.reps,
                load_g=my_result.load_g,
                capped=my_result.capped,
                status=my_result.status,
            )
            if wod is not None and my_result is not None
            else None
        ),
    )
