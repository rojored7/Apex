"""Anti IDOR del portal (S10-B1, US-186 CA, M-1; hallazgo IDOR de `sprint-10-seguridad-diseno`).

Dos socios, A y B, con cuenta. Parametrizada sobre `ME_ROUTES`: con el token de A, ninguna respuesta
de ninguna ruta `/me` contiene ids, nombres, plan ni importes de B; un cliente que manda
`member_id` (consulta, cabecera o cuerpo) nunca cambia de socio; y todo id de recurso de B pedido
con el token de A da 404 sin delatar que existe (cada slice suma sus rutas con id a `IDS_DE_B`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.architecture.test_me_routes_owner_only import ME_ROUTES
from tests.conftest import Cabeceras
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_benchmark, make_movement, make_wod
from tests.portal.conftest import DosSocios, Socio

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


@pytest.fixture(autouse=True)
def _llave_vapid(api_prueba: FastAPI) -> None:
    """`GET /me/push-public-key` da 503 sin llave: las pruebas genéricas la necesitan."""
    api_prueba.state.settings = api_prueba.state.settings.model_copy(
        update={"VAPID_PUBLIC_KEY": "B" + "x" * 86}
    )


RUTAS_GET = sorted(ruta for metodo, ruta in ME_ROUTES if metodo == "GET")
# Rutas con id de CATÁLOGO (no de un socio): un benchmark existe para todos; lo propio es la serie.
RUTAS_DE_CATALOGO = {"/api/v1/me/benchmarks/{benchmark_id}"}
RUTAS_CON_ID = [ruta for ruta in RUTAS_GET if "{" in ruta and ruta not in RUTAS_DE_CATALOGO]

# Cada slice con rutas que llevan id suma aquí cómo sacar el id ajeno de B (p. ej. el recibo).
IDS_DE_B: dict[str, Callable[[Socio], UUID]] = {
    "/api/v1/me/payments/{payment_id}/receipt.pdf": lambda socio: socio.pago_id,
}


def _huellas(socio: Socio) -> list[str]:
    return [
        str(socio.member_id),
        str(socio.usuario.id),
        socio.nombre,
        socio.plan,
        str(socio.importe),
    ]


@pytest.mark.parametrize("ruta", [r for r in RUTAS_GET if "{" not in r])
async def test_ninguna_respuesta_de_a_contiene_datos_de_b(
    ruta: str, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(ruta, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    for huella in _huellas(dos_socios.b):
        assert huella not in r.text, (ruta, huella)


@pytest.mark.parametrize("ruta", [r for r in RUTAS_GET if "{" not in r])
async def test_un_member_id_del_cliente_nunca_cambia_de_socio(
    ruta: str, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    ajeno = str(dos_socios.b.member_id)
    base = await app_http.get(ruta, headers=cabeceras(dos_socios.a.usuario))
    con_intento = await app_http.get(
        ruta,
        params={"member_id": ajeno, "memberId": ajeno, "user_id": str(dos_socios.b.usuario.id)},
        headers={
            **cabeceras(dos_socios.a.usuario),
            "X-Member-Id": ajeno,
            "X-User-Id": str(dos_socios.b.usuario.id),
        },
    )
    assert con_intento.status_code == 200 and con_intento.json() == base.json(), ruta


async def test_un_id_de_b_pedido_por_a_da_404(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    """Hoy ninguna ruta `/me` lleva id (B2 suma el recibo, B3 el benchmark): la prueba exige que
    cada ruta con id registre en `IDS_DE_B` cómo sacar el de B, y la ejerce."""
    assert set(RUTAS_CON_ID) <= set(IDS_DE_B), "ruta con id sin registrar en IDS_DE_B"
    for ruta in RUTAS_CON_ID:
        ajeno = IDS_DE_B[ruta](dos_socios.b)
        r = await app_http.get(
            re.sub(r"\{[^}]+\}", str(ajeno), ruta), headers=cabeceras(dos_socios.a.usuario)
        )
        assert r.status_code == 404, ruta


async def test_el_resumen_de_cada_socio_es_el_suyo(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    a = await app_http.get("/api/v1/me/summary", headers=cabeceras(dos_socios.a.usuario))
    b = await app_http.get("/api/v1/me/summary", headers=cabeceras(dos_socios.b.usuario))
    assert (a.json()["first_name"], b.json()["first_name"]) == ("Ana", "Beto")
    assert a.json()["my_result"] is None and b.json()["my_result"]["seconds"] == 555


async def test_el_token_de_un_socio_con_otro_member_id_en_el_claim_no_cambia_de_socio(
    app_http: AsyncClient, dos_socios: DosSocios, reloj: object
) -> None:
    """El `member_id` sale de la base (`Principal`), nunca del claim del token."""
    from app.core.security import create_access_token

    falso = create_access_token(
        dos_socios.a.usuario.id,
        "member",
        dos_socios.b.member_id,
        reloj,  # type: ignore[arg-type]
    )
    r = await app_http.get("/api/v1/me/summary", headers={"Authorization": f"Bearer {falso}"})
    assert r.status_code == 200 and r.json()["first_name"] == "Ana"


async def test_la_serie_de_un_benchmark_de_b_pedida_por_a_no_trae_marcas_de_b(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """El benchmark es del catálogo (200), pero la serie sale de la sesión: A no ve las de B."""
    coach = (await make_user(session, role="coach")).id
    mov = await make_movement(session, coach, name=f"Mov {uuid4().hex[:6]}", unit="kg")
    fran = await make_benchmark(session, coach, "Fran IDOR", "time")
    wod = await make_wod(
        session, coach, [mov.id], date="2026-10-20", title="Fran IDOR", benchmark_id=str(fran.id)
    )
    await make_result(session, coach, wod.id, dos_socios.b.member_id, seconds=432)
    ruta = f"/api/v1/me/benchmarks/{fran.id}"
    de_b = await app_http.get(ruta, headers=cabeceras(dos_socios.b.usuario))
    assert [a["seconds"] for a in de_b.json()["attempts"]] == [432]
    de_a = await app_http.get(ruta, headers=cabeceras(dos_socios.a.usuario))
    assert de_a.status_code == 200 and de_a.json()["attempts"] == []
    # sin el `benchmark_id`: un UUID aleatorio puede contener «432» (falla intermitente de V6)
    assert "432" not in de_a.text.replace(str(fran.id), "")
    lista = await app_http.get("/api/v1/me/benchmarks", headers=cabeceras(dos_socios.a.usuario))
    assert lista.json()["items"] == []


async def test_las_medidas_de_b_no_aparecen_en_la_lista_de_a(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """S10-B4: `GET /me/metrics` trae solo las del socio de la sesión; las de B (marca
    reconocible, peso y notas) no salen y el conteo de A no las suma."""
    from tests.factories.athletes import make_metric

    await make_metric(session, dos_socios.b.member_id, weight_g=99_123, notes="Notas de Beto")
    r = await app_http.get("/api/v1/me/metrics", headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200 and r.json()["total"] == 0
    assert "99123" not in r.text and "Beto" not in r.text


async def test_los_resultados_de_b_no_aparecen_en_la_lista_de_a_y_su_envio_es_de_a(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """S10-C1: `GET /me/results` trae solo lo del socio de la sesión (la marca 555 de B no sale) y
    un `POST /me/results` con el `member_id` de B en el cuerpo o la cabecera se rechaza (422) o se
    ignora: el envío queda siempre a nombre de A."""
    from sqlalchemy import select

    from app.modules.results.models import WodResult

    cab = cabeceras(dos_socios.a.usuario)
    lista = await app_http.get("/api/v1/me/results", headers=cab)
    assert lista.status_code == 200 and lista.json()["total"] == 0 and "555" not in lista.text
    ajeno = {"wod_id": str(dos_socios.wod_id), "level": "rx", "seconds": 200}
    con_socio = await app_http.post(
        "/api/v1/me/results",
        json={**ajeno, "member_id": str(dos_socios.b.member_id)},
        headers=cab,
    )
    assert con_socio.status_code == 422
    con_cabecera = await app_http.post(
        "/api/v1/me/results",
        json=ajeno,
        headers={**cab, "X-Member-Id": str(dos_socios.b.member_id)},
    )
    assert con_cabecera.status_code == 201
    filas = (await session.scalars(select(WodResult).where(WodResult.seconds == 200))).all()
    assert [f.member_id for f in filas] == [dos_socios.a.member_id]


async def test_el_cambio_de_mis_datos_con_el_member_id_de_b_se_rechaza_y_b_no_cambia(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """S10-D1: `PATCH /me` con `member_id` de B en el cuerpo da 422 y los datos de B no cambian;
    con el id solo en la cabecera se ignora y el cambio es de A."""
    from tests.members._apoyo import fila_socio

    antes = await fila_socio(session, dos_socios.b.member_id)
    cab = cabeceras(dos_socios.a.usuario)
    en_cuerpo = await app_http.patch(
        "/api/v1/me",
        json={"phone": "3105550000", "member_id": str(dos_socios.b.member_id)},
        headers=cab,
    )
    assert en_cuerpo.status_code == 422 and en_cuerpo.json()["error"]["field"] == "member_id"
    en_cabecera = await app_http.patch(
        "/api/v1/me",
        json={"phone": "3105550000"},
        headers={**cab, "X-Member-Id": str(dos_socios.b.member_id)},
    )
    assert en_cabecera.status_code == 204
    assert await fila_socio(session, dos_socios.b.member_id) == antes


async def test_la_suscripcion_push_de_a_no_se_da_de_baja_ni_se_pisa_desde_b(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """S10-D2 (US-194; L-2): B no da de baja la suscripción de A (404), no la pisa con llaves
    distintas (409 sin tocarla) y un `member_id` en el cuerpo o la baja se rechaza (422)."""
    from sqlalchemy import text

    from tests.members._apoyo_push import OTRAS, endpoint, vivas

    await session.execute(
        text("UPDATE members.members SET data_consent_at = now() WHERE id = ANY(:ids)"),
        {"ids": [dos_socios.a.member_id, dos_socios.b.member_id]},
    )
    await session.commit()
    ruta = "/api/v1/me/push-subscription"
    llaves = {"p256dh": "B" + "p" * 86, "auth": "a" * 22}
    cab_a, cab_b = cabeceras(dos_socios.a.usuario), cabeceras(dos_socios.b.usuario)
    assert (
        await app_http.post(ruta, json={"endpoint": endpoint(9), "keys": llaves}, headers=cab_a)
    ).status_code == 201
    baja = await app_http.request("DELETE", ruta, json={"endpoint": endpoint(9)}, headers=cab_b)
    assert baja.status_code == 404
    pisa = await app_http.post(
        ruta,
        json={"endpoint": endpoint(9), "keys": {"p256dh": OTRAS[0], "auth": OTRAS[1]}},
        headers=cab_b,
    )
    assert pisa.status_code == 409 and str(dos_socios.a.member_id) not in pisa.text
    con_socio = await app_http.request(
        "DELETE",
        ruta,
        json={"endpoint": endpoint(9), "member_id": str(dos_socios.a.member_id)},
        headers=cab_b,
    )
    assert con_socio.status_code == 422
    assert len(await vivas(session, dos_socios.a.member_id)) == 1
    assert await vivas(session, dos_socios.b.member_id) == []


async def test_los_canales_y_avisos_de_b_no_aparecen_ni_cambian_desde_a(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    """S10-D3: `GET /me/notifications` trae solo los `sent` de A (el cuerpo de B no sale),
    `PATCH /me/channels` con el `member_id` de B en el cuerpo da 422 y con él en la cabecera cambia
    solo a A: las preferencias de B no se tocan."""
    from sqlalchemy import text

    from tests.factories.notifications import make_notification, make_rule, make_template

    regla = await make_rule(session, await make_template(session), channel="email")
    await make_notification(
        session, regla, member_id=dos_socios.b.member_id, status="sent", rendered_body="Cuerpo de B"
    )
    await session.execute(
        text("UPDATE members.members SET data_consent_at = now() WHERE id = ANY(:ids)"),
        {"ids": [dos_socios.a.member_id, dos_socios.b.member_id]},
    )
    await session.commit()
    cab = cabeceras(dos_socios.a.usuario)
    lista = await app_http.get("/api/v1/me/notifications", headers=cab)
    assert (
        lista.status_code == 200 and lista.json()["total"] == 0 and "Cuerpo de B" not in lista.text
    )
    ajeno = str(dos_socios.b.member_id)
    en_cuerpo = await app_http.patch(
        "/api/v1/me/channels",
        json={"channel": "email", "active": True, "member_id": ajeno},
        headers=cab,
    )
    assert en_cuerpo.status_code == 422
    en_cabecera = await app_http.patch(
        "/api/v1/me/channels",
        json={"channel": "email", "active": True},
        headers={**cab, "X-Member-Id": ajeno},
    )
    assert en_cabecera.status_code == 200
    filas = (
        await session.execute(
            text("SELECT member_id FROM members.member_channel_preferences WHERE channel = 'email'")
        )
    ).all()
    assert [f.member_id for f in filas] == [dos_socios.a.member_id]
