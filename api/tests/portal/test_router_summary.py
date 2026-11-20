"""`GET /me/summary` y `GET /me/wod-today` (S10-B1, US-187; S10-D29, S10-D30). Rojo B1.

Solo rol `member` con socio vivo; admin y coach 403; sin token 401; `no-store`; cubeta
`portal-read`; forma exacta de las salidas (sin ids ni campos del personal).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.conftest import Cabeceras, CrearUsuario
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

SUMMARY = "/api/v1/me/summary"
WOD = "/api/v1/me/wod-today"

CAMPOS_RESUMEN = {
    "first_name",
    "status",
    "membership",
    "future_membership",
    "balance_cop",
    "last_payment",
    "payment_methods",
    "wod_today",
    "my_result",
}
CAMPOS_PLAN = {
    "plan_name",
    "status",
    "start_date",
    "end_date",
    "classes_remaining",
    "agreed_price_cop",
    "paid_cop",
}
CAMPOS_WOD = {
    "id",
    "date",
    "title",
    "score_type",
    "time_cap_s",
    "description",
    "benchmark_id",
    "benchmark_name",
    "movements",
}
CAMPOS_MOVIMIENTO = {
    "movement_name",
    "position",
    "reps",
    "load_rx_m_g",
    "load_rx_f_g",
    "notes",
    "is_primary",
}


async def test_el_socio_ve_su_resumen_con_la_forma_exacta(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(SUMMARY, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == CAMPOS_RESUMEN
    assert set(cuerpo["membership"]) == CAMPOS_PLAN
    assert cuerpo["first_name"] == "Ana" and cuerpo["status"] == "active"
    assert cuerpo["membership"]["end_date"] == "2026-10-31"
    assert cuerpo["membership"]["agreed_price_cop"] == 111_000
    assert set(cuerpo["last_payment"]) == {"amount_cop", "method", "paid_at"}
    assert set(cuerpo["wod_today"]) == {"title", "score_type"}
    assert cuerpo["my_result"] is None and cuerpo["future_membership"] is None


async def test_la_marca_propia_sale_con_su_forma(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(SUMMARY, headers=cabeceras(dos_socios.b.usuario))
    assert r.status_code == 200
    marca = r.json()["my_result"]
    assert set(marca) == {"level", "seconds", "rounds", "reps", "load_g", "capped", "status"}
    assert marca["seconds"] == 555


async def test_el_wod_de_hoy_trae_movimientos_sin_ids_ni_conteos(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(WOD, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == CAMPOS_WOD
    assert cuerpo["title"] == "Fran" and cuerpo["date"] == "2026-10-21"
    assert cuerpo["movements"] and set(cuerpo["movements"][0]) == CAMPOS_MOVIMIENTO


async def test_sin_wod_hoy_responde_200_con_null(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    r = await app_http.get(WOD, headers=cabeceras(socio))
    assert r.status_code == 200 and r.json() is None


async def test_ambas_rutas_son_no_store(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    for ruta in (SUMMARY, WOD):
        r = await app_http.get(ruta, headers=cabeceras(dos_socios.a.usuario))
        assert r.headers["cache-control"] == "no-store", ruta


async def test_admin_y_coach_reciben_403(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    for rol in ("admin", "coach"):
        usuario = await usuario_real(rol)
        for ruta in (SUMMARY, WOD):
            r = await app_http.get(ruta, headers=cabeceras(usuario))
            assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", (rol, ruta)


async def test_sin_token_401(app_http: AsyncClient) -> None:
    for ruta in (SUMMARY, WOD):
        assert (await app_http.get(ruta)).status_code == 401, ruta


async def test_un_socio_dado_de_baja_recibe_401(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member", activo=False)
    assert (await app_http.get(SUMMARY, headers=cabeceras(socio))).status_code == 401


async def test_la_cubeta_portal_read_cuenta_las_dos_rutas_y_da_429(
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (3, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(SUMMARY, headers=cab)).status_code == 200
    assert (await app_http.get(WOD, headers=cab)).status_code == 200
    assert (await app_http.get(SUMMARY, headers=cab)).status_code == 200
    r = await app_http.get(WOD, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    # la cubeta es por usuario: el otro socio no se ve afectado
    assert (await app_http.get(SUMMARY, headers=cabeceras(dos_socios.b.usuario))).status_code == 200


async def test_un_parametro_member_id_del_cliente_se_ignora(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(
        SUMMARY,
        params={"member_id": str(dos_socios.b.member_id)},
        headers={**cabeceras(dos_socios.a.usuario), "X-Member-Id": str(dos_socios.b.member_id)},
    )
    assert r.status_code == 200 and r.json()["first_name"] == "Ana"


async def test_get_wods_today_sigue_cerrado_al_socio(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get("/api/v1/wods/today", headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 403


async def test_los_errores_401_y_429_tambien_salen_no_store(
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    sin_sesion = await app_http.get(SUMMARY)
    assert sin_sesion.status_code == 401
    assert sin_sesion.headers.get("cache-control") == "no-store"
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(SUMMARY, headers=cab)).status_code == 200
    limitada = await app_http.get(SUMMARY, headers=cab)
    assert limitada.status_code == 429
    assert limitada.headers.get("cache-control") == "no-store"
