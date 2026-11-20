"""`auth/login_email.py` (S10-A2, S10-D26, S10-D73; H-2). Rojo A2.

`seal` y `find_member_user`: el correo de una cuenta `member` se cifra con la clase
`auth.login_email` (`aad` = id del usuario) y se busca por su índice ciego, siempre bajo
`actor_scope(SYSTEM_USER_ID)`. La puerta de descifrado solo admite `auth_link` y `self`.
"""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import Keyring, configure_keyring
from app.modules.auth import login_email
from app.modules.auth.models import User
from tests.factories.users import make_user
from tests.members._apoyo import operaciones

CORREO = "Socia.Prueba@Correo.CO"
NORMAL = "socia.prueba@correo.co"


@pytest.fixture
def listo(bus_listo: Keyring) -> Keyring:
    return bus_listo


def test_seal_cifra_el_correo_normalizado_con_el_id_como_aad(listo: Keyring) -> None:
    uid = uuid4()
    with actor_scope(SYSTEM_USER_ID):
        blob, idx = login_email.seal(uid, f"  {CORREO} ")
        assert blob.startswith("apx1.") and NORMAL not in blob
        assert len(idx) == 64
        assert idx == login_email.blind_index_of(CORREO)
        assert bus.decrypt(blob, bus.aad_for(uid)).decode() == NORMAL


def test_el_blob_no_abre_con_el_aad_de_otro_usuario(listo: Keyring) -> None:
    with actor_scope(SYSTEM_USER_ID):
        blob, _ = login_email.seal(uuid4(), CORREO)
        with pytest.raises(CryptoError):
            bus.decrypt(blob, bus.aad_for(uuid4()))


async def test_find_member_user_busca_por_indice_sin_importar_mayusculas(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = await make_user(session, role="member", email=CORREO)
    encontrado = await login_email.find_member_user(session, "  socia.prueba@CORREO.co")
    assert encontrado is not None and encontrado.id == socio.id
    assert await login_email.find_member_user(session, "otra@correo.co") is None


async def test_find_member_user_ignora_al_personal_y_a_las_cuentas_borradas(
    session: AsyncSession, listo: Keyring
) -> None:
    from datetime import UTC, datetime

    await make_user(session, role="coach", email=NORMAL)
    assert await login_email.find_member_user(session, NORMAL) is None
    await make_user(session, role="member", email=CORREO, deleted_at=datetime.now(UTC))
    assert await login_email.find_member_user(session, NORMAL) is None


async def test_find_member_user_deja_una_fila_index_atribuida_al_tecnico(
    session: AsyncSession, listo: Keyring
) -> None:
    await make_user(session, role="member", email=CORREO)
    antes = await operaciones(session, verb="index", data_class="auth.login_email")
    assert await login_email.find_member_user(session, CORREO) is not None
    await session.commit()
    despues = await operaciones(session, verb="index", data_class="auth.login_email")
    nuevas = despues[len(antes) :]
    assert sum(f["count"] for f in nuevas) == 1
    assert {f["user_id"] for f in nuevas} == {SYSTEM_USER_ID}


async def test_con_el_custodio_sellado_no_encuentra_y_no_registra_el_correo(
    session: AsyncSession, listo: Keyring, caplog: pytest.LogCaptureFixture
) -> None:
    await make_user(session, role="member", email=CORREO)
    configure_keyring(None)
    with caplog.at_level(logging.DEBUG):
        assert await login_email.find_member_user(session, CORREO) is None
    assert NORMAL not in caplog.text and CORREO not in caplog.text


async def test_la_puerta_de_descifrado_solo_admite_auth_link_y_self(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = await make_user(session, role="member", email=CORREO)
    with actor_scope(SYSTEM_USER_ID):
        assert login_email._decrypt_login_email(socio, "self") == NORMAL
        assert login_email._decrypt_login_email(socio, "auth_link") == NORMAL
        for malo in ("reveal", "export", "notify", "mask"):
            with pytest.raises(ValueError):
                login_email._decrypt_login_email(socio, malo)  # type: ignore[arg-type]
    await session.commit()
    propositos = {
        f["purpose"] for f in await operaciones(session, verb="decrypt", record_id=socio.id)
    }
    assert propositos == {"self", "auth_link"}


async def test_la_cuenta_del_personal_no_lleva_blob(session: AsyncSession) -> None:
    coach = await make_user(session, role="coach")
    assert isinstance(coach, User) and coach.email_cipher is None and coach.email_idx is None
