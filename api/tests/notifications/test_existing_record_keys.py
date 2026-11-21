"""El generador de récord usa su PROPIA consulta de avisos existentes (S10-D8; MEDIUM de D6).

La clave `(rule_id, membership_id, target_date)` no sirve para un aviso de récord (`membership_id`
es nulo): `records.existing_for_record` consulta `(rule_id, record_id)` por el índice parcial
`uq_notifications_rule_record` de `0052`, y la idempotencia del evento descansa en ella.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications import records
from tests.factories.notifications import make_notification, make_rule

pytestmark = pytest.mark.usefixtures("reloj")


async def test_existing_for_record_devuelve_las_reglas_con_aviso(session: AsyncSession) -> None:
    regla = await make_rule(
        session, name="R", trigger="personal_record_set", offset_days=0, channel="push"
    )
    record_a, record_b = uuid4(), uuid4()
    await make_notification(session, regla, membership_id=None, record_id=record_a, channel="push")

    assert await records.existing_for_record(session, [regla.id], record_a) == {regla.id}
    assert await records.existing_for_record(session, [regla.id], record_b) == set()
    assert await records.existing_for_record(session, [], record_a) == set()


async def test_la_consulta_usa_el_indice_parcial(session: AsyncSession) -> None:
    regla = await make_rule(
        session, name="R", trigger="personal_record_set", offset_days=0, channel="push"
    )
    await session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        await session.execute(
            text(
                "EXPLAIN SELECT rule_id FROM notifications.notifications "
                "WHERE record_id IS NOT NULL AND record_id = :r AND rule_id = ANY(:ids)"
            ),
            {"r": uuid4(), "ids": [regla.id]},
        )
    ).scalars()
    assert any("uq_notifications_rule_record" in linea for linea in plan)
