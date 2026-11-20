"""`GET /me/records`, `/me/rms`, `/me/benchmarks` y `/me/benchmarks/{benchmark_id}` (S10-B3,
US-191 CA1; S10-D29, S10-P6). Rojo B3.

Solo rol `member` (admin y coach 403, sin token 401), `no-store`, cubeta `portal-read`. Las
respuestas son proyecciones propias: sin `recorded_by*`, sin `invalidated_*`, sin `result_id` y sin
`source` de intento. Un benchmark inexistente da 404 `benchmark_not_found`. Los récords no se
cifran: ninguna petición deja filas en `crypto_ops`.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Cabeceras, CrearUsuario
from tests.factories.athletes import make_record
from tests.factories.results import make_result
from tests.factories.users import make_user
from tests.factories.wods import make_benchmark, make_movement, make_wod
from tests.portal.conftest import HOY, DosSocios

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

BASE = "/api/v1/me"
RECORDS, RMS, BENCHMARKS = f"{BASE}/records", f"{BASE}/rms", f"{BASE}/benchmarks"
PAGINA = {"items", "total", "limit", "offset"}
CAMPOS_RECORD = {
    "id",
    "kind",
    "movement_id",
    "movement_name",
    "benchmark_id",
    "benchmark_name",
    "score_type",
    "value_g",
    "level",
    "seconds",
    "rounds",
    "reps",
    "load_g",
    "capped",
    "achieved_on",
    "source",
    "wod_id",
    "is_current",
}
CAMPOS_RM = {"movement_id", "movement_name", "record_id", "value_g", "source", "achieved_on"}
CAMPOS_FILA = {"benchmark_id", "name", "score_type", "attempts", "best", "last_on"}
CAMPOS_MARCA = {"level", "seconds", "rounds", "reps", "load_g", "capped"}
CAMPOS_INTENTO = CAMPOS_MARCA | {"wod_id", "wod_date", "is_best", "level_changed"}
CAMPOS_SERIE = {"benchmark_id", "name", "score_type", "attempts", "truncated"}
PROHIBIDOS = (
    "recorded_by",
    "invalidated",
    "result_id",
    "result_source",
    "created_by",
    "member_id",
    "user_id",
)


async def _escena(session: AsyncSession, dos: DosSocios) -> dict[str, UUID]:
    """A: un RM, un récord de benchmark y dos intentos en Fran. B: lo suyo, reconocible."""
    coach = (await make_user(session, role="coach")).id
    sentadilla = await make_movement(session, coach, name="Sentadilla A", unit="kg")
    peso_b = await make_movement(session, coach, name="Peso muerto B", unit="kg")
    fran = await make_benchmark(session, coach, "Fran Progreso", "time")
    await make_record(
        session, dos.a.member_id, kind="rm", movement_id=sentadilla.id, value_g=100_000, actor=coach
    )
    await make_record(
        session, dos.a.member_id, kind="benchmark", benchmark_id=fran.id, seconds=300, actor=coach
    )
    await make_record(
        session, dos.b.member_id, kind="rm", movement_id=peso_b.id, value_g=777_000, actor=coach
    )
    for dias, seg in ((3, 320), (1, 280)):
        wod = await make_wod(
            session,
            coach,
            [sentadilla.id],
            date=(HOY - timedelta(days=dias)).isoformat(),
            title=f"Fran {dias}",
            benchmark_id=str(fran.id),
        )
        await make_result(session, coach, wod.id, dos.a.member_id, seconds=seg)
    return {"fran": fran.id, "sentadilla": sentadilla.id, "peso_b": peso_b.id}


async def test_records_trae_solo_lo_propio_con_la_forma_exacta(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await _escena(session, dos_socios)
    r = await app_http.get(RECORDS, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == PAGINA and cuerpo["total"] >= 2
    assert all(set(f) == CAMPOS_RECORD for f in cuerpo["items"])
    assert {f["kind"] for f in cuerpo["items"]} == {"rm", "benchmark"}
    assert "Peso muerto B" not in r.text and "777000" not in r.text
    assert r.headers["cache-control"] == "no-store"
    for prohibido in PROHIBIDOS:
        assert prohibido not in r.text, prohibido


async def test_records_filtra_por_kind_y_valida_la_paginacion(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await _escena(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    rm = await app_http.get(RECORDS, params={"kind": "rm"}, headers=cab)
    assert {f["kind"] for f in rm.json()["items"]} == {"rm"}
    uno = await app_http.get(RECORDS, params={"limit": 1, "offset": 0}, headers=cab)
    assert len(uno.json()["items"]) == 1 and uno.json()["limit"] == 1
    for malo in ({"kind": "otro"}, {"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert (await app_http.get(RECORDS, params=malo, headers=cab)).status_code == 422, malo


async def test_records_no_muestra_invalidados_ni_el_parametro_include_invalidated(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    await make_record(session, dos_socios.a.member_id, invalidated=True, value_g=555_000)
    cab = cabeceras(dos_socios.a.usuario)
    for params in ({}, {"include_invalidated": "true"}):
        r = await app_http.get(RECORDS, params=params, headers=cab)
        assert r.status_code == 200 and r.json()["total"] == 0 and "555000" not in r.text


async def test_rms_un_item_por_movimiento_con_la_forma_exacta(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    ids = await _escena(session, dos_socios)
    r = await app_http.get(RMS, headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == PAGINA and cuerpo["total"] == 1
    fila = cuerpo["items"][0]
    assert set(fila) == CAMPOS_RM
    assert fila["movement_id"] == str(ids["sentadilla"]) and fila["value_g"] == 100_000
    assert "Peso muerto B" not in r.text and r.headers["cache-control"] == "no-store"


async def test_benchmarks_lista_los_que_tienen_intentos_y_la_serie_los_detalla(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    ids = await _escena(session, dos_socios)
    cab = cabeceras(dos_socios.a.usuario)
    lista = await app_http.get(BENCHMARKS, headers=cab)
    assert lista.status_code == 200, lista.text
    fila = lista.json()["items"][0]
    assert set(lista.json()) == PAGINA and set(fila) == CAMPOS_FILA
    assert set(fila["best"]) == CAMPOS_MARCA and fila["attempts"] == 2
    assert fila["best"]["seconds"] == 280
    serie = await app_http.get(f"{BENCHMARKS}/{ids['fran']}", headers=cab)
    assert serie.status_code == 200, serie.text
    cuerpo = serie.json()
    assert set(cuerpo) == CAMPOS_SERIE and cuerpo["truncated"] is False
    assert all(set(a) == CAMPOS_INTENTO for a in cuerpo["attempts"])
    assert [a["seconds"] for a in cuerpo["attempts"]] == [320, 280]
    assert [a["is_best"] for a in cuerpo["attempts"]] == [False, True]
    for prohibido in PROHIBIDOS:
        assert prohibido not in serie.text and prohibido not in lista.text, prohibido


async def test_la_serie_de_un_benchmark_sin_intentos_propios_es_vacia(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    ids = await _escena(session, dos_socios)
    r = await app_http.get(f"{BENCHMARKS}/{ids['fran']}", headers=cabeceras(dos_socios.b.usuario))
    assert r.status_code == 200 and r.json()["attempts"] == []


async def test_un_benchmark_inexistente_da_404_benchmark_not_found(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios
) -> None:
    r = await app_http.get(f"{BENCHMARKS}/{uuid4()}", headers=cabeceras(dos_socios.a.usuario))
    assert r.status_code == 404 and r.json()["error"]["code"] == "benchmark_not_found"
    malo = await app_http.get(f"{BENCHMARKS}/no-es-uuid", headers=cabeceras(dos_socios.a.usuario))
    assert malo.status_code == 422


async def test_ninguna_lectura_de_progreso_deja_filas_en_crypto_ops(
    app_http: AsyncClient, cabeceras: Cabeceras, dos_socios: DosSocios, session: AsyncSession
) -> None:
    ids = await _escena(session, dos_socios)
    antes = (await session.execute(text("SELECT count(*) FROM crypto.crypto_ops"))).scalar_one()
    cab = cabeceras(dos_socios.a.usuario)
    for ruta in (RECORDS, RMS, BENCHMARKS, f"{BENCHMARKS}/{ids['fran']}"):
        assert (await app_http.get(ruta, headers=cab)).status_code == 200, ruta
    despues = (await session.execute(text("SELECT count(*) FROM crypto.crypto_ops"))).scalar_one()
    assert despues == antes


RUTAS = (RECORDS, RMS, BENCHMARKS, f"{BENCHMARKS}/{uuid4()}")


async def test_admin_y_coach_403_y_sin_token_401(
    app_http: AsyncClient, cabeceras: Cabeceras, usuario_real: CrearUsuario
) -> None:
    for rol in ("admin", "coach"):
        usuario = await usuario_real(rol)
        for ruta in RUTAS:
            assert (await app_http.get(ruta, headers=cabeceras(usuario))).status_code == 403, ruta
    for ruta in RUTAS:
        assert (await app_http.get(ruta)).status_code == 401, ruta


@pytest.mark.parametrize("ruta", RUTAS)
async def test_cada_ruta_consume_portal_read_y_el_429_es_no_store(
    ruta: str,
    api_prueba: FastAPI,
    app_http: AsyncClient,
    cabeceras: Cabeceras,
    dos_socios: DosSocios,
) -> None:
    api_prueba.state.user_limits = {**api_prueba.state.user_limits, "portal-read": (1, 60)}
    cab = cabeceras(dos_socios.a.usuario)
    await app_http.get(ruta, headers=cab)
    r = await app_http.get(ruta, headers=cab)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.headers.get("cache-control") == "no-store"


def test_fecha_de_hoy_importada() -> None:
    assert isinstance(HOY, date)
