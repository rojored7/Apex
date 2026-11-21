"""`GET /me/notifications` (S10-D3, US-193; S10-D37; S10-P14). Rojo D3.

- Solo los avisos `sent` del socio de la sesión (los `pending`, `failed` y `skipped` son estados
  internos y no se muestran; CA2 corregido), por `target_date` descendente, paginados
  (`limit` 1 a 200, 25 por defecto; fuera de rango 422).
- Cada fila es `{id, target_date, channel, sent_at, body}`: NUNCA `skip_reason`, `last_error`,
  `membership_id`, `rule_id`, `member_id`, `rendered_subject`, `attempts` ni `sent_by`.
- Los avisos de otro socio no aparecen ni cuentan en el total.
- Solo `member`; cubeta `portal-read`; `no-store`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.notifications import make_notification, make_rule, make_template
from tests.portal.conftest import HOY, DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/me/notifications"
PROHIBIDOS = {
    "skip_reason",
    "last_error",
    "membership_id",
    "rule_id",
    "member_id",
    "rendered_subject",
    "attempts",
    "sent_by",
    "status",
    "member_name",
    "can_whatsapp",
}


async def aviso(
    session: AsyncSession, regla: object, member_id: object, dias: int, estado: str, **extra: object
) -> object:
    return await make_notification(
        session,
        regla,  # type: ignore[arg-type]
        member_id=member_id,
        target_date=HOY - timedelta(days=dias),
        status=estado,
        rendered_body=f"cuerpo-{estado}-{dias}",
        **extra,
    )


@pytest.fixture
async def regla(session: AsyncSession) -> object:
    return await make_rule(session, await make_template(session), channel="email")


async def test_lista_solo_los_sent_propios_ordenados_por_fecha_descendente(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    regla: object,
) -> None:
    a, b = dos_socios.a.member_id, dos_socios.b.member_id
    for dias, estado in [(1, "sent"), (5, "sent"), (3, "sent"), (2, "pending"), (4, "failed")]:
        await aviso(session, regla, a, dias, estado, last_error="timeout" if dias == 4 else None)
    await aviso(session, regla, a, 6, "skipped", skip_reason="Dato interno de recepción")
    await aviso(session, regla, b, 0, "sent")
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    cuerpo = r.json()
    assert cuerpo["total"] == 3
    assert [i["body"] for i in cuerpo["items"]] == [
        "cuerpo-sent-1",
        "cuerpo-sent-3",
        "cuerpo-sent-5",
    ]
    assert [i["target_date"] for i in cuerpo["items"]] == [
        (HOY - timedelta(days=d)).isoformat() for d in (1, 3, 5)
    ]
    for item in cuerpo["items"]:
        assert set(item) == {"id", "target_date", "channel", "sent_at", "body"}
        assert item["channel"] == "email" and item["sent_at"] is not None
    assert "Dato interno" not in r.text and "timeout" not in r.text


async def test_ningun_campo_interno_sale_en_la_respuesta(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    regla: object,
) -> None:
    await aviso(session, regla, dos_socios.a.member_id, 1, "sent")
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.json()["items"] and not (PROHIBIDOS & set(r.json()["items"][0]))
    assert str(dos_socios.a.member_id) not in r.text


async def test_sin_avisos_la_pagina_esta_vacia(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0


async def test_pagina_con_limit_y_offset_y_total_completo(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    regla: object,
) -> None:
    for dias in range(1, 6):
        await aviso(session, regla, dos_socios.a.member_id, dias, "sent")
    cab = cabeceras(dos_socios.a.usuario)
    r = await app_http.get(RUTA, params={"limit": 2, "offset": 2}, headers=cab)
    cuerpo = r.json()
    assert cuerpo["total"] == 5 and [i["body"] for i in cuerpo["items"]] == [
        "cuerpo-sent-3",
        "cuerpo-sent-4",
    ]
    por_defecto = await app_http.get(RUTA, headers=cab)
    assert len(por_defecto.json()["items"]) == 5 and por_defecto.json()["limit"] == 25


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}, {"limit": "x"}])
async def test_paginacion_fuera_de_rango_da_422(
    params: dict[str, object], app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(RUTA, params=params, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 422


async def test_un_filtro_de_estado_del_cliente_no_abre_los_internos(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    session: AsyncSession,
    regla: object,
) -> None:
    await aviso(session, regla, dos_socios.a.member_id, 1, "failed")
    r = await app_http.get(
        RUTA,
        params={"status": "failed", "member_id": str(dos_socios.b.member_id)},
        headers=cabeceras(dos_socios.a.usuario),
    )
    assert r.status_code == 200 and r.json()["total"] == 0


async def test_solo_member_admin_y_coach_403_sin_token_401(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    assert (await app_http.get(RUTA)).status_code == 401
    for rol in ("admin", "coach"):
        r = await app_http.get(RUTA, headers=cabeceras(await usuario_real(rol)))
        assert r.status_code == 403, rol


async def test_consume_portal_read(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(RUTA, headers=cab)).status_code == 200
    r = await app_http.get(RUTA, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
