"""`GET` y `POST /me/results` (S10-C1, US-189, S10-D32). Rojo C1.

Solo rol `member` (admin y coach 403, sin token 401), `no-store`. El envío nace `pending` (201),
409 `result_exists` con un vigente, 422 `wod_id` fuera de ventana, 422 por campo según el tipo de
marca, 404 de WOD inexistente. El cuerpo no acepta `member_id`, `session_id` ni `supersedes_id`.
La lista trae solo los vigentes propios, sin quién registró ni ids ajenos. Cubetas `portal-read`
(lista) y `portal-write` y `portal-write-day` (envío).
"""

from __future__ import annotations

import re
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.results.models import WodResult
from tests.conftest import Cabeceras, CrearUsuario
from tests.portal.conftest import DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/me/results"
CAMPOS = {
    "id",
    "wod_id",
    "wod_title",
    "wod_date",
    "score_type",
    "level",
    "seconds",
    "rounds",
    "reps",
    "load_g",
    "capped",
    "status",
    "reject_reason",
}


def _cuerpo(wod_id: object, **cambios: object) -> dict[str, object]:
    valores: dict[str, object] = {"wod_id": str(wod_id), "level": "rx", "seconds": 270}
    valores.update(cambios)
    return valores


async def test_el_socio_envia_su_tiempo_y_nace_pending(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    cab = cabeceras(dos_socios.a.usuario)

    r = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)

    assert r.status_code == 201, r.text
    cuerpo = r.json()
    assert set(cuerpo) == CAMPOS
    assert (cuerpo["status"], cuerpo["seconds"], cuerpo["wod_title"]) == ("pending", 270, "Fran")
    assert r.headers["cache-control"] == "no-store"
    assert str(dos_socios.a.usuario.id) not in r.text
    assert str(dos_socios.a.member_id) not in r.text
    fila = await session.scalar(
        select(WodResult).where(WodResult.member_id == dos_socios.a.member_id)
    )
    assert fila is not None and (fila.source, fila.status) == ("portal", "pending")
    assert fila.recorded_by == dos_socios.a.usuario.id


async def test_la_lista_trae_solo_los_resultados_vigentes_propios(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    assert (await app_http.get(RUTA, headers=cab)).json()["items"] == []
    await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)

    r = await app_http.get(RUTA, headers=cab)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["total"] == 1 and (cuerpo["limit"], cuerpo["offset"]) == (25, 0)
    (fila,) = cuerpo["items"]
    assert set(fila) == CAMPOS and fila["status"] == "pending" and fila["seconds"] == 270
    # la marca de B no aparece; sin los UUID, que pueden contener «555» (falla intermitente, V6)
    assert "555" not in re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "", r.text)
    assert r.headers["cache-control"] == "no-store"


async def test_la_lista_de_b_trae_su_marca_validada(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.b.usuario))
    (fila,) = r.json()["items"]
    assert (fila["status"], fila["seconds"]) == ("validated", 555)


async def test_la_lista_pagina_y_filtra_por_benchmark(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.b.usuario)
    pagina = await app_http.get(RUTA, params={"limit": 1, "offset": 1}, headers=cab)
    assert pagina.status_code == 200 and pagina.json()["items"] == []
    assert pagina.json()["total"] == 1
    for malo in ({"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert (await app_http.get(RUTA, params=malo, headers=cab)).status_code == 422
    solo_benchmarks = await app_http.get(RUTA, params={"benchmark": "true"}, headers=cab)
    assert solo_benchmarks.status_code == 200 and solo_benchmarks.json()["items"] == []


async def test_un_segundo_envio_da_409_result_exists_sin_id(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    primero = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)
    segundo = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id, seconds=250), headers=cab)
    assert segundo.status_code == 409 and segundo.json()["error"]["code"] == "result_exists"
    assert primero.json()["id"] not in segundo.text
    # B ya tiene una marca validada de la tablet: tampoco puede enviar otra.
    ajeno = await app_http.post(
        RUTA, json=_cuerpo(dos_socios.wod_id), headers=cabeceras(dos_socios.b.usuario)
    )
    assert ajeno.status_code == 409


