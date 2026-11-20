"""Guardas de las cuentas `member` en el resto del módulo (S10-A2, S10-D26). Rojo A2.

- La auditoría de `auth.users` guarda el blob y `***` en el índice, nunca el correo en claro.
- `create_user` y `update_user` rechazan un correo que ya es el de acceso de un socio.
- El correo de una cuenta `member` no se edita desde el panel.
- `resend_link` escribe al correo descifrado (`auth_link`).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.crypto.keyring import Keyring
from app.modules.auth import service
from app.modules.auth.exceptions import EmailTaken, UserNotEligible
from tests.auth._correos import EntornoCorreo, entorno_correo, habilitar_canal_correo
from tests.auth._cuentas import filas_auditoria
from tests.conftest import CrearUsuario
from tests.factories.users import make_user

CORREO = "socio.guardas@correo.co"
FRONT = "http://localhost"


async def test_la_auditoria_de_la_cuenta_member_no_lleva_el_correo_en_claro(
    session: AsyncSession, bus_listo: Keyring
) -> None:
    socio = await make_user(session, role="member", email=CORREO)
    filas = await filas_auditoria(session, "auth.users", socio.id)
    assert filas and CORREO not in str(filas)
    insercion = next(f for f in filas if f["action"] == "insert")
    assert insercion["after"]["email"] is None
    assert insercion["after"]["email_idx"] == "***"
    assert str(insercion["after"]["email_cipher"]).startswith("apx1.")


async def test_create_user_rechaza_el_correo_de_acceso_de_un_socio(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await make_user(session, role="member", email=CORREO)
    with actor_scope(admin.id), pytest.raises(EmailTaken) as error:
        await service.create_user(
            session, email=CORREO.upper(), role="coach", by=admin.id, front_base_url=FRONT
        )
    assert error.value.existing_id == socio.id


async def test_update_user_rechaza_el_correo_de_acceso_de_un_socio(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    coach = await usuario_real("coach")
    await make_user(session, role="member", email=CORREO)
    with actor_scope(admin.id), pytest.raises(EmailTaken):
        await service.update_user(session, coach.id, email=CORREO, role=None, by=admin.id)


async def test_el_correo_de_una_cuenta_member_no_se_edita(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await make_user(session, role="member", email=CORREO)
    with actor_scope(admin.id), pytest.raises(UserNotEligible):
        await service.update_user(session, socio.id, email="otro@correo.co", role=None, by=admin.id)


async def test_resend_link_escribe_al_correo_descifrado_del_socio(
    monkeypatch: pytest.MonkeyPatch,
    api_prueba: FastAPI,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    entorno: EntornoCorreo = entorno_correo(monkeypatch, api_prueba, session, con_smtp_=True)
    await habilitar_canal_correo(session, admin.id)
    socio = await usuario_real("member", email=CORREO, password=None)
    with actor_scope(admin.id):
        salida = await service.resend_link(
            session,
            socio.id,
            by=admin.id,
            front_base_url=FRONT,
            settings=entorno.settings,
        )
    assert salida.email_sent is True
    (mensaje,) = entorno.smtp.mensajes
    assert mensaje["To"] == CORREO
