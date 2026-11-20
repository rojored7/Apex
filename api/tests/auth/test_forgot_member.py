"""`forgot_deliver` de una cuenta `member` (S10-A2, S10-D26, S10-D73). Rojo A2.

La búsqueda corre por índice dentro de `actor_scope(SYSTEM_USER_ID)` (en segundo plano no hay
actor): no falla por actor. El correo sale al destino DESCIFRADO con propósito `auth_link` y el
token `reset` queda emitido. Un socio pendiente de activación no recibe nada.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, current_actor
from app.core.crypto.keyring import Keyring
from app.modules.auth import links
from tests.auth._correos import EntornoCorreo, entorno_correo, habilitar_canal_correo
from tests.auth._cuentas import tokens_de
from tests.conftest import CLAVE_PRUEBA, CrearUsuario
from tests.members._apoyo import operaciones

CORREO = "socia.olvido@correo.co"


@pytest.fixture
async def entorno(
    monkeypatch: pytest.MonkeyPatch,
    api_prueba: FastAPI,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    bus_listo: Keyring,
) -> EntornoCorreo:
    admin = await usuario_real("admin")
    nuevo = entorno_correo(monkeypatch, api_prueba, session, con_smtp_=True)
    await habilitar_canal_correo(session, admin.id)
    return nuevo


async def test_un_socio_recibe_el_enlace_en_su_correo_descifrado(
    entorno: EntornoCorreo, session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member", email=CORREO, password=CLAVE_PRUEBA)
    assert current_actor.get() is None  # segundo plano: sin actor
    await links.forgot_deliver(
        f"  {CORREO.upper()} ", session_factory=entorno.fabrica, settings=entorno.settings
    )
    (mensaje,) = entorno.smtp.mensajes
    assert mensaje["To"] == CORREO
    (fila,) = await tokens_de(session, socio.id)
    assert fila.purpose == "reset" and fila.used_at is None
    await session.commit()
    usos = await operaciones(session, verb="decrypt", record_id=socio.id)
    assert {f["purpose"] for f in usos} == {"auth_link"}
    indices = await operaciones(session, verb="index", data_class="auth.login_email")
    assert SYSTEM_USER_ID in {f["user_id"] for f in indices}


async def test_un_correo_de_socio_inexistente_no_envia_ni_falla(
    entorno: EntornoCorreo,
) -> None:
    await links.forgot_deliver(
        "nadie@correo.co", session_factory=entorno.fabrica, settings=entorno.settings
    )
    assert entorno.smtp.mensajes == []


async def test_un_socio_pendiente_de_activacion_no_recibe_reset(
    entorno: EntornoCorreo, session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member", email=CORREO, password=None)
    await links.forgot_deliver(CORREO, session_factory=entorno.fabrica, settings=entorno.settings)
    assert entorno.smtp.mensajes == [] and await tokens_de(session, socio.id) == []