async def test_fuera_de_la_ventana_da_422_con_field_wod_id(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    from tests.factories.users import make_user
    from tests.factories.wods import make_movement, make_wod

    coach = (await make_user(session, role="coach")).id
    mov = await make_movement(session, coach, name=f"Mov {uuid4().hex[:6]}", unit="kg")
    viejo = await make_wod(session, coach, [mov.id], date="2026-10-13", title="Viejo")
    futuro = await make_wod(session, coach, [mov.id], date="2026-10-22", title="Futuro")
    cab = cabeceras(dos_socios.a.usuario)

    for wod in (viejo, futuro):
        r = await app_http.post(RUTA, json=_cuerpo(wod.id), headers=cab)
        assert r.status_code == 422, r.text
        assert r.json()["error"]["field"] == "wod_id"
    assert await session.scalar(select(func.count()).select_from(WodResult)) == 1  # solo el de B


async def test_la_marca_incompleta_da_422_con_su_campo_y_el_wod_inexistente_404(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    sin_tiempo = await app_http.post(
        RUTA, json={"wod_id": str(dos_socios.wod_id), "level": "rx"}, headers=cab
    )
    assert sin_tiempo.status_code == 422 and sin_tiempo.json()["error"]["field"] == "seconds"
    negativo = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id, seconds=-5), headers=cab)
    assert negativo.status_code == 422
    inexistente = await app_http.post(RUTA, json=_cuerpo(uuid4()), headers=cab)
    assert inexistente.status_code == 404


@pytest.mark.parametrize("extra", ["member_id", "session_id", "supersedes_id", "status", "source"])
async def test_el_cuerpo_rechaza_campos_ajenos(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, extra: str
) -> None:
    cuerpo = _cuerpo(dos_socios.wod_id, **{extra: str(dos_socios.b.member_id)})
    r = await app_http.post(RUTA, json=cuerpo, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 422


async def test_solo_el_socio_entra_admin_y_coach_403_y_sin_token_401(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, usuario_real: CrearUsuario
) -> None:
    cuerpo = _cuerpo(dos_socios.wod_id)
    for rol in ("admin", "coach"):
        cab = cabeceras(await usuario_real(rol))
        assert (await app_http.get(RUTA, headers=cab)).status_code == 403
        assert (await app_http.post(RUTA, json=cuerpo, headers=cab)).status_code == 403
    assert (await app_http.get(RUTA)).status_code == 401
    assert (await app_http.post(RUTA, json=cuerpo)).status_code == 401


@pytest.mark.parametrize("cubeta", ["portal-write", "portal-write-day"])
async def test_el_envio_consume_las_cubetas_de_escritura(
    cubeta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, cubeta: (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    primero = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)
    assert primero.status_code == 201, primero.text
    r = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


async def test_la_lista_consume_portal_read(
    api_prueba: FastAPI, app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    await app_http.get(RUTA, headers=cab)
    r = await app_http.get(RUTA, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


async def test_un_envio_descartado_se_ve_rejected_con_motivo_y_sin_quien(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    usuario_real: CrearUsuario,
) -> None:
    """S10-C2 (M-5, S10-D34): el socio ve `status = rejected` y el motivo, nunca quién descartó."""
    cab = cabeceras(dos_socios.a.usuario)
    creado = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)
    coach = await usuario_real("coach")
    r = await app_http.post(
        f"/api/v1/results/{creado.json()['id']}/reject",
        json={"reason": "marca_incorrecta"},
        headers=cabeceras(coach),
    )
    assert r.status_code == 200, r.text

    lista = await app_http.get(RUTA, headers=cab)

    (fila,) = lista.json()["items"]
    assert set(fila) == CAMPOS
    assert (fila["status"], fila["reject_reason"]) == ("rejected", "marca_incorrecta")
    assert str(coach.id) not in lista.text
    assert "rejected_by" not in lista.text and "rejected_at" not in lista.text


async def test_tras_un_descarte_el_socio_reenvia_y_ve_el_nuevo_vigente(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    usuario_real: CrearUsuario,
) -> None:
    cab = cabeceras(dos_socios.a.usuario)
    creado = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id), headers=cab)
    coach = await usuario_real("coach")
    await app_http.post(
        f"/api/v1/results/{creado.json()['id']}/reject",
        json={"reason": "otro"},
        headers=cabeceras(coach),
    )

    otro = await app_http.post(RUTA, json=_cuerpo(dos_socios.wod_id, seconds=260), headers=cab)

    assert otro.status_code == 201, otro.text
    (fila,) = (await app_http.get(RUTA, headers=cab)).json()["items"]
    assert (fila["status"], fila["seconds"], fila["reject_reason"]) == ("pending", 260, None)


async def test_el_descartado_de_a_no_aparece_en_la_lista_de_b(
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
    usuario_real: CrearUsuario,
) -> None:
    creado = await app_http.post(
        RUTA, json=_cuerpo(dos_socios.wod_id), headers=cabeceras(dos_socios.a.usuario)
    )
    coach = await usuario_real("coach")
    await app_http.post(
        f"/api/v1/results/{creado.json()['id']}/reject",
        json={"reason": "duplicado"},
        headers=cabeceras(coach),
    )
    r = await app_http.get(RUTA, headers=cabeceras(dos_socios.b.usuario))
    assert [f["status"] for f in r.json()["items"]] == ["validated"]
    assert "duplicado" not in r.text
