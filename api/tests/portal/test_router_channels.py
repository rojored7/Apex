"""`GET` y `PATCH /me/channels` (S10-D3, US-193; S10-D37; S10-P14). Rojo D3.

- `GET`: `{channels: [{channel, active, effective}], has_consent}` en orden `email`,
  `whatsapp_link` y, solo con una suscripción viva, `push`; `active` es la preferencia con su valor
  por defecto (correo y push apagados, WhatsApp encendido) y `effective` lo que de verdad rige.
- `PATCH {channel, active}` (cuerpo cerrado): 200 con la misma salida; un canal fuera de la lista
  (`sms`, `telegram`) o un campo de más (`member_id`) da 422; activar `email` o `push` sin
  autorización de datos da 409 `consent_required`; desactivar sí se puede. Queda auditado con el
  socio como sujeto.
- Solo `member` (admin y coach 403, sin token 401); cubetas `portal-read` y `portal-write*`.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Cabeceras, CrearUsuario
from tests.members._apoyo_push import AUTH, P256DH, endpoint
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/me/channels"


async def con_consentimiento(session: AsyncSession, dos: DosSocios) -> None:
    await session.execute(
        text("UPDATE members.members SET data_consent_at = now() WHERE id = ANY(:ids)"),
        {"ids": [dos.a.member_id, dos.b.member_id]},
    )
    await session.commit()


def por_canal(cuerpo: dict[str, object]) -> dict[str, dict[str, bool]]:
    canales = cuerpo["channels"]
    assert isinstance(canales, list)
    return {c["channel"]: {"active": c["active"], "effective": c["effective"]} for c in canales}


# Lectura ----------------------------------------------------------------------------------------


async def test_get_sin_autorizacion_muestra_los_valores_por_defecto_y_nada_efectivo(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    cuerpo = r.json()
    assert cuerpo["has_consent"] is False
    assert [c["channel"] for c in cuerpo["channels"]] == ["email", "whatsapp_link"]
    assert por_canal(cuerpo) == {
        "email": {"active": False, "effective": False},
        "whatsapp_link": {"active": True, "effective": False},
    }


async def test_get_con_autorizacion_whatsapp_es_efectivo_y_el_correo_no(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.json()["has_consent"] is True
    assert por_canal(r.json()) == {
        "email": {"active": False, "effective": False},
        "whatsapp_link": {"active": True, "effective": True},
    }


async def test_get_lista_push_solo_con_una_suscripcion_viva(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    cuerpo_push = {"endpoint": endpoint(1), "keys": {"p256dh": P256DH, "auth": AUTH}}
    assert (
        await app_http.post("/api/v1/me/push-subscription", json=cuerpo_push, headers=cab)
    ).status_code == 201
    r = await app_http.get(RUTA, headers=cab)
    assert [c["channel"] for c in r.json()["channels"]] == ["email", "push", "whatsapp_link"]
    assert por_canal(r.json())["push"] == {"active": False, "effective": False}
    activado = await app_http.patch(RUTA, json={"channel": "push", "active": True}, headers=cab)
    assert activado.status_code == 200
    assert por_canal(activado.json())["push"] == {"active": True, "effective": True}
    baja = await app_http.request(
        "DELETE", "/api/v1/me/push-subscription", json={"endpoint": endpoint(1)}, headers=cab
    )
    assert baja.status_code == 204
    despues = await app_http.get(RUTA, headers=cab)
    assert "push" not in por_canal(despues.json())


# Cambio -----------------------------------------------------------------------------------------


async def test_patch_activa_el_correo_y_la_lectura_lo_refleja(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    r = await app_http.patch(RUTA, json={"channel": "email", "active": True}, headers=cab)
    assert r.status_code == 200, r.text
    assert por_canal(r.json())["email"] == {"active": True, "effective": True}
    assert por_canal((await app_http.get(RUTA, headers=cab)).json())["email"]["active"] is True
    b = await app_http.get(RUTA, headers=cabeceras(dos_socios.b.usuario))
    assert por_canal(b.json())["email"]["active"] is False


async def test_patch_desactiva_whatsapp_y_deja_su_auditoria_con_el_socio_como_sujeto(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await con_consentimiento(session, dos_socios)
    r = await app_http.patch(
        RUTA,
        json={"channel": "whatsapp_link", "active": False},
        headers=cabeceras(dos_socios.a.usuario),
    )
    assert r.status_code == 200
    assert por_canal(r.json())["whatsapp_link"] == {"active": False, "effective": False}
    filas = (
        await session.execute(
            text(
                "SELECT count(*) FROM audit.audit_log WHERE table_name = "
                "'members.member_channel_preferences' AND subject_member_id = :m"
            ),
            {"m": dos_socios.a.member_id},
        )
    ).scalar_one()
    assert filas == 1


@pytest.mark.parametrize("canal", ["email", "push"])
async def test_patch_activar_sin_autorizacion_da_409_consent_required_y_no_escribe(
    canal: str,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    r = await app_http.patch(
        RUTA, json={"channel": canal, "active": True}, headers=cabeceras(dos_socios.a.usuario)
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "consent_required"
    assert "autorización de datos en el box" in r.json()["error"]["message"]  # texto para el socio
    cuantas = (
        await session.execute(
            text("SELECT count(*) FROM members.member_channel_preferences WHERE member_id = :m"),
            {"m": dos_socios.a.member_id},
        )
    ).scalar_one()
    assert cuantas == 0


async def test_patch_desactivar_sin_autorizacion_se_permite(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.patch(
        RUTA,
        json={"channel": "whatsapp_link", "active": False},
        headers=cabeceras(dos_socios.a.usuario),
    )
    assert r.status_code == 200 and r.json()["has_consent"] is False


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"channel": "sms", "active": True},
        {"channel": "telegram", "active": True},
        {"channel": "email", "active": "yes"},
        {"channel": "email"},
        {"active": True},
        {"channel": "email", "active": True, "member_id": "00000000-0000-4000-8000-000000000001"},
        {"items": [{"channel": "email", "active": True}]},
    ],
    ids=["sms", "telegram", "active-no-bool", "sin-active", "sin-channel", "member-id", "items"],
)
async def test_patch_con_cuerpo_invalido_da_422(
    cuerpo: dict[str, object],
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
) -> None:
    await con_consentimiento(session, dos_socios)
    r = await app_http.patch(RUTA, json=cuerpo, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 422, r.text


# Roles y cubetas --------------------------------------------------------------------------------


@pytest.mark.parametrize("metodo", ["GET", "PATCH"])
async def test_solo_member_admin_y_coach_403_sin_token_401(
    metodo: str, app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    cuerpo = {"channel": "email", "active": False} if metodo == "PATCH" else None
    assert (await app_http.request(metodo, RUTA, json=cuerpo)).status_code == 401
    for rol in ("admin", "coach"):
        usuario = await usuario_real(rol)
        r = await app_http.request(metodo, RUTA, json=cuerpo, headers=cabeceras(usuario))
        assert r.status_code == 403, (rol, r.text)


async def test_get_consume_portal_read_y_patch_portal_write(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.user_limits = {
        **api_prueba.state.user_limits,
        "portal-read": (1, 60),
        "portal-write": (1, 60),
    }
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(RUTA, headers=cab)).status_code == 200
    assert (await app_http.get(RUTA, headers=cab)).status_code == 429
    cuerpo = {"channel": "whatsapp_link", "active": False}
    assert (await app_http.patch(RUTA, json=cuerpo, headers=cab)).status_code == 200
    r = await app_http.patch(RUTA, json=cuerpo, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
