"""Sesión del socio y baja (S10-A4; US-186; S10-D27; M-1). Rojo A4.

Una cuenta `member` solo autentica mientras su socio está vivo (`MemberPort.is_alive`):
- `load_active_principal` da `None` (401 en `/auth/me` y en `/me/password`);
- `login` responde credenciales inválidas, hace el argon2 ficticio y NO cuenta fallo;
- `refresh` da 401 con la cookie borrada, aunque el refresh siga vivo en la base;
- reactivar al socio no revive las sesiones de antes de la baja;
- `reset` y `activate` de una cuenta cuyo socio está de baja consumen el token, no fijan la
  contraseña y no abren sesión;
- sin puerto registrado todo falla cerrado (`MemberPortNotRegistered`).
La baja "cruda" (`UPDATE members.members`) aísla el chequeo nuevo de la revocación que ya hace
`members.deactivate` (A1).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import actor_scope
from app.core.crypto.keyring import Keyring
from app.modules.auth import member_port, service
from app.modules.auth.exceptions import InvalidCredentials, InvalidRefresh, InvalidToken
from app.modules.auth.member_port import MemberPortNotRegistered
from app.modules.members import service as members_service
from tests.auth._cuentas import NUEVA, fila_usuario, filas_refresh
from tests.auth._portal import CORREO, socio_con_correo
from tests.auth._sesion import IP_A, politica
from tests.conftest import CLAVE_PRUEBA, CrearUsuario
from tests.factories.users import make_one_time_token, make_user


@pytest.fixture
def listo(bus_listo: Keyring, seguridad: Any) -> Keyring:
    return bus_listo


@pytest.fixture
def puerto_restaurado() -> Iterator[None]:
    anterior = member_port.current_member_port()
    yield
    member_port.set_member_port(anterior)


async def _baja_cruda(session: AsyncSession, member_id: UUID) -> None:
    await session.execute(
        text("UPDATE members.members SET deleted_at = now(), status = 'inactive' WHERE id = :i"),
        {"i": member_id},
    )
    await session.commit()


async def _cuenta(session: AsyncSession) -> tuple[Any, UUID]:
    socio = await socio_con_correo(session)
    cuenta = await make_user(
        session, role="member", member_id=socio, email=CORREO, password=CLAVE_PRUEBA
    )
    return cuenta, socio


async def _login(session: AsyncSession) -> Any:
    resultado = await service.login(
        session, CORREO, CLAVE_PRUEBA, ip=IP_A, user_agent="pytest", policy=politica()
    )
    await session.commit()
    return resultado


async def test_el_cargador_da_none_para_el_socio_de_baja(
    session: AsyncSession, listo: Keyring
) -> None:
    cuenta, socio = await _cuenta(session)
    cuenta_id = cuenta.id
    assert await service.load_active_principal(session, cuenta_id) is not None
    await _baja_cruda(session, socio)
    assert await service.load_active_principal(session, cuenta_id) is None


async def test_el_personal_no_consulta_el_puerto(
    session: AsyncSession, puerto_restaurado: None
) -> None:
    coach = await make_user(session, role="coach", password=CLAVE_PRUEBA)
    member_port.set_member_port(None)
    assert await service.load_active_principal(session, coach.id) is not None


async def test_auth_me_y_me_password_dan_401_a_un_socio_de_baja(
    app_http: AsyncClient, usuario_real: CrearUsuario, session: AsyncSession
) -> None:
    socio = await usuario_real("member")
    cabeceras = {"Authorization": f"Bearer {socio.token}", "Origin": "http://localhost"}
    assert (await app_http.get("/api/v1/auth/me", headers=cabeceras)).status_code == 200
    await _baja_cruda(session, (await fila_usuario(session, socio.id))["member_id"])
    assert (await app_http.get("/api/v1/auth/me", headers=cabeceras)).status_code == 401
    r = await app_http.post(
        "/api/v1/me/password",
        headers=cabeceras,
        json={"current_password": CLAVE_PRUEBA, "new_password": NUEVA},
    )
    assert r.status_code == 401


async def test_login_de_un_socio_de_baja_es_credenciales_invalidas_sin_contar_fallo(
    session: AsyncSession, listo: Keyring, espia_argon2: Any
) -> None:
    cuenta, socio = await _cuenta(session)
    cuenta_id = cuenta.id
    await _baja_cruda(session, socio)
    for clave in (CLAVE_PRUEBA, "Otra-Clave-Distinta-77"):
        with pytest.raises(InvalidCredentials):
            await _login_con(session, clave)
        await session.rollback()
    assert (espia_argon2.reales, espia_argon2.ficticias) == (0, 2)
    fila = await fila_usuario(session, cuenta_id)
    assert fila["failed_login_count"] == 0 and fila["locked_at"] is None


async def _login_con(session: AsyncSession, clave: str) -> None:
    await service.login(session, CORREO, clave, ip=IP_A, user_agent="pytest", policy=politica())


async def test_refresh_de_un_socio_de_baja_da_401_con_la_cookie_borrada(
    session: AsyncSession, listo: Keyring
) -> None:
    cuenta, socio = await _cuenta(session)
    cuenta_id = cuenta.id
    refresh = (await _login(session)).refresh_token
    await _baja_cruda(session, socio)
    with pytest.raises(InvalidRefresh) as excinfo:
        await service.refresh(session, refresh, user_agent="pytest", policy=politica())
    await session.rollback()
    assert excinfo.value.clear_cookie is True
    assert all(f.revoked_at is None for f in await filas_refresh(session, cuenta_id))


async def test_reactivar_al_socio_no_revive_la_sesion_de_antes_de_la_baja(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    cuenta, socio = await _cuenta(session)
    refresh = (await _login(session)).refresh_token
    reloj.set(reloj.now_utc() + timedelta(minutes=5))
    with actor_scope(cuenta.id):
        await members_service.deactivate(session, socio)
        await session.commit()
        await members_service.reactivate(session, socio)
        await session.commit()
    with pytest.raises(InvalidRefresh):
        await service.refresh(session, refresh, user_agent="pytest", policy=politica())
    await session.rollback()


@pytest.mark.parametrize("proposito", ["activate", "reset"])
async def test_reset_y_activate_con_el_socio_de_baja_consumen_el_token_sin_sesion(
    proposito: str, session: AsyncSession, listo: Keyring
) -> None:
    socio = await socio_con_correo(session)
    clave = None if proposito == "activate" else CLAVE_PRUEBA
    cuenta = await make_user(session, role="member", member_id=socio, email=CORREO, password=clave)
    cuenta_id = cuenta.id
    claro, fila = await make_one_time_token(
        session, cuenta, proposito, expires_in=timedelta(hours=1)
    )
    await _baja_cruda(session, socio)
    with pytest.raises(InvalidToken):
        await service.reset(session, claro, NUEVA)
    estado = await session.execute(
        text("SELECT used_at IS NOT NULL FROM auth.one_time_tokens WHERE id = :i"), {"i": fila.id}
    )
    assert estado.scalar_one() is True  # consumido: la confirmación sobrevive al 4xx
    assert ((await fila_usuario(session, cuenta_id))["password_hash"] is None) == (clave is None)
    assert await filas_refresh(session, cuenta_id) == []


async def test_sin_puerto_el_login_y_el_cargador_fallan_cerrados(
    session: AsyncSession, listo: Keyring, puerto_restaurado: None
) -> None:
    cuenta, _ = await _cuenta(session)
    cuenta_id = cuenta.id
    member_port.set_member_port(None)
    with pytest.raises(MemberPortNotRegistered):
        await service.load_active_principal(session, cuenta_id)
    await session.rollback()
    with pytest.raises(MemberPortNotRegistered):
        await _login_con(session, CLAVE_PRUEBA)
