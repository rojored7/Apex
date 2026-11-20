"""`GET /me/payments` y `GET /me/payments/{id}/receipt.pdf` (S10-B2, US-188; S10-D13, S10-D30;
M-4, M-9). Rojo B2.

Solo rol `member`; admin y coach 403; sin token 401; `no-store`; la lista sin `void_reason` ni
`registered_by*` ni ids de socio o membresía; el anulado propio sale con `voided = true`; su recibo
y el de un pago ajeno dan 404 `payment_not_found`; cubetas `portal-read` (lista),
`portal-receipt` (por minuto) y `portal-receipt-day` (por día) del recibo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.payments import make_payment
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

LISTA = "/api/v1/me/payments"
CAMPOS = {"id", "paid_at", "amount_cop", "method", "reference", "voided", "plan_name"}


def recibo(payment_id: UUID) -> str:
    return f"{LISTA}/{payment_id}/receipt.pdf"


async def _id_pago(session: AsyncSession, member_id: UUID) -> UUID:
    fila = await session.execute(
        text("SELECT id FROM payments.payments WHERE member_id = :m"), {"m": member_id}
    )
    return fila.scalar_one()


async def _anulado_de_a(session: AsyncSession, dos: DosSocios) -> UUID:
    from sqlalchemy import select

    from app.modules.memberships.models import Membership

    membresia = (
        await session.scalars(select(Membership).where(Membership.member_id == dos.a.member_id))
    ).one()
    pago = await make_payment(
        session,
        membresia,
        amount=5_000,
        voided=True,
        void_reason="Motivo interno",
        paid_at=datetime(2026, 10, 2, tzinfo=UTC),
    )
    return pago.id


async def test_la_lista_trae_solo_lo_propio_con_la_forma_exacta(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(LISTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == {"items", "total", "limit", "offset"}
    assert cuerpo["total"] == 1 and (cuerpo["limit"], cuerpo["offset"]) == (25, 0)
    assert set(cuerpo["items"][0]) == CAMPOS
    assert cuerpo["items"][0]["amount_cop"] == 111_000
    assert cuerpo["items"][0]["plan_name"] == "Plan Ana"
    assert cuerpo["items"][0]["voided"] is False
    assert r.headers["cache-control"] == "no-store"


async def test_el_anulado_propio_sale_marcado_sin_motivo_ni_registrador(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    anulado = await _anulado_de_a(session, dos_socios)
    r = await app_http.get(LISTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200
    por_id = {f["id"]: f for f in r.json()["items"]}
    assert por_id[str(anulado)]["voided"] is True
    for prohibido in (
        "void_reason",
        "registered_by",
        "registered_by_name",
        "voided_by",
        "member_id",
    ):
        assert prohibido not in r.text
    assert "Motivo interno" not in r.text


async def test_year_y_paginacion_se_validan(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    ok = await app_http.get(LISTA, params={"year": 2026, "limit": 1, "offset": 0}, headers=cab)
    assert ok.status_code == 200 and ok.json()["total"] == 1
    assert (await app_http.get(LISTA, params={"year": 2025}, headers=cab)).json()["items"] == []
    for malo in ({"year": 0}, {"year": "x"}, {"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert (await app_http.get(LISTA, params=malo, headers=cab)).status_code == 422, malo


async def test_el_recibo_propio_baja_en_pdf(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    pago = await _id_pago(session, dos_socios.a.member_id)
    r = await app_http.get(recibo(pago), headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content.startswith(b"%PDF-")


async def test_el_recibo_ajeno_anulado_o_inexistente_da_404_payment_not_found(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    ajeno = await _id_pago(session, dos_socios.b.member_id)
    anulado = await _anulado_de_a(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    for pago in (ajeno, anulado, uuid4()):
        r = await app_http.get(recibo(pago), headers=cab)
        assert r.status_code == 404, pago
        assert r.json()["error"]["code"] == "payment_not_found", pago
    filas = await session.execute(
        text("SELECT count(*) FROM audit.audit_log WHERE action='download'")
    )
    assert filas.scalar_one() == 0


async def test_admin_y_coach_403_y_sin_token_401(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    rutas = (LISTA, recibo(uuid4()))
    for rol in ("admin", "coach"):
        usuario = await usuario_real(rol)
        for ruta in rutas:
            assert (await app_http.get(ruta, headers=cabeceras(usuario))).status_code == 403
    for ruta in rutas:
        assert (await app_http.get(ruta)).status_code == 401


async def test_la_lista_consume_portal_read(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (2, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(LISTA, headers=cab)).status_code == 200
    assert (await app_http.get(LISTA, headers=cab)).status_code == 200
    r = await app_http.get(LISTA, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


@pytest.mark.parametrize("cubeta", ["portal-receipt", "portal-receipt-day"])
async def test_el_recibo_consume_las_cubetas_por_minuto_y_por_dia(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (2, 60)}
    pago = await _id_pago(session, dos_socios.a.member_id)
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(recibo(pago), headers=cab)).status_code == 200
    assert (await app_http.get(recibo(pago), headers=cab)).status_code == 200
    r = await app_http.get(recibo(pago), headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.headers.get("cache-control") == "no-store"
    # la cubeta es por usuario
    otro = await _id_pago(session, dos_socios.b.member_id)
    assert (
        await app_http.get(recibo(otro), headers=cabeceras(dos_socios.b.usuario))
    ).status_code == 200


async def test_el_recibo_limitado_no_deja_fila_download(
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-receipt": (1, 60)}
    pago = await _id_pago(session, dos_socios.a.member_id)
    cab = cabeceras(dos_socios.a.usuario)
    await app_http.get(recibo(pago), headers=cab)
    await app_http.get(recibo(pago), headers=cab)
    n = await session.execute(text("SELECT count(*) FROM audit.audit_log WHERE action='download'"))
    assert n.scalar_one() == 1
