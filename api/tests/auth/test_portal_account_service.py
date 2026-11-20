"""`create_portal_account` (S10-A3, US-185; S10-D28; L-1). Rojo A3.

Cuenta `member` sin hash, con el correo cifrado (`email` nulo) y un token `activate`; una fila
`reveal` con `auth_link` y solo el correo; 404 de baja, 422 sin correo, 409 con `existing_id`,
409 `email_taken` contra el personal y contra otro socio; `email_sent` falso con el canal apagado;
`activation_url` nulo cuando el correo salió; el enlace no sale en los logs.
"""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.crypto.keyring import Keyring
from app.modules.auth.exceptions import (
    EmailTaken,
    PortalAccountExists,
    PortalEmailMissing,
    PortalMemberNotFound,
)
from app.modules.auth.models import User
from tests.auth._correos import EntornoCorreo, entorno_correo, habilitar_canal_correo
from tests.auth._cuentas import filas_auditoria, tokens_de
from tests.auth._portal import CORREO, crear_cuenta, fila_cuenta, socio_con_correo
from tests.conftest import CrearUsuario
from tests.members._apoyo import auditoria_del_socio, operaciones


async def _cuentas_member(session: AsyncSession) -> int:
    return int(
        await session.scalar(text("SELECT count(*) FROM auth.users WHERE role = 'member'")) or 0
    )


async def test_crea_la_cuenta_member_sin_hash_con_el_correo_cifrado_y_token_activate(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    salida = await crear_cuenta(session, socio, admin.id)
    assert salida.status == "invited"
    fila = await fila_cuenta(session, salida.user_id)
    assert fila["role"] == "member" and fila["member_id"] == socio
    assert fila["password_hash"] is None
    assert fila["email"] is None  # el correo no queda en claro (S10-D26)
    assert str(fila["email_cipher"]).startswith("apx1.") and CORREO not in str(fila)
    (token,) = await tokens_de(session, salida.user_id)
    assert token.purpose == "activate" and token.used_at is None
    assert token.expires_at == salida.expires_at


async def test_deja_una_fila_reveal_auth_link_solo_con_el_correo(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    await crear_cuenta(session, socio, admin.id)
    revelados = await auditoria_del_socio(session, socio, "reveal")
    assert [f["after"] for f in revelados] == [{"field": "email", "purpose": "auth_link"}]
    usos = await operaciones(session, verb="decrypt", record_id=socio)
    assert {f["purpose"] for f in usos} == {"auth_link"}


async def test_un_socio_de_baja_da_404_y_no_crea_ni_revela_nada(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session, deleted_at=current_clock().now_utc())
    antes = await _cuentas_member(session)
    with pytest.raises(PortalMemberNotFound) as error:
        await crear_cuenta(session, socio, admin.id)
    assert (error.value.status, error.value.code) == (404, "member_not_found")
    assert await _cuentas_member(session) == antes
    assert await auditoria_del_socio(session, socio, "reveal") == []


async def test_un_socio_inexistente_da_404(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    with pytest.raises(PortalMemberNotFound):
        await crear_cuenta(session, uuid4(), admin.id)


async def test_un_socio_sin_correo_da_422_con_field_email(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session, None)
    with pytest.raises(PortalEmailMissing) as error:
        await crear_cuenta(session, socio, admin.id)
    assert (error.value.status, error.value.field) == (422, "email")


async def test_un_socio_con_cuenta_da_409_con_existing_id_sin_descifrar_de_nuevo(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    primera = await crear_cuenta(session, socio, admin.id)
    antes = len(await auditoria_del_socio(session, socio, "reveal"))
    with pytest.raises(PortalAccountExists) as error:
        await crear_cuenta(session, socio, admin.id)
    assert error.value.status == 409 and error.value.existing_id == primera.user_id
    assert len(await auditoria_del_socio(session, socio, "reveal")) == antes


async def test_el_correo_de_un_miembro_del_personal_da_email_taken(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    coach = await usuario_real("coach", email=CORREO)
    socio = await socio_con_correo(session)
    with pytest.raises(EmailTaken) as error:
        await crear_cuenta(session, socio, admin.id)
    assert error.value.existing_id == coach.id and error.value.field == "email"


async def test_el_correo_de_otro_socio_da_email_taken(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    uno = await socio_con_correo(session)
    otro = await socio_con_correo(session)  # mismo correo, otro socio
    primera = await crear_cuenta(session, uno, admin.id)
    with pytest.raises(EmailTaken) as error:
        await crear_cuenta(session, otro, admin.id)
    assert error.value.existing_id == primera.user_id


async def test_con_el_canal_apagado_email_sent_es_falso_y_el_enlace_viaja(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    salida = await crear_cuenta(session, socio, admin.id)  # sin `settings`
    assert salida.email_sent is False
    assert salida.activation_url is not None
    assert salida.activation_url.startswith("http://localhost/restablecer/")


async def test_si_el_correo_salio_activation_url_es_nulo_y_va_al_correo_del_socio(
    monkeypatch: pytest.MonkeyPatch,
    api_prueba: FastAPI,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    entorno: EntornoCorreo = entorno_correo(monkeypatch, api_prueba, session, con_smtp_=True)
    await habilitar_canal_correo(session, admin.id)
    socio = await socio_con_correo(session)
    salida = await crear_cuenta(session, socio, admin.id, settings=entorno.settings)
    assert salida.email_sent is True and salida.activation_url is None
    (mensaje,) = entorno.smtp.mensajes
    assert mensaje["To"] == CORREO
    assert "/restablecer/" in mensaje.get_content()


async def test_el_enlace_y_el_correo_no_salen_en_los_logs(
    caplog: pytest.LogCaptureFixture,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    bus_listo: Keyring,
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    with caplog.at_level(logging.DEBUG):
        salida = await crear_cuenta(session, socio, admin.id)
    texto = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert salida.activation_url is not None
    token = salida.activation_url.rsplit("/", 1)[1]
    assert token not in texto and CORREO not in texto and "/restablecer/" not in texto


async def test_auth_users_email_queda_nulo_y_la_auditoria_no_lleva_el_correo_ni_el_hash(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await socio_con_correo(session)
    salida = await crear_cuenta(session, socio, admin.id)
    filas = await filas_auditoria(session, "auth.users", salida.user_id)
    insercion = next(f for f in filas if f["action"] == "insert")
    assert insercion["after"]["email"] is None and CORREO not in str(filas)
    assert insercion["after"]["password_hash"] in (None, "***")
    usuario = await session.get(User, salida.user_id)
    assert usuario is not None and usuario.email is None
