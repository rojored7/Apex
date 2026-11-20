"""`POST` y `GET /api/v1/members/{id}/portal-account` por HTTP (S10-A3, US-185; S10-D28). Rojo A3.

Solo admin (coach y socio 403, sin token 401), `Cache-Control: no-store`, 201 con
`{user_id, status, email_sent, activation_url, expires_at}` y los errores del envelope: 404
`member_not_found`, 422 `member_email_missing` con `field = email`, 409 `portal_account_exists`
con `existing_id`. `POST` consume `admin-write` (30 por minuto) y `GET` `staff-read` (120).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.crypto.keyring import Keyring
from tests.auth._portal import socio_con_correo
from tests.conftest import Cabeceras, CrearUsuario

API = "/api/v1"


def _ruta(member_id: object) -> str:
    return f"{API}/members/{member_id}/portal-account"


async def test_el_admin_crea_la_cuenta_y_recibe_201_sin_cache(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    r = await app_http.post(_ruta(socio), headers=cabeceras(admin))
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    datos = r.json()
    assert set(datos) == {"user_id", "status", "email_sent", "activation_url", "expires_at"}
    assert datos["status"] == "invited" and datos["email_sent"] is False
    assert datos["activation_url"].startswith("http://localhost")  # el canal está apagado
    assert "/restablecer/" in datos["activation_url"]


@pytest.mark.parametrize("metodo", ["post", "get"])
@pytest.mark.parametrize("rol", ["coach", "member"])
async def test_coach_y_socio_reciben_403(
    metodo: str,
    rol: str,
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
) -> None:
    usuario = await usuario_real(rol)
    r = await getattr(app_http, metodo)(_ruta(uuid4()), headers=cabeceras(usuario))
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize("metodo", ["post", "get"])
async def test_sin_token_da_401(metodo: str, app_http: AsyncClient) -> None:
    r = await getattr(app_http, metodo)(_ruta(uuid4()))
    assert r.status_code == 401


async def test_errores_404_422_y_409_con_el_envelope(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    h = cabeceras(admin)
    baja = await socio_con_correo(session, deleted_at=current_clock().now_utc())
    r = await app_http.post(_ruta(baja), headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "member_not_found"
    sin_correo = await socio_con_correo(session, None)
    r = await app_http.post(_ruta(sin_correo), headers=h)
    error = r.json()["error"]
    assert r.status_code == 422 and error["code"] == "member_email_missing"
    assert error["field"] == "email"
    vivo = await socio_con_correo(session)
    primera = await app_http.post(_ruta(vivo), headers=h)
    r = await app_http.post(_ruta(vivo), headers=h)
    error = r.json()["error"]
    assert r.status_code == 409 and error["code"] == "portal_account_exists"
    assert error["existing_id"] == primera.json()["user_id"]


async def test_id_mal_formado_da_422(
    app_http: AsyncClient, usuario_real: CrearUsuario, cabeceras: Cabeceras
) -> None:
    admin = await usuario_real("admin")
    r = await app_http.post(_ruta("no-es-uuid"), headers=cabeceras(admin))
    assert r.status_code == 422


async def test_el_post_consume_admin_write_y_la_31_da_429_sin_crear(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    otro = await usuario_real("admin")
    h = cabeceras(admin)
    for _ in range(30):
        assert (await app_http.post(_ruta(uuid4()), headers=h)).status_code == 404
    r = await app_http.post(_ruta(uuid4()), headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    assert (await app_http.post(_ruta(uuid4()), headers=cabeceras(otro))).status_code == 404


async def test_el_get_consume_staff_read_y_la_121_da_429(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    h = cabeceras(admin)
    for _ in range(120):
        assert (await app_http.get(_ruta(uuid4()), headers=h)).status_code == 404
    r = await app_http.get(_ruta(uuid4()), headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
