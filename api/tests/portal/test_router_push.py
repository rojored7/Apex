"""`/me/push-public-key` y `/me/push-subscription` (S10-D2, US-194; S10-D36; M-6, L-2). Rojo D2.

- `GET /me/push-public-key`: solo `member`, `no-store`, `{public_key}`; 503 `push_unavailable` sin
  `VAPID_PUBLIC_KEY`; cubeta `portal-read`.
- `POST`: 201 `{created: true}` y 200 `{created: false}` si ya era igual; 409 `consent_required`,
  409 `push_endpoint_in_use` (otro socio, otras llaves); 422 con `field` (anfitrión, forma, llaves,
  claves de más); el cuerpo nunca trae `member_id`; cubetas `portal-write*`.
- `DELETE`: 204, baja lógica, 404 `push_subscription_not_found` (ajena o ya baja).
- Ni el `endpoint` ni las llaves aparecen en una respuesta, en los logs ni en la auditoría.
"""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Cabeceras
from tests.members._apoyo_push import AUTH, OTRAS, P256DH, auditoria, endpoint, filas, vivas
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

CLAVE = "/api/v1/me/push-public-key"
RUTA = "/api/v1/me/push-subscription"
PUBLICA = "B" + "x" * 86


def cuerpo(n: int | str = 1, p256dh: str = P256DH, auth: str = AUTH) -> dict[str, object]:
    return {"endpoint": endpoint(n), "keys": {"p256dh": p256dh, "auth": auth}}


async def con_consentimiento(session: AsyncSession, dos: DosSocios) -> None:
    from sqlalchemy import text

    await session.execute(
        text("UPDATE members.members SET data_consent_at = now() WHERE id = ANY(:ids)"),
        {"ids": [dos.a.member_id, dos.b.member_id]},
    )
    await session.commit()


# Llave pública ----------------------------------------------------------------------------------


