"""Carreras de la cuenta de portal (S10-A3; S10-D26, S10-D28). Rojo A3.

- Dos altas del mismo socio: gana una y la otra recibe `PortalAccountExists` (`lock_member`, con
  `uq_users_member_id_alive` de respaldo).
- Dos altas con el mismo correo para socios distintos: gana una y la otra `EmailTaken` (el
  candado de transacción por correo de `_id_taken_by`).
- Alta y baja concurrentes del mismo socio (MEDIUM de A1): nunca queda una cuenta que haya
  nacido después de la baja. Con la baja primero, el alta da 404 y no hay cuenta; con el alta
  primero, la baja revoca la cuenta recién creada (`tokens_valid_after` fijado).
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.crypto.keyring import Keyring
from app.modules.auth import service
from app.modules.auth.exceptions import (
    EmailTaken,
    PortalAccountExists,
    PortalMemberNotFound,
)
from app.modules.members import service as members_service
from tests.auth._portal import CORREO, FRONT, socio_con_correo
from tests.factories.users import make_user
from tests.members.conftest import bus_confirmado  # noqa: F401  (fixture)


async def _alta(session: AsyncSession, member_id: UUID, admin_id: UUID) -> Any:
    try:
        with actor_scope(admin_id):
            salida = await service.create_portal_account(
                session, member_id, by=admin_id, front_base_url=FRONT
            )
            await session.commit()
        return salida
    except BaseException:
        await session.rollback()
        raise


async def _baja(session: AsyncSession, member_id: UUID, admin_id: UUID) -> None:
    try:
        with actor_scope(admin_id):
            await members_service.deactivate(session, member_id)
            await session.commit()
    except BaseException:
        await session.rollback()
        raise


async def _admin(sesion: AsyncSession) -> UUID:
    admin = await make_user(sesion, role="admin")
    await sesion.commit()
    return admin.id


async def test_dos_altas_del_mismo_socio_dejan_una_cuenta_y_un_409(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    bus_confirmado: Keyring,  # noqa: F811
) -> None:
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    socio = await socio_con_correo(primera)
    resultados = await asyncio.gather(
        _alta(primera, socio, admin), _alta(segunda, socio, admin), return_exceptions=True
    )
    fallos = [r for r in resultados if isinstance(r, BaseException)]
    assert len(fallos) == 1 and isinstance(fallos[0], PortalAccountExists), resultados
    cuentas = await primera.scalar(
        text("SELECT count(*) FROM auth.users WHERE member_id = :m AND deleted_at IS NULL"),
        {"m": socio},
    )
    assert cuentas == 1


async def test_dos_altas_con_el_mismo_correo_de_socios_distintos_dejan_una_cuenta(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    bus_confirmado: Keyring,  # noqa: F811
) -> None:
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    uno = await socio_con_correo(primera)
    otro = await socio_con_correo(primera)
    assert CORREO
    resultados = await asyncio.gather(
        _alta(primera, uno, admin), _alta(segunda, otro, admin), return_exceptions=True
    )
    fallos = [r for r in resultados if isinstance(r, BaseException)]
    assert len(fallos) == 1 and isinstance(fallos[0], EmailTaken), resultados
    cuentas = await primera.scalar(
        text("SELECT count(*) FROM auth.users WHERE role = 'member' AND deleted_at IS NULL")
    )
    assert cuentas == 1


async def test_alta_y_baja_concurrentes_nunca_dejan_una_cuenta_nacida_tras_la_baja(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    bus_confirmado: Keyring,  # noqa: F811
) -> None:
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    socio = await socio_con_correo(primera)
    resultados = await asyncio.gather(
        _alta(primera, socio, admin), _baja(segunda, socio, admin), return_exceptions=True
    )
    alta, baja = resultados
    assert baja is None, baja  # la baja siempre tiene éxito
    de_baja = await primera.scalar(
        text("SELECT deleted_at IS NOT NULL FROM members.members WHERE id = :m"), {"m": socio}
    )
    assert de_baja is True
    cuentas = (
        (
            await primera.execute(
                text(
                    "SELECT id, tokens_valid_after FROM auth.users "
                    "WHERE member_id = :m AND deleted_at IS NULL"
                ),
                {"m": socio},
            )
        )
        .mappings()
        .all()
    )
    if isinstance(alta, BaseException):
        # La baja ganó el candado: el alta ve al socio de baja y no crea nada.
        assert isinstance(alta, PortalMemberNotFound), alta
        assert cuentas == []
    else:
        # El alta ganó: la baja corrió después y revocó la cuenta recién nacida.
        assert len(cuentas) == 1 and cuentas[0]["tokens_valid_after"] is not None


async def test_durante_el_envio_del_correo_ya_no_se_retienen_los_candados(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    bus_confirmado: Keyring,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El alta confirma la cuenta y el token ANTES del envío: con un envío lento, otra conexión
    toma el candado del socio y el del correo y da de baja al socio sin esperar (la baja revoca la
    cuenta ya confirmada). El contrato de la respuesta no cambia."""
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    socio = await socio_con_correo(primera)
    vistos: dict[str, Any] = {}

    async def envio_lento(settings: Any, remitente: Any, *, to: str, url: str) -> bool:
        for nombre, llave in (("socio", str(socio)), ("correo", CORREO)):
            tomado = await segunda.scalar(
                text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": llave}
            )
            vistos[nombre] = tomado
            await segunda.rollback()
        await segunda.execute(text("SET LOCAL lock_timeout = '1s'"))
        await _baja(segunda, socio, admin)  # no espera: el candado ya está libre
        vistos["baja"] = True
        return False

    monkeypatch.setattr("app.modules.auth.users.send_activation_mail", envio_lento)
    salida = await _alta(primera, socio, admin)
    assert vistos == {"socio": True, "correo": True, "baja": True}
    assert salida.email_sent is False and salida.activation_url is not None
    revocacion = await primera.scalar(
        text("SELECT tokens_valid_after IS NOT NULL FROM auth.users WHERE id = :u"),
        {"u": salida.user_id},
    )
    assert revocacion is True
