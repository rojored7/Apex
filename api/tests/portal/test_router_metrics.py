"""`GET` y `POST /me/metrics` (S10-B4, US-191 CA2 a CA4; S10-D31; M-9, L-6). Rojo B4.

Solo rol `member` (admin y coach 403, sin token 401), `no-store`. El alta acepta solo
`measured_on`, `weight_g` y `notes` (`height_cm`, `body_fat_pct` o `member_id` dan 422); sin
autorización de datos 409 `consent_required`; la segunda propia del día 409
`metric_exists_for_day`. La respuesta lleva `recorded_by_me` y ningún id de usuario. Cubetas:
`portal-reveal` y `portal-reveal-day` en la lectura, `portal-write` y `portal-write-day` en el alta.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto.keyring import configure_keyring
from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.athletes import make_metric
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/me/metrics"
CAMPOS = {"measured_on", "weight_g", "height_cm", "body_fat_pct", "notes", "recorded_by_me"}
HOY = "2026-10-20"


async def _consentir(session: AsyncSession, member_id: UUID) -> None:
    await session.execute(
        text("UPDATE members.members SET data_consent_at = now() WHERE id = :m"), {"m": member_id}
    )
    await session.commit()


def _cuerpo(**cambios: object) -> dict[str, object]:
    valores: dict[str, object] = {"measured_on": HOY, "weight_g": 61_800, "notes": "Sin cena"}
    valores.update(cambios)
    return {k: v for k, v in valores.items() if v is not None}


async def test_el_socio_da_de_alta_su_medida_y_la_lista_la_trae_con_recorded_by_me(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await _consentir(session, dos_socios.a.member_id)
    cab = cabeceras(dos_socios.a.usuario)

    r = await app_http.post(RUTA, json=_cuerpo(), headers=cab)

    assert r.status_code == 201, r.text
    assert r.json()["recorded_by_me"] is True
    assert r.headers["cache-control"] == "no-store"
    assert str(dos_socios.a.usuario.id) not in r.text
    lista = await app_http.get(RUTA, headers=cab)
    assert lista.status_code == 200, lista.text
    cuerpo = lista.json()
    assert set(cuerpo) == {"items", "total", "limit", "offset"} and cuerpo["total"] == 1
    (fila,) = cuerpo["items"]
    assert set(fila) == CAMPOS
    assert (fila["weight_g"], fila["notes"], fila["recorded_by_me"]) == (61_800, "Sin cena", True)
    assert fila["height_cm"] is None and fila["body_fat_pct"] is None
    assert lista.headers["cache-control"] == "no-store"
    assert 'recorded_by"' not in lista.text


async def test_la_medida_del_coach_sale_con_recorded_by_me_falso(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    usuario_real: CrearUsuario,
) -> None:
    coach = await usuario_real("coach")
    await make_metric(session, dos_socios.a.member_id, actor=coach.id, notes="Nota del coach")

    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))

    (fila,) = r.json()["items"]
    assert fila["recorded_by_me"] is False and fila["notes"] == "Nota del coach"
    assert str(coach.id) not in r.text


async def test_height_cm_body_fat_y_member_id_dan_422(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await _consentir(session, dos_socios.a.member_id)
    cab = cabeceras(dos_socios.a.usuario)
    for extra in (
        {"height_cm": 170},
        {"body_fat_pct": 20},
        {"member_id": str(dos_socios.b.member_id)},
    ):
        r = await app_http.post(RUTA, json=_cuerpo(**extra), headers=cab)
        assert r.status_code == 422, (extra, r.text)
    for malo in (
        _cuerpo(weight_g=5_000),
        _cuerpo(weight_g=None),
        _cuerpo(measured_on="2030-01-01"),
    ):
        assert (await app_http.post(RUTA, json=malo, headers=cab)).status_code == 422, malo
    assert (await app_http.get(RUTA, headers=cab)).json()["total"] == 0


async def test_sin_autorizacion_de_datos_409_consent_required(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.post(RUTA, json=_cuerpo(), headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 409 and r.json()["error"]["code"] == "consent_required"


async def test_la_segunda_propia_del_dia_409_y_la_del_coach_no_cuenta(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    usuario_real: CrearUsuario,
) -> None:
    await _consentir(session, dos_socios.a.member_id)
    coach = await usuario_real("coach")
    await make_metric(
        session, dos_socios.a.member_id, measured_on=date.fromisoformat(HOY), actor=coach.id
    )
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.post(RUTA, json=_cuerpo(), headers=cab)).status_code == 201
    r = await app_http.post(RUTA, json=_cuerpo(weight_g=62_000), headers=cab)
    assert r.status_code == 409 and r.json()["error"]["code"] == "metric_exists_for_day"


async def test_el_tope_de_la_pagina_es_50_y_valida_la_paginacion(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(RUTA, params={"limit": 50}, headers=cab)).status_code == 200
    for malo in ({"limit": 51}, {"limit": 0}, {"offset": -1}):
        assert (await app_http.get(RUTA, params=malo, headers=cab)).status_code == 422, malo


async def test_con_el_custodio_sellado_503_crypto_unavailable(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await make_metric(session, dos_socios.a.member_id)
    configure_keyring(None)
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 503 and r.json()["error"]["code"] == "crypto_unavailable"
    assert r.headers["retry-after"] == "30" and "62500" not in r.text


async def test_la_lectura_audita_una_vez_incluso_vacia(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200
    filas = (
        await session.execute(
            text(
                "SELECT after FROM audit.audit_log WHERE action = 'reveal' "
                "AND table_name = 'athletes.body_metrics' AND subject_member_id = :m"
            ),
            {"m": dos_socios.a.member_id},
        )
    ).all()
    assert len(filas) == 1 and filas[0][0]["count"] == 0


async def test_roles_distintos_de_member_y_sin_token(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    for rol in ("admin", "coach"):
        cab = cabeceras(await usuario_real(rol))
        assert (await app_http.get(RUTA, headers=cab)).status_code == 403
        assert (await app_http.post(RUTA, json=_cuerpo(), headers=cab)).status_code == 403
    assert (await app_http.get(RUTA)).status_code == 401
    assert (await app_http.post(RUTA, json=_cuerpo())).status_code == 401


@pytest.mark.parametrize("cubeta", ["portal-reveal", "portal-reveal-day"])
async def test_la_lectura_consume_las_cubetas_de_reveal(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (2, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(RUTA, headers=cab)).status_code == 200
    assert (await app_http.get(RUTA, headers=cab)).status_code == 200
    r = await app_http.get(RUTA, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.headers.get("cache-control") == "no-store"
    assert (await app_http.get(RUTA, headers=cabeceras(dos_socios.b.usuario))).status_code == 200


@pytest.mark.parametrize("cubeta", ["portal-write", "portal-write-day"])
async def test_el_alta_consume_las_cubetas_de_escritura(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    await _consentir(session, dos_socios.a.member_id)
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (2, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    for dia in ("2026-10-18", "2026-10-19"):
        r = await app_http.post(RUTA, json=_cuerpo(measured_on=dia), headers=cab)
        assert r.status_code == 201, r.text
    r = await app_http.post(RUTA, json=_cuerpo(), headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
