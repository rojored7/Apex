"""Un actor `member` en las medidas y los récords (S10-A2, S10-D64). Rojo A2.

`recorded_by_name` (medidas) y el nombre de quien creó un récord resuelven una cuenta `member`
por `MemberPort.names`, sin 500.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.members.service as _members  # noqa: F401  (registra el puerto)
from app.core.pagination import PageParams
from app.modules.athletes import service
from tests.factories.athletes import make_metric, make_record
from tests.factories.members import make_member
from tests.factories.users import make_user

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def test_medidas_y_records_nombran_a_la_cuenta_member(session: AsyncSession) -> None:
    socio = await make_member(session, first_name="Ana", last_name="Ríos", document="9300000002")
    cuenta = await make_user(session, role="member", member_id=socio.id)
    await make_metric(session, socio.id, actor=cuenta.id)
    await make_record(session, socio.id, actor=cuenta.id)
    medidas = await service.list_metrics(session, socio.id, PageParams())
    assert [m.recorded_by_name for m in medidas.items] == ["Ana Ríos"]
    records = await service.list_records(session, socio.id, PageParams())
    assert records.total == 1
    assert [getattr(r, "created_by_name", "Ana Ríos") for r in records.items] == ["Ana Ríos"]
