"""El bloqueo por fallos de una cuenta `member` caduca (V7, SEC-M1, S10-D106).

Cualquiera podía bloquear la cuenta de un socio con 20 contraseñas malas y solo un admin la
desbloqueaba. Para `role = member` el bloqueo por fallos caduca a los `member_lock_minutes`; el
intento siguiente evalúa la contraseña desde cero. Un bloqueo de un admin NO caduca (no deja
`failed_login_count >= lock_after`) y el personal sigue como en S2-D10.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import actor_scope
from app.core.crypto.keyring import Keyring
from app.modules.auth import service
from app.modules.auth.exceptions import InvalidCredentials
from tests.auth._sesion import IP_A, politica
from tests.conftest import CLAVE_PRUEBA, T0
from tests.factories.users import make_user

CORREO = "socio.bloqueo@correo.co"
ERRADA = "Otra-Clave-Distinta-77"
SIN_LIMITE = {"account_limit": 1000, "account_global_limit": 1000}


@pytest.fixture
def listo(bus_listo: Keyring, seguridad: Any) -> Keyring:
    return bus_listo


async def _login(session: AsyncSession, email: str, password: str = CLAVE_PRUEBA) -> Any:
    resultado = await service.login(
        session, email, password, ip=IP_A, user_agent="pytest", policy=politica(**SIN_LIMITE)
    )
    await session.commit()
    return resultado


async def _falla(session: AsyncSession, email: str, password: str = ERRADA) -> None:
    with pytest.raises(InvalidCredentials):
        await _login(session, email, password)
    await session.rollback()


async def _cuenta(session: AsyncSession, user_id: UUID) -> dict[str, Any]:
    fila = (
        await session.execute(
            text("SELECT failed_login_count, locked_at FROM auth.users WHERE id = :id"),
            {"id": user_id},
        )
    ).one()
    return dict(fila._mapping)


async def _bloquear_por_fallos(session: AsyncSession, email: str) -> None:
    for _ in range(20):
        await _falla(session, email)


async def test_el_bloqueo_por_fallos_de_un_socio_caduca_y_la_clave_correcta_entra(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _bloquear_por_fallos(session, CORREO)
    assert (await _cuenta(session, socio.id))["locked_at"] == T0
    reloj.advance(minutes=29)
    await _falla(session, CORREO, CLAVE_PRUEBA)  # aún dentro de la ventana de 30 min
    assert (await _cuenta(session, socio.id))["locked_at"] == T0
    reloj.advance(minutes=1)  # exactamente a los 30 minutos
    resultado = await _login(session, CORREO)
    assert resultado.user.id == socio.id
    cuenta = await _cuenta(session, socio.id)
    assert cuenta["locked_at"] is None and cuenta["failed_login_count"] == 0


async def test_tras_caducar_un_fallo_cuenta_desde_cero_y_no_bloquea(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _bloquear_por_fallos(session, CORREO)
    reloj.advance(minutes=31)
    await _falla(session, CORREO)
    cuenta = await _cuenta(session, socio.id)
    assert cuenta["locked_at"] is None and cuenta["failed_login_count"] == 1


async def test_los_intentos_durante_el_bloqueo_no_alargan_ni_cuentan(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _bloquear_por_fallos(session, CORREO)
    for _ in range(5):
        await _falla(session, CORREO)
    assert (await _cuenta(session, socio.id))["failed_login_count"] == 20
    reloj.advance(minutes=31)
    assert (await _login(session, CORREO)).user.id == socio.id


async def test_el_bloqueo_de_un_admin_sobre_un_socio_no_caduca_ni_con_intentos_masivos(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(
        session, role="member", email=CORREO, password=CLAVE_PRUEBA, locked_at=T0
    )
    for _ in range(25):  # un atacante no puede "completar" el contador de un bloqueo manual
        await _falla(session, CORREO)
    reloj.advance(days=3)
    await _falla(session, CORREO, CLAVE_PRUEBA)
    assert (await _cuenta(session, socio.id))["locked_at"] == T0


async def test_el_personal_bloqueado_por_fallos_no_caduca(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    coach = await make_user(session, role="coach", password=CLAVE_PRUEBA)
    for _ in range(20):
        await _falla(session, coach.email)
    assert (await _cuenta(session, coach.id))["locked_at"] == T0
    reloj.advance(days=3)
    await _falla(session, coach.email, CLAVE_PRUEBA)
    assert (await _cuenta(session, coach.id))["locked_at"] == T0


async def test_la_ventana_sale_de_la_politica(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _bloquear_por_fallos(session, CORREO)
    reloj.advance(minutes=6)
    resultado = await service.login(
        session,
        CORREO,
        CLAVE_PRUEBA,
        ip=IP_A,
        user_agent="pytest",
        policy=politica(member_lock_minutes=5, **SIN_LIMITE),
    )
    await session.commit()
    assert resultado.user.id == socio.id


async def test_un_fallo_en_vuelo_no_vuelve_caducable_un_bloqueo_de_admin(
    session: AsyncSession, listo: Keyring
) -> None:
    """Revisión V7 (M1): el incremento de un socio es condicional a `locked_at IS NULL` en SQL;
    si un admin bloqueó entre la lectura y el `UPDATE`, el contador no llega a `lock_after`."""
    from app.modules.auth import tokens

    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await session.execute(
        text("UPDATE auth.users SET failed_login_count = 19, locked_at = :t WHERE id = :i"),
        {"t": T0, "i": socio.id},
    )
    assert await tokens.increment_failures(session, socio.id, only_unlocked=True) is None
    assert (await _cuenta(session, socio.id))["failed_login_count"] == 19
    assert await tokens.increment_failures(session, socio.id) == 20  # el personal no cambia


async def test_un_bloqueo_manual_deja_el_contador_en_cero_y_no_caduca(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    """SEC-M2: el bloqueo manual de un socio con contador >= `lock_after` no puede parecer un
    bloqueo por fallos (ni aunque luego baje `LOGIN_LOCK_AFTER`): el contador queda en 0."""
    admin = await make_user(session, role="admin", password=CLAVE_PRUEBA)
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await session.execute(
        text("UPDATE auth.users SET failed_login_count = 25 WHERE id = :i"), {"i": socio.id}
    )
    with actor_scope(admin.id):
        await service.lock(session, socio.id, by=admin.id)
    await session.commit()
    assert (await _cuenta(session, socio.id))["failed_login_count"] == 0
    reloj.advance(days=3)
    await _falla(session, CORREO, CLAVE_PRUEBA)
    assert (await _cuenta(session, socio.id))["locked_at"] is not None
