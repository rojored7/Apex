"""Anti IDOR del portal (S10-B1, US-186 CA, M-1; hallazgo IDOR de `sprint-10-seguridad-diseno`).

Dos socios, A y B, con cuenta. Parametrizada sobre `ME_ROUTES`: con el token de A, ninguna respuesta
de ninguna ruta `/me` contiene ids, nombres, plan ni importes de B; un cliente que manda
`member_id` (consulta, cabecera o cuerpo) nunca cambia de socio; y todo id de recurso de B pedido
con el token de A da 404 sin delatar que existe (cada slice suma sus rutas con id a `IDS_DE_B`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from uuid import UUID

import pytest
from httpx import AsyncClient

from tests.architecture.test_me_routes_owner_only import ME_ROUTES
from tests.conftest import Cabeceras
from tests.portal.conftest import DosSocios, Socio

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTAS_GET = sorted(ruta for metodo, ruta in ME_ROUTES if metodo == "GET")
RUTAS_CON_ID = [ruta for ruta in RUTAS_GET if "{" in ruta]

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
