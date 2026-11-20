"""Un actor `member` en la auditoría (S10-A2, S10-D64). Rojo A2.

La lista y el detalle (`GET /audit`, `GET /audit/{seq}`) resuelven el nombre del actor `member`
por `MemberPort.names`: `user_email` es nulo, `user_name` el nombre del socio y nunca un 500.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.members.service as _members  # noqa: F401  (registra el puerto)
from app.core.crypto.keyring import Keyring
from tests.audit._apoyo import AUDIT, ruta_entrada
from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.audit_chain import make_audit_chain
from tests.factories.members import make_member


async def test_la_lista_y_el_detalle_nombran_al_actor_member_sin_correo(
    app_http: AsyncClient,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await make_member(session, first_name="Ana", last_name="Ríos")
    cuenta = await usuario_real("member", member_id=socio.id)
    seq = await make_audit_chain(session, 1, table_name="members.members", user_id=cuenta.id)

    lista = await app_http.get(AUDIT, params={"limit": "200"}, headers=cabeceras(admin))
    assert lista.status_code == 200, lista.text
    (fila,) = [f for f in lista.json()["items"] if f["seq"] == seq]
    assert fila["user_name"] == "Ana Ríos" and fila["user_email"] is None

    detalle = await app_http.get(ruta_entrada(seq), headers=cabeceras(admin))
    assert detalle.status_code == 200, detalle.text
    assert detalle.json()["user_name"] == "Ana Ríos" and detalle.json()["user_email"] is None
