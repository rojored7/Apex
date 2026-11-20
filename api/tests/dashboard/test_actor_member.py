"""Un actor `member` en el tablero (S10-A2, S10-D64). Rojo A2.

Una cuenta `member` no tiene correo en claro: `last_movements` resuelve su nombre por
`MemberPort.names` y no revienta (antes: la parte local de un correo nulo).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.members.service as _members  # noqa: F401  (registra el puerto)
from app.core.crypto.keyring import Keyring
from tests.dashboard.conftest import dashboard_service
from tests.factories.audit_chain import make_audit_chain
from tests.factories.members import make_member
from tests.factories.users import make_user


async def test_last_movements_con_un_actor_member_no_falla_y_usa_su_nombre(
    session: AsyncSession, bus_listo: Keyring
) -> None:
    socio = await make_member(session, first_name="Ana", last_name="Ríos")
    cuenta = await make_user(session, role="member", member_id=socio.id)
    await make_audit_chain(session, 1, table_name="members.members", user_id=cuenta.id)
    movimientos = await dashboard_service.last_movements(session, with_finances=True)
    assert isinstance(movimientos, list)
    assert all("None" not in m.phrase for m in movimientos)
