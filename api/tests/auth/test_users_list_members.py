"""`GET /users` y las cuentas `member` (S10-A2, S10-D26, S10-D77.8). Rojo A2.

Por defecto la lista excluye a los socios; con `role=member` los lista SIN correo (`email = null`
y su `member_id`); `q` sobre ellos solo acepta un correo COMPLETO (por índice); ninguna ruta de
la lista descifra (cero filas `decrypt`).
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto.keyring import Keyring
from tests.auth._cuentas import USERS
from tests.conftest import Cabeceras, CrearUsuario
from tests.members._apoyo import operaciones

CORREO = "socio.lista@correo.co"


async def _listar(cliente: AsyncClient, cab: dict[str, str], **params: str) -> dict[str, Any]:
    r = await cliente.get(USERS, params={"limit": "200", **params}, headers=cab)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_por_defecto_la_lista_excluye_a_los_socios(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await usuario_real("member", email=CORREO)
    cuerpo = await _listar(app_http, cabeceras(admin))
    ids = {f["id"] for f in cuerpo["items"]}
    assert str(admin.id) in ids and str(socio.id) not in ids


async def test_con_role_member_lista_sin_correos(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await usuario_real("member", email=CORREO)
    cuerpo = await _listar(app_http, cabeceras(admin), role="member")
    (fila,) = [f for f in cuerpo["items"] if f["id"] == str(socio.id)]
    assert fila["email"] is None and fila["member_id"] == str(socio.user.member_id)
    assert CORREO not in str(cuerpo)


async def test_q_parcial_no_encuentra_y_un_correo_completo_si(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await usuario_real("member", email=CORREO)
    for parcial in ("socio.lista", "correo.co", "socio", "@correo"):
        assert (await _listar(app_http, cabeceras(admin), role="member", q=parcial))["items"] == []
    exacto = await _listar(app_http, cabeceras(admin), role="member", q=CORREO.upper())
    assert [f["id"] for f in exacto["items"]] == [str(socio.id)]
    assert exacto["items"][0]["email"] is None


async def test_la_lista_no_deja_filas_decrypt(
    app_http: AsyncClient,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    await usuario_real("member", email=CORREO)
    await _listar(app_http, cabeceras(admin), role="member", q=CORREO)
    await _listar(app_http, cabeceras(admin))
    await session.commit()
    assert await operaciones(session, verb="decrypt", data_class="auth.login_email") == []
