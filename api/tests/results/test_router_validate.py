"""`POST /results/{id}/validate` y `/reject` (S10-C2, US-190; S10-D32, S10-D34, M-5, L-7).

Admin y coach (member 403, sin token 401); cubeta `results-write`; el quiosco no gana rutas.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.security import create_access_token
from tests.auth._sesion import ORIGEN
from tests.conftest import Cabeceras, CrearUsuario
from tests.results._apoyo import escena, registrar
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

RUTA = "/api/v1/results"


async def _estado(session: AsyncSession, result_id: object) -> str:
    fila = await session.execute(
        text("SELECT status FROM results.wod_results WHERE id = :i"), {"i": result_id}
    )
    return str(fila.scalar_one())


@pytest.mark.parametrize("rol", ["admin", "coach"])
async def test_validar_responde_200_con_el_resultado(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    rol: str,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    quien = await usuario_real(rol)

    r = await app_http.post(f"{RUTA}/{pendiente.id}/validate", headers=cabeceras(quien))

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert (cuerpo["status"], cuerpo["validated_by"]) == ("validated", str(quien.id))
    assert r.headers["cache-control"] == "no-store"


async def test_validar_dos_veces_da_409(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    coach = await usuario_real("coach")
    await app_http.post(f"{RUTA}/{pendiente.id}/validate", headers=cabeceras(coach))
    r = await app_http.post(f"{RUTA}/{pendiente.id}/validate", headers=cabeceras(coach))
    assert r.status_code == 409 and r.json()["error"]["code"] == "result_not_pending"


async def test_un_coach_con_el_mismo_member_id_recibe_403(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    coach_socio = await usuario_real("coach", member_id=e.socio_id)
    r = await app_http.post(f"{RUTA}/{pendiente.id}/validate", headers=cabeceras(coach_socio))
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", r.text
    assert await _estado(session, pendiente.id) == "pending"


@pytest.mark.parametrize("sufijo", ["validate", "reject"])
async def test_un_admin_con_el_mismo_member_id_tambien_recibe_403(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    sufijo: str,
) -> None:
    """SEC-L4 (V7, S10-D106): la autovalidación se bloquea con cualquier rol con `member_id`."""
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    admin_socio = await usuario_real("admin", member_id=e.socio_id)
    cuerpo = {"reason": "otro"} if sufijo == "reject" else None
    r = await app_http.post(
        f"{RUTA}/{pendiente.id}/{sufijo}", json=cuerpo, headers=cabeceras(admin_socio)
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", r.text
    assert await _estado(session, pendiente.id) == "pending"


@pytest.mark.parametrize("sufijo", ["validate", "reject"])
async def test_roles_y_token(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    sufijo: str,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    cuerpo = {"reason": "otro"} if sufijo == "reject" else None
    socio = await usuario_real("member")
    r = await app_http.post(
        f"{RUTA}/{pendiente.id}/{sufijo}", json=cuerpo, headers=cabeceras(socio)
    )
    assert r.status_code == 403
    r = await app_http.post(f"{RUTA}/{pendiente.id}/{sufijo}", json=cuerpo)
    assert r.status_code == 401
    assert await _estado(session, pendiente.id) == "pending"


@pytest.mark.parametrize("rol", ["admin", "coach"])
async def test_descartar_responde_200_y_el_socio_deja_de_tenerlo_vigente(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    rol: str,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    quien = await usuario_real(rol)

    r = await app_http.post(
        f"{RUTA}/{pendiente.id}/reject", json={"reason": "no_asistio"}, headers=cabeceras(quien)
    )

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert (cuerpo["is_current"], cuerpo["reject_reason"]) == (False, "no_asistio")
    assert cuerpo["rejected_by"] == str(quien.id)


async def test_descartar_con_texto_libre_da_422_y_con_validado_409(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
) -> None:
    e = await escena(session)
    registrado = await registrar(session, e)
    pendiente_e = await escena(session, con_clase=False, fecha="2026-10-20")
    pendiente = await enviar_pendiente(session, pendiente_e)
    coach = await usuario_real("coach")
    h = cabeceras(coach)
    for cuerpo in ({}, {"reason": "porque sí"}, {"reason": "otro", "extra": 1}):
        r = await app_http.post(f"{RUTA}/{pendiente.id}/reject", json=cuerpo, headers=h)
        assert r.status_code == 422, (cuerpo, r.text)
    r = await app_http.post(f"{RUTA}/{registrado.id}/reject", json={"reason": "otro"}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "result_not_rejectable"
    r = await app_http.post(f"{RUTA}/{uuid4()}/reject", json={"reason": "otro"}, headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "result_not_found"
    r = await app_http.post(f"{RUTA}/{uuid4()}/validate", headers=h)
    assert r.status_code == 404


@pytest.mark.parametrize("sufijo", ["validate", "reject"])
async def test_las_rutas_nuevas_no_entran_al_quiosco(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    reloj: FrozenClock,
    session: AsyncSession,
    sufijo: str,
) -> None:
    from app.core.security import KIOSK_ALLOWED_ROUTES

    assert ("POST", f"/api/v1/results/{{result_id}}/{sufijo}") not in KIOSK_ALLOWED_ROUTES
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    admin = await usuario_real("admin")
    acceso = create_access_token(admin.id, "admin", None, reloj, kiosk=True)
    r = await app_http.post(
        f"{RUTA}/{pendiente.id}/{sufijo}",
        json={"reason": "otro"} if sufijo == "reject" else None,
        headers={"Authorization": f"Bearer {acceso}", "Origin": ORIGEN},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "kiosk_mode", r.text
    assert await _estado(session, pendiente.id) == "pending"
