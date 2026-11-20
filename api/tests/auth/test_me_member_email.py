"""`GET /auth/me` de un socio (S10-A2, S10-D26). Rojo A2.

Devuelve su correo descifrado con propósito `self` y deja UNA fila `decrypt`; el personal recibe
su correo en claro sin tocar el bus.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto.keyring import Keyring
from tests.auth._cuentas import ME
from tests.conftest import Cabeceras, CrearUsuario
from tests.members._apoyo import operaciones

CORREO = "socio.me@correo.co"


async def test_me_de_un_socio_trae_su_correo_y_una_fila_decrypt_self(
    app_http: AsyncClient,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    socio = await usuario_real("member", email=CORREO)
    antes = len(await operaciones(session, verb="decrypt", record_id=socio.id))
    r = await app_http.get(ME, headers=cabeceras(socio))
    assert r.status_code == 200, r.text
    assert r.json()["email"] == CORREO and r.json()["role"] == "member"
    await session.commit()
    nuevas = (await operaciones(session, verb="decrypt", record_id=socio.id))[antes:]
    assert [(f["purpose"], f["count"], f["data_class"]) for f in nuevas] == [
        ("self", 1, "auth.login_email")
    ]


async def test_me_del_personal_no_toca_el_bus(
    app_http: AsyncClient,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
) -> None:
    coach = await usuario_real("coach")
    r = await app_http.get(ME, headers=cabeceras(coach))
    assert r.status_code == 200 and r.json()["email"] == coach.email
    await session.commit()
    for verbo in ("encrypt", "decrypt", "index"):
        assert await operaciones(session, verb=verbo, user_id=coach.id) == []
