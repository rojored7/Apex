"""Puerto `MemberPort` de `auth` (S10-A1, S10-D12, S10-D25). Rojo A1.

`auth` no importa `members`: el puerto lo registra `members` al importarse. Sin puerto,
`member_port()` falla cerrado con `MemberPortNotRegistered` (un `RuntimeError`, sale como 500 sin
datos). `MemberLogin` lleva el correo en claro solo en memoria: ni `repr`, ni `str`, ni `pickle`.
"""

from __future__ import annotations

import copy
import pickle
from collections.abc import Collection, Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth import service as auth_service
from app.modules.auth.service import MemberLogin, MemberPortNotRegistered

CORREO = "secreto.socio@correo.co"


class _Puerto:
    async def login_email(self, session: AsyncSession, member_id: UUID) -> MemberLogin:
        return MemberLogin(exists=True, email=CORREO)

    async def is_alive(self, session: AsyncSession, member_id: UUID) -> bool:
        return True

    async def names(self, session: AsyncSession, member_ids: Collection[UUID]) -> dict[UUID, str]:
        return {i: "Socio" for i in member_ids}


@pytest.fixture
def sin_puerto() -> Iterator[None]:
    anterior = auth_service.current_member_port()
    auth_service.set_member_port(None)
    try:
        yield
    finally:
        auth_service.set_member_port(anterior)


def test_sin_puerto_member_port_falla_cerrado(sin_puerto: None) -> None:
    assert auth_service.current_member_port() is None
    with pytest.raises(MemberPortNotRegistered):
        auth_service.member_port()
    assert issubclass(MemberPortNotRegistered, RuntimeError)


def test_set_member_port_registra_y_member_port_lo_devuelve(sin_puerto: None) -> None:
    puerto = _Puerto()
    auth_service.set_member_port(puerto)
    assert auth_service.current_member_port() is puerto
    assert auth_service.member_port() is puerto


async def test_un_puerto_registrado_se_usa_tal_cual(
    sin_puerto: None, session: AsyncSession
) -> None:
    auth_service.set_member_port(_Puerto())
    socio = uuid4()
    login = await auth_service.member_port().login_email(session, socio)
    assert (login.exists, login.email) == (True, CORREO)
    assert await auth_service.member_port().is_alive(session, socio) is True
    assert await auth_service.member_port().names(session, [socio]) == {socio: "Socio"}


def test_el_repr_y_el_str_no_muestran_el_correo() -> None:
    login = MemberLogin(exists=True, email=CORREO)
    assert CORREO not in repr(login) and CORREO not in str(login)
    assert "exists=True" in repr(login)
    assert CORREO not in repr([login]) and CORREO not in f"{login!r:>80}"


def test_el_login_no_se_serializa() -> None:
    login = MemberLogin(exists=True, email=CORREO)
    for copiar in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            copiar(login)


def test_un_socio_sin_cuenta_legible_es_exists_false() -> None:
    login = MemberLogin(exists=False, email=None)
    assert (login.exists, login.email) == (False, None)
