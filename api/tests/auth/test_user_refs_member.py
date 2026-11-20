"""Nombre de actor de una cuenta `member` (S10-A2, S10-D64, S10-D74). Rojo A2.

`user_refs_for`, `user_names_for` y `names_for` resuelven el nombre del socio por `MemberPort.names`
(por lote, sin descifrar): `UserRef.email` es `None` y `display_name` el nombre. Sin puerto o con
un socio inexistente, el literal «Socio». Nunca se descifra el correo de acceso.
"""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.members.service as _members  # noqa: F401  (registra el puerto)
from app.core.crypto.keyring import Keyring
from app.modules.auth import service as auth_service
from tests.factories.members import make_member
from tests.factories.users import make_user
from tests.members._apoyo import operaciones


@pytest.fixture
def sin_puerto() -> Iterator[None]:
    anterior = auth_service.current_member_port()
    auth_service.set_member_port(None)
    try:
        yield
    finally:
        auth_service.set_member_port(anterior)


async def test_una_cuenta_member_resuelve_el_nombre_del_socio_sin_correo(
    session: AsyncSession, bus_listo: Keyring
) -> None:
    socio = await make_member(session, first_name="Ana", last_name="Ríos")
    cuenta = await make_user(session, role="member", member_id=socio.id)
    coach = await make_user(session, role="coach", email="jefe.tecnico@test.apex")
    refs = await auth_service.user_refs_for(session, [cuenta.id, coach.id])
    assert refs[cuenta.id].email is None and refs[cuenta.id].display_name == "Ana Ríos"
    assert refs[coach.id].email == "jefe.tecnico@test.apex"
    assert refs[coach.id].display_name == "jefe.tecnico"
    nombres = await auth_service.user_names_for(session, [cuenta.id, coach.id])
    assert nombres == {cuenta.id: "Ana Ríos", coach.id: "jefe.tecnico"}
    por_id = await auth_service.names_for(session, [cuenta.id])
    assert por_id == {cuenta.id: "Ana Ríos"}


async def test_no_descifra_el_correo_de_acceso(session: AsyncSession, bus_listo: Keyring) -> None:
    socio = await make_member(session)
    cuenta = await make_user(session, role="member", member_id=socio.id)
    await auth_service.user_refs_for(session, [cuenta.id])
    await session.commit()
    assert await operaciones(session, verb="decrypt", data_class="auth.login_email") == []


async def test_sin_puerto_o_con_socio_inexistente_el_nombre_es_socio(
    session: AsyncSession, sin_puerto: None
) -> None:
    cuenta = await make_user(session, role="member")
    refs = await auth_service.user_refs_for(session, [cuenta.id])
    assert refs[cuenta.id].display_name == "Socio" and refs[cuenta.id].email is None


async def test_un_socio_inexistente_se_llama_socio(session: AsyncSession) -> None:
    cuenta = await make_user(session, role="member", member_id=uuid4())
    refs = await auth_service.user_refs_for(session, [cuenta.id])
    assert refs[cuenta.id].display_name == "Socio"


async def test_la_busqueda_por_correo_parcial_no_encuentra_cuentas_member(
    session: AsyncSession, bus_listo: Keyring
) -> None:
    cuenta = await make_user(session, role="member", email="busqueda.socio@correo.co")
    assert cuenta.id not in await auth_service.search_user_ids(session, "busqueda.socio")
