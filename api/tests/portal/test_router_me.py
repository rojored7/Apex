"""`GET` y `PATCH /me` (S10-D1, US-192; Q24; M-2, M-3, M-9). Rojo D1.

- `GET`: solo rol `member` (admin y coach 403, sin token 401), `no-store`; forma exacta;
  el documento viene enmascarado y el completo no aparece en el cuerpo; ninguna fila `decrypt` con
  propósito `reveal` de `member.document`; una fila `reveal` con los campos; cubetas
  `portal-reveal` y `portal-reveal-day`.
- `PATCH`: 204 sin cuerpo y sin releer (cero `reveal`); `phone`, `email` y `emergency_contact`
  recifran y reindexan; cualquier otro campo (`document`, nombres, `sex`, `birth_date`,
  `member_id`, `data_consent`) da 422 con su `field` y no cambia nada; teléfono corto 422; cubetas
  `portal-write` y `portal-write-day`.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import bus
from tests.conftest import Cabeceras, CrearUsuario, UsuarioPrueba
from tests.factories.members import KNOWN, make_member
from tests.members._apoyo import auditoria_del_socio, fila_socio, operaciones
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/me"
CAMPOS = {
    "first_name",
    "last_name",
    "sex",
    "document_type",
    "document",
    "birth_date",
    "phone",
    "email",
    "emergency_contact",
    "member_since",
    "data_consent_at",
}
PROHIBIDOS = [
    ("document", "9998887776"),
    ("document_type", "CE"),
    ("first_name", "Otra"),
    ("last_name", "Persona"),
    ("sex", "x"),
    ("birth_date", "2000-01-01"),
    ("member_id", "00000000-0000-0000-0000-000000000009"),
    ("data_consent", True),
]


@pytest.fixture
async def socio(session: AsyncSession, usuario_real: CrearUsuario) -> tuple[UsuarioPrueba, object]:
    miembro = await make_member(session)
    return await usuario_real("member", member_id=miembro.id), miembro.id


async def test_get_trae_la_forma_exacta_con_el_documento_enmascarado(
    app_http: AsyncClient, cabeceras: Cabeceras, socio: tuple[UsuarioPrueba, object]
) -> None:
    usuario, _ = socio
    r = await app_http.get(RUTA, headers=cabeceras(usuario))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    cuerpo = r.json()
    assert set(cuerpo) == CAMPOS
    assert cuerpo["document"] != KNOWN["document"] and cuerpo["document"].endswith("2046")
    assert KNOWN["document"] not in r.text
    assert cuerpo["phone"] == KNOWN["phone"] and cuerpo["email"] == KNOWN["email"]
    assert cuerpo["birth_date"] == "1991-07-23"
    assert cuerpo["emergency_contact"]["name"] == "Rosa"
    assert "member_id" not in r.text and "id" not in cuerpo


async def test_get_no_descifra_el_documento_para_reveal_y_audita_una_vez(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    socio: tuple[UsuarioPrueba, object],
    session: AsyncSession,
) -> None:
    usuario, member_id = socio
    assert (await app_http.get(RUTA, headers=cabeceras(usuario))).status_code == 200
    filas = await operaciones(session, record_id=member_id, verb="decrypt")
    assert [f["purpose"] for f in filas if f["data_class"] == "member.document"] == ["mask"]
    assert not [
        f for f in filas if f["data_class"] == "member.document" and f["purpose"] == "reveal"
    ]
    reveal = await auditoria_del_socio(session, member_id, "reveal")  # type: ignore[arg-type]
    assert len(reveal) == 1 and reveal[0]["after"]["fields"] == [
        "birth_date",
        "email",
        "emergency_contact",
        "phone",
    ]
    assert KNOWN["document"] not in str(reveal[0]["after"])


async def test_roles_distintos_de_member_y_sin_token(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    for rol in ("admin", "coach"):
        cab = cabeceras(await usuario_real(rol))
        assert (await app_http.get(RUTA, headers=cab)).status_code == 403
        assert (
            await app_http.patch(RUTA, json={"phone": "3105550000"}, headers=cab)
        ).status_code == 403
    assert (await app_http.get(RUTA)).status_code == 401
    assert (await app_http.patch(RUTA, json={"phone": "3105550000"})).status_code == 401


async def test_patch_204_recifra_reindexa_y_no_relee(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    socio: tuple[UsuarioPrueba, object],
    session: AsyncSession,
) -> None:
    usuario, member_id = socio
    antes = await fila_socio(session, member_id)  # type: ignore[arg-type]
    r = await app_http.patch(
        RUTA,
        json={
            "phone": "+57 310 555 0000",
            "email": "Nuevo@Correo.co",
            "emergency_contact": {"name": "Pedro", "phone": "3105550111"},
        },
        headers=cabeceras(usuario),
    )
    assert r.status_code == 204 and r.content == b""
    despues = await fila_socio(session, member_id)  # type: ignore[arg-type]
    assert despues["phone_idx"] == bus.blind_index("member.phone", "3105550000")
    assert despues["email_idx"] == bus.blind_index("member.email", "nuevo@correo.co")
    for col in ("phone", "email", "emergency_contact"):
        assert despues[col] != antes[col], col
    assert despues["document"] == antes["document"]
    assert await auditoria_del_socio(session, member_id, "reveal") == []  # type: ignore[arg-type]
    filas = await operaciones(session, record_id=member_id, verb="decrypt")  # type: ignore[arg-type]
    assert [f for f in filas if f["purpose"] == "reveal"] == []
    leido = await app_http.get(RUTA, headers=cabeceras(usuario))
    assert leido.json()["phone"] == "+57 310 555 0000"


@pytest.mark.parametrize(("campo", "valor"), PROHIBIDOS)
async def test_patch_con_un_campo_prohibido_da_422_con_su_field_y_no_cambia_nada(
    campo: str,
    valor: object,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    socio: tuple[UsuarioPrueba, object],
    session: AsyncSession,
) -> None:
    usuario, member_id = socio
    antes = await fila_socio(session, member_id)  # type: ignore[arg-type]
    r = await app_http.patch(
        RUTA, json={"phone": "3105550000", campo: valor}, headers=cabeceras(usuario)
    )
    assert r.status_code == 422 and r.json()["error"]["field"] == campo, r.text
    assert await fila_socio(session, member_id) == antes  # type: ignore[arg-type]


async def test_patch_con_telefono_corto_da_422(
    app_http: AsyncClient, cabeceras: Cabeceras, socio: tuple[UsuarioPrueba, object]
) -> None:
    usuario, _ = socio
    r = await app_http.patch(RUTA, json={"phone": "12345"}, headers=cabeceras(usuario))
    assert r.status_code == 422 and r.json()["error"]["field"] == "phone"


async def test_patch_no_toca_al_otro_socio(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    antes = await fila_socio(session, dos_socios.b.member_id)
    r = await app_http.patch(
        RUTA,
        json={"phone": "3105550000"},
        headers={**cabeceras(dos_socios.a.usuario), "X-Member-Id": str(dos_socios.b.member_id)},
    )
    assert r.status_code == 204
    assert await fila_socio(session, dos_socios.b.member_id) == antes
    assert (await fila_socio(session, dos_socios.a.member_id))["phone_idx"] == bus.blind_index(
        "member.phone", "3105550000"
    )


@pytest.mark.parametrize("cubeta", ["portal-reveal", "portal-reveal-day"])
async def test_get_consume_las_cubetas_de_reveal(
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


@pytest.mark.parametrize("cubeta", ["portal-write", "portal-write-day"])
async def test_patch_consume_las_cubetas_de_escritura(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (2, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    for numero in ("3105550001", "3105550002"):
        assert (await app_http.patch(RUTA, json={"phone": numero}, headers=cab)).status_code == 204
    r = await app_http.patch(RUTA, json={"phone": "3105550003"}, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
