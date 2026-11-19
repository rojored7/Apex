"""`require_member` y `OwnerDep` (S10-W0-3, S10-D27; M-1).

`MemberSession.member_id` sale del `Principal` que `current_user` relee de la base, nunca del
claim del access token. Solo rol `member` con socio; admin y coach reciben 403 `forbidden`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.clock import FrozenClock, reset_clock, set_clock
from app.core.config import Settings
from app.core.security import (
    MemberSession,
    OwnerDep,
    Principal,
    create_access_token,
    register_principal_loader,
    require_member,
)
from app.main import API_PREFIX, create_app
from tests.core._principal_double import principal_double

T0 = datetime(2026, 10, 21, 15, 0, 0, tzinfo=UTC)
ADMIN, COACH, SOCIO, SIN_SOCIO, PENDIENTE = (UUID(int=n) for n in (101, 102, 103, 104, 105))
SOCIO_REAL = UUID(int=30)
SOCIO_AJENO = UUID(int=31)

router = APIRouter(prefix="/_tm")


@router.get("/yo")
async def yo(owner: OwnerDep) -> dict[str, str]:
    return {"user_id": str(owner.user_id), "member_id": str(owner.member_id)}


@pytest.fixture
async def app(settings_prueba: Settings) -> AsyncIterator[FastAPI]:
    principal_double.reset()
    principal_double.usuarios.update(
        {
            ADMIN: Principal(ADMIN, "admin", None),
            COACH: Principal(COACH, "coach", None),
            SOCIO: Principal(SOCIO, "member", SOCIO_REAL),
            SIN_SOCIO: Principal(SIN_SOCIO, "member", None),
            PENDIENTE: Principal(PENDIENTE, "member", SOCIO_REAL, must_change_password=True),
        }
    )
    aplicacion = create_app(settings_prueba, run_migrations_on_startup=False)
    register_principal_loader(principal_double)
    aplicacion.include_router(router, prefix=API_PREFIX)
    token_reloj = set_clock(FrozenClock(T0))
    try:
        async with aplicacion.router.lifespan_context(aplicacion):
            yield aplicacion
    finally:
        reset_clock(token_reloj)
        principal_double.reset()


def _token(user_id: UUID, role: str, member_id: UUID | None = None) -> str:
    return create_access_token(user_id, role, member_id, FrozenClock(T0))  # type: ignore[arg-type]


async def _yo(app: FastAPI, token: str | None) -> tuple[int, dict[str, object]]:
    cabeceras = {"Authorization": f"Bearer {token}"} if token else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get(f"{API_PREFIX}/_tm/yo", headers=cabeceras)
    return r.status_code, r.json()


def _codigo(cuerpo: dict[str, object]) -> object:
    error = cuerpo["error"]
    assert isinstance(error, dict)
    return error["code"]


def test_las_marcas_de_la_dependencia() -> None:
    assert require_member.__apex_roles__ == frozenset({"member"})  # type: ignore[attr-defined]
    assert require_member.__apex_member_owner__ is True  # type: ignore[attr-defined]


def test_member_session_es_inmutable_y_solo_lleva_user_y_member() -> None:
    sesion = MemberSession(user_id=SOCIO, member_id=SOCIO_REAL)
    assert (sesion.user_id, sesion.member_id) == (SOCIO, SOCIO_REAL)
    with pytest.raises(AttributeError):
        sesion.member_id = SOCIO_AJENO  # type: ignore[misc]


async def test_un_socio_con_cuenta_obtiene_su_sesion(app: FastAPI) -> None:
    status, cuerpo = await _yo(app, _token(SOCIO, "member", SOCIO_REAL))
    assert status == 200
    assert cuerpo == {"user_id": str(SOCIO), "member_id": str(SOCIO_REAL)}


async def test_member_id_sale_del_principal_y_no_del_claim(app: FastAPI) -> None:
    # Firma válida, claim `member_id` de OTRO socio: la base (el Principal) manda.
    status, cuerpo = await _yo(app, _token(SOCIO, "member", SOCIO_AJENO))
    assert status == 200
    assert cuerpo["member_id"] == str(SOCIO_REAL)
    # Un claim nulo tampoco quita ni inventa el socio.
    status, cuerpo = await _yo(app, _token(SOCIO, "member", None))
    assert status == 200 and cuerpo["member_id"] == str(SOCIO_REAL)


async def test_un_member_sin_member_id_en_la_base_da_401(app: FastAPI) -> None:
    status, cuerpo = await _yo(app, _token(SIN_SOCIO, "member", SOCIO_AJENO))
    assert status == 401
    assert _codigo(cuerpo) == "unauthorized"


@pytest.mark.parametrize(("usuario", "rol"), [(ADMIN, "admin"), (COACH, "coach")])
async def test_el_personal_recibe_403_forbidden(app: FastAPI, usuario: UUID, rol: str) -> None:
    status, cuerpo = await _yo(app, _token(usuario, rol, SOCIO_REAL))
    assert status == 403
    assert _codigo(cuerpo) == "forbidden"


async def test_cambio_de_contrasena_pendiente_da_403(app: FastAPI) -> None:
    status, cuerpo = await _yo(app, _token(PENDIENTE, "member", SOCIO_REAL))
    assert status == 403
    assert _codigo(cuerpo) == "password_change_required"


async def test_sin_token_da_401(app: FastAPI) -> None:
    status, cuerpo = await _yo(app, None)
    assert status == 401
    assert _codigo(cuerpo) == "unauthorized"
