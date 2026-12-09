"""`POST /api/v1/me/password` y la cubeta `password-change` (S10-A4; S10-D27, S10-D77 (9); M-10).

- `/me/password` hace lo mismo que `/auth/me/password` pero solo para el rol `member`
  (`require_member`): admin y coach reciben 403.
- La cubeta por usuario `password-change` (5 cada 15 minutos) cuenta TODOS los intentos de las dos
  rutas: el sexto da 429 aunque venga de otra IP y con la contraseña correcta.
"""

from __future__ import annotations

from httpx import AsyncClient, Response

from app.core.clock import FrozenClock
from tests.auth._cuentas import NUEVA, avanzar
from tests.auth._sesion import (
    LOGIN,
    ORIGEN_AJENO,
    REFRESH,
    cookie_de,
    post_auth,
    set_cookie,
)
from tests.conftest import CLAVE_PRUEBA, ClienteDesde, CrearUsuario, UsuarioPrueba

ME = "/api/v1/me/password"
AUTH_ME = "/api/v1/auth/me/password"
ERRADA = "No-Es-La-Actual-1"


async def _cambiar(
    cliente: AsyncClient, ruta: str, usuario: UsuarioPrueba, actual: str, nueva: str = NUEVA
) -> Response:
    return await post_auth(
        cliente,
        ruta,
        json={"current_password": actual, "new_password": nueva},
        headers={"Authorization": f"Bearer {usuario.token}"},
    )


async def test_un_socio_cambia_su_contrasena_por_la_ruta_me(
    app_http: AsyncClient, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    r = await _cambiar(app_http, ME, socio, CLAVE_PRUEBA)
    assert r.status_code == 200, r.text
    assert r.json()["access_token"] and r.json()["expires_in"] > 0
    assert r.headers["cache-control"] == "no-store"


async def test_la_contrasena_actual_equivocada_da_422_igual_que_en_auth(
    app_http: AsyncClient, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    r = await _cambiar(app_http, ME, socio, ERRADA)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_current_password"


async def test_admin_y_coach_reciben_403_en_me_password(
    app_http: AsyncClient, usuario_real: CrearUsuario
) -> None:
    for rol in ("admin", "coach"):
        usuario = await usuario_real(rol)
        r = await _cambiar(app_http, ME, usuario, CLAVE_PRUEBA)
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", rol


async def test_sin_sesion_me_password_da_401(app_http: AsyncClient) -> None:
    r = await post_auth(app_http, ME, json={"current_password": "x", "new_password": "y"})
    assert r.status_code == 401


async def test_el_sexto_intento_en_15_minutos_da_429_desde_otra_ip(
    cliente_desde: ClienteDesde, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    for i in range(5):
        r = await _cambiar(cliente_desde(f"203.0.113.{10 + i}"), ME, socio, ERRADA)
        assert r.status_code == 422, (i, r.text)
    sexto = await _cambiar(cliente_desde("198.51.100.99"), ME, socio, CLAVE_PRUEBA)
    assert sexto.status_code == 429 and sexto.json()["error"]["code"] == "rate_limited"
    assert int(sexto.headers["retry-after"]) >= 1


async def test_la_cubeta_se_comparte_entre_las_dos_rutas_y_cuenta_los_exitos(
    cliente_desde: ClienteDesde, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    for i in range(3):
        assert (
            await _cambiar(cliente_desde(f"203.0.113.{20 + i}"), AUTH_ME, socio, ERRADA)
        ).status_code == 422
    for i in range(2):
        assert (
            await _cambiar(cliente_desde(f"203.0.113.{30 + i}"), ME, socio, ERRADA)
        ).status_code == 422
    r = await _cambiar(cliente_desde("198.51.100.50"), AUTH_ME, socio, CLAVE_PRUEBA)
    assert r.status_code == 429


async def test_la_cubeta_es_por_usuario(
    cliente_desde: ClienteDesde, usuario_real: CrearUsuario
) -> None:
    primero = await usuario_real("coach")
    for i in range(5):
        await _cambiar(cliente_desde(f"203.0.113.{40 + i}"), AUTH_ME, primero, ERRADA)
    otro = await usuario_real("coach")
    r = await _cambiar(cliente_desde("198.51.100.60"), AUTH_ME, otro, CLAVE_PRUEBA)
    assert r.status_code == 200


# V4 (S10-D121): el navegador no manda `apex_refresh` (Path=/api/v1/auth) a `/api/v1/me/password`.
# Sin la cookie, el cambio revocaba TODAS las sesiones, también la del socio que lo hizo. El alias
# abre una sesión nueva y fija su cookie: la propia sigue viva y las demás quedan revocadas.


async def _entrar(cliente: AsyncClient, socio: UsuarioPrueba) -> tuple[str, str]:
    r = await post_auth(cliente, LOGIN, json={"email": socio.email, "password": CLAVE_PRUEBA})
    assert r.status_code == 200, r.text
    refresh = cookie_de(r)
    assert refresh
    return r.json()["access_token"], refresh


async def test_me_password_sin_cookie_deja_viva_la_sesion_propia_y_corta_las_demas(
    app_http: AsyncClient, usuario_real: CrearUsuario, reloj: FrozenClock
) -> None:
    socio = await usuario_real("member")
    access, _propia = await _entrar(app_http, socio)
    _, otra = await _entrar(app_http, socio)
    avanzar(reloj, 1)

    r = await post_auth(
        app_http,
        ME,
        json={"current_password": CLAVE_PRUEBA, "new_password": NUEVA},
        headers={"Authorization": f"Bearer {access}"},
    )

    assert r.status_code == 200, r.text
    nueva_sesion = cookie_de(r)
    assert nueva_sesion, "el alias debe fijar la cookie de la sesión nueva"
    crudo = set_cookie(r).lower()
    assert "path=/api/v1/auth" in crudo and "httponly" in crudo
    assert (await post_auth(app_http, REFRESH, cookie=nueva_sesion)).status_code == 200
    assert (await post_auth(app_http, REFRESH, cookie=otra)).status_code == 401


async def test_me_password_con_clave_errada_no_fija_cookie(
    app_http: AsyncClient, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    r = await _cambiar(app_http, ME, socio, ERRADA)
    assert r.status_code == 422 and set_cookie(r) == ""


async def test_me_password_desde_otro_origen_da_403_sin_cambiar_nada(
    app_http: AsyncClient, usuario_real: CrearUsuario
) -> None:
    """El alias ahora fija una cookie de sesión: exige el mismo origen, como login y refresh."""
    socio = await usuario_real("member")
    r = await post_auth(
        app_http,
        ME,
        origin=ORIGEN_AJENO,
        json={"current_password": CLAVE_PRUEBA, "new_password": NUEVA},
        headers={"Authorization": f"Bearer {socio.token}"},
    )
    assert r.status_code == 403 and set_cookie(r) == ""
