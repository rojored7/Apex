"""`GET /members/{id}/portal-account`: los cuatro estados (S10-A3, US-185). Rojo A3.

`none` (sin cuenta), `invited` (sin contraseña), `active` (con contraseña) y `locked` (bloqueada o
inactiva). Sin cuenta y con el socio de baja o inexistente, 404. No descifra nada y devuelve el
`user_id` para el botón «Reenviar invitación». Una cuenta borrada cuenta como `none`.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.crypto.keyring import Keyring
from tests.auth._portal import socio_con_correo
from tests.conftest import CLAVE_PRUEBA, Cabeceras, CrearUsuario
from tests.factories.users import make_user
from tests.members._apoyo import operaciones

API = "/api/v1"


def _ruta(member_id: object) -> str:
    return f"{API}/members/{member_id}/portal-account"


async def test_sin_cuenta_el_estado_es_none(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    r = await app_http.get(_ruta(socio), headers=cabeceras(admin))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json() == {"status": "none", "user_id": None}


@pytest.mark.parametrize(
    ("kwargs", "esperado"),
    [
        ({"password": None}, "invited"),
        ({"password": CLAVE_PRUEBA}, "active"),
        ({"password": CLAVE_PRUEBA, "locked_at": "ahora"}, "locked"),
        ({"password": CLAVE_PRUEBA, "is_active": False}, "locked"),
    ],
)
async def test_los_estados_de_una_cuenta_viva(
    kwargs: dict[str, object],
    esperado: str,
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    if kwargs.get("locked_at") == "ahora":
        kwargs = {**kwargs, "locked_at": current_clock().now_utc()}
    cuenta = await make_user(
        session,
        role="member",
        member_id=socio,
        email=f"{uuid4().hex[:8]}@correo.co",
        **kwargs,  # type: ignore[arg-type]
    )
    r = await app_http.get(_ruta(socio), headers=cabeceras(admin))
    assert r.status_code == 200, r.text
    assert r.json() == {"status": esperado, "user_id": str(cuenta.id)}
    assert await operaciones(session, verb="decrypt", record_id=socio) == []


async def test_una_cuenta_borrada_cuenta_como_none(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    await make_user(
        session,
        role="member",
        member_id=socio,
        email=f"{uuid4().hex[:8]}@correo.co",
        deleted_at=current_clock().now_utc(),
    )
    r = await app_http.get(_ruta(socio), headers=cabeceras(admin))
    assert r.json() == {"status": "none", "user_id": None}


async def test_socio_de_baja_sin_cuenta_o_inexistente_da_404(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    baja = await socio_con_correo(session, deleted_at=current_clock().now_utc())
    for member_id in (baja, uuid4()):
        r = await app_http.get(_ruta(member_id), headers=cabeceras(admin))
        assert r.status_code == 404 and r.json()["error"]["code"] == "member_not_found"