async def test_la_llave_publica_se_entrega_con_no_store(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.settings = api_prueba.state.settings.model_copy(
        update={"VAPID_PUBLIC_KEY": PUBLICA}
    )
    r = await app_http.get(CLAVE, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200 and r.json() == {"public_key": PUBLICA}
    assert r.headers["cache-control"] == "no-store"


async def test_sin_llave_publica_503_push_unavailable(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.settings = api_prueba.state.settings.model_copy(
        update={"VAPID_PUBLIC_KEY": None}
    )
    r = await app_http.get(CLAVE, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 503 and r.json()["error"]["code"] == "push_unavailable"


async def test_la_llave_publica_consume_portal_read(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.settings = api_prueba.state.settings.model_copy(
        update={"VAPID_PUBLIC_KEY": PUBLICA}
    )
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(CLAVE, headers=cab)).status_code == 200
    r = await app_http.get(CLAVE, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


@pytest.mark.parametrize(("metodo", "ruta"), [("GET", CLAVE), ("POST", RUTA), ("DELETE", RUTA)])
async def test_roles_distintos_de_member_y_sin_token(
    metodo: str,
    ruta: str,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    usuario_real: object,
) -> None:
    from tests.conftest import CrearUsuario

    assert isinstance(usuario_real, object)
    crear: CrearUsuario = usuario_real  # type: ignore[assignment]
    cuerpo_ = {"endpoint": endpoint(1)} if metodo == "DELETE" else cuerpo()
    sin_token = await app_http.request(metodo, ruta, json=cuerpo_ if metodo != "GET" else None)
    assert sin_token.status_code == 401
    for rol in ("admin", "coach"):
        usuario = await crear(rol)
        r = await app_http.request(
            metodo, ruta, json=cuerpo_ if metodo != "GET" else None, headers=cabeceras(usuario)
        )
        assert r.status_code == 403, (rol, r.text)


# Alta -------------------------------------------------------------------------------------------


async def test_alta_201_y_repetida_200_sin_eco_de_secretos(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    r = await app_http.post(RUTA, json=cuerpo(), headers={**cab, "User-Agent": "Prueba/1.0"})
    assert r.status_code == 201 and r.json() == {"created": True}
    assert r.headers["cache-control"] == "no-store"
    otra = await app_http.post(RUTA, json=cuerpo(), headers=cab)
    assert otra.status_code == 200 and otra.json() == {"created": False}
    for texto in (r.text, otra.text):
        assert endpoint(1) not in texto and P256DH not in texto and AUTH not in texto
    [viva] = await vivas(session, dos_socios.a.member_id)
    assert viva["user_agent"] == "Prueba/1.0" and viva["created_by"] == dos_socios.a.usuario.id


async def test_sin_autorizacion_de_datos_409(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    r = await app_http.post(RUTA, json=cuerpo(), headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 409 and r.json()["error"]["code"] == "consent_required"
    assert await filas(session) == []


async def test_otro_socio_con_llaves_distintas_409_y_la_de_a_sigue_viva(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    assert (
        await app_http.post(RUTA, json=cuerpo(), headers=cabeceras(dos_socios.a.usuario))
    ).status_code == 201
    r = await app_http.post(
        RUTA, json=cuerpo(p256dh=OTRAS[0], auth=OTRAS[1]), headers=cabeceras(dos_socios.b.usuario)
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "push_endpoint_in_use"
    assert "existing_id" not in r.text and str(dos_socios.a.member_id) not in r.text
    assert len(await vivas(session, dos_socios.a.member_id)) == 1
    assert await vivas(session, dos_socios.b.member_id) == []


@pytest.mark.parametrize(
    ("cuerpo_", "campo"),
    [
        (
            {"endpoint": "https://evil.example/x", "keys": {"p256dh": P256DH, "auth": AUTH}},
            "endpoint",
        ),
        (
            {"endpoint": "https://fcm.googleapis.com@x/", "keys": {"p256dh": P256DH, "auth": AUTH}},
            "endpoint",
        ),
        ({"endpoint": endpoint(1), "keys": {"p256dh": "corta", "auth": AUTH}}, "p256dh"),
        ({"endpoint": endpoint(1), "keys": {"p256dh": P256DH, "auth": "!" * 22}}, "auth"),
        ({"endpoint": endpoint(1), "keys": {"p256dh": P256DH}}, "auth"),
        ({"endpoint": endpoint(1)}, "keys"),
        (
            {"endpoint": endpoint(1), "keys": {"p256dh": P256DH, "auth": AUTH}, "member_id": "x"},
            "member_id",
        ),
        (
            {"endpoint": endpoint(1), "keys": {"p256dh": P256DH, "auth": AUTH}, "extra": 1},
            "extra",
        ),
    ],
)
async def test_entradas_invalidas_422_con_field_y_sin_repetir_el_valor(
    cuerpo_: dict[str, object],
    campo: str,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    await con_consentimiento(session, dos_socios)
    r = await app_http.post(RUTA, json=cuerpo_, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["field"].split(".")[-1] == campo
    assert "evil.example" not in r.text and P256DH not in r.text and AUTH not in r.text
    assert await filas(session) == []


async def test_un_member_id_en_la_cabecera_no_cambia_de_socio(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    r = await app_http.post(
        RUTA,
        json=cuerpo(),
        headers={**cabeceras(dos_socios.a.usuario), "X-Member-Id": str(dos_socios.b.member_id)},
    )
    assert r.status_code == 201
    assert len(await vivas(session, dos_socios.a.member_id)) == 1
    assert await vivas(session, dos_socios.b.member_id) == []


@pytest.mark.parametrize("cubeta", ["portal-write", "portal-write-day"])
async def test_el_alta_y_la_baja_consumen_las_cubetas_de_escritura(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    await con_consentimiento(session, dos_socios)
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (2, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.post(RUTA, json=cuerpo(1), headers=cab)).status_code == 201
    assert (
        await app_http.request("DELETE", RUTA, json={"endpoint": endpoint(1)}, headers=cab)
    ).status_code == 204
    r = await app_http.post(RUTA, json=cuerpo(2), headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


# Baja -------------------------------------------------------------------------------------------


async def test_baja_204_logica_y_repetida_404(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    await app_http.post(RUTA, json=cuerpo(), headers=cab)
    r = await app_http.request("DELETE", RUTA, json={"endpoint": endpoint(1)}, headers=cab)
    assert r.status_code == 204 and r.content == b""
    [fila] = await filas(session, dos_socios.a.member_id)
    assert fila["disabled_reason"] == "member" and fila["disabled_at"] is not None
    otra = await app_http.request("DELETE", RUTA, json={"endpoint": endpoint(1)}, headers=cab)
    assert otra.status_code == 404 and otra.json()["error"]["code"] == "push_subscription_not_found"


async def test_b_no_puede_dar_de_baja_la_de_a(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    await app_http.post(RUTA, json=cuerpo(), headers=cabeceras(dos_socios.a.usuario))
    r = await app_http.request(
        "DELETE", RUTA, json={"endpoint": endpoint(1)}, headers=cabeceras(dos_socios.b.usuario)
    )
    assert r.status_code == 404
    assert len(await vivas(session, dos_socios.a.member_id)) == 1


async def test_la_baja_rechaza_campos_de_mas(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.request(
        "DELETE",
        RUTA,
        json={"endpoint": endpoint(1), "member_id": str(dos_socios.b.member_id)},
        headers=cabeceras(dos_socios.a.usuario),
    )
    assert r.status_code == 422 and r.json()["error"]["field"] == "member_id"


# Secretos ---------------------------------------------------------------------------------------


async def test_el_endpoint_y_las_llaves_no_salen_en_logs_ni_en_la_auditoria(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await con_consentimiento(session, dos_socios)
    caplog.set_level(logging.DEBUG)
    cab = cabeceras(dos_socios.a.usuario)
    await app_http.post(RUTA, json=cuerpo(), headers=cab)
    await app_http.post(RUTA, json={**cuerpo(), "endpoint": "https://evil.example/zz"}, headers=cab)
    await app_http.request("DELETE", RUTA, json={"endpoint": endpoint(1)}, headers=cab)
    salida = capsys.readouterr()
    texto = (
        salida.out + salida.err + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    )
    for secreto in (endpoint(1), "suscripcion-1", P256DH, AUTH, "evil.example/zz"):
        assert secreto not in texto, secreto[:10]
    audit = str(await auditoria(session, dos_socios.a.member_id))
    for secreto in (endpoint(1), P256DH, AUTH):
        assert secreto not in audit


def test_secretstr_no_se_usa_para_la_publica() -> None:
    """La llave pública VAPID no es secreta: `Settings.VAPID_PUBLIC_KEY` es `str | None`."""
    from app.core.config import Settings

    anotacion = str(Settings.model_fields["VAPID_PUBLIC_KEY"].annotation)
    assert "SecretStr" not in anotacion and SecretStr is not None
