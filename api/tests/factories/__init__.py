"""Fábricas de datos de prueba por tabla (plan del Sprint 2, sección 2).

`FACTORIES` mapea `esquema.tabla` a su fábrica. Cada fábrica termina con
`await session.commit()`: con la `session` de savepoint libera el savepoint, así los datos
quedan fuera de lo que una petición fallida revierte. B7 agrega `members.members` (necesita el
bus listo) y B9 `plans.plans` (sin columnas cifradas); S3-B1 `memberships.memberships` (pide
el socio y el plan); S3-B2 `memberships.membership_freezes` (pide la membresía); S3-B3
`payments.payments` (pide la membresía); S4A-B1 `worker.job_runs` (sin columnas cifradas).
`test_no_plaintext_at_rest.py` exige una fábrica por cada tabla con columnas cifradas.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from tests.factories.athletes import make_metric, make_record
from tests.factories.job_runs import make_job_run
from tests.factories.members import make_member, make_push_subscription
from tests.factories.memberships import make_freeze, make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan
from tests.factories.users import make_one_time_token, make_user

FACTORIES: dict[str, Callable[..., Awaitable[Any]]] = {
    "athletes.body_metrics": make_metric,
    "athletes.personal_records": make_record,
    "auth.users": make_user,
    "auth.one_time_tokens": make_one_time_token,
    "members.members": make_member,
    "members.push_subscriptions": make_push_subscription,
    "memberships.memberships": make_membership,
    "memberships.membership_freezes": make_freeze,
    "payments.payments": make_payment,
    "plans.plans": make_plan,
    "worker.job_runs": make_job_run,
}
