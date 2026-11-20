"""Puerto `MemberPort` de `auth`, lado `members` (S10-A1, S10-D12, S10-D25, S10-D74). Rojo A1.

`members.service.member_port_impl` implementa el puerto que `auth` define:
- `login_email`: el correo descifrado por `contact_for_notification(..., "auth_link",
  fields={"email"})`: una fila `decrypt` de `member.email` y una `reveal` con propósito
  `auth_link`; nunca el teléfono. Un socio dado de baja o inexistente da `exists = False` sin
  descifrar; sin correo, `exists = True` y `email = None`.
- `is_alive`: existe y no está dado de baja.
- `names`: «Nombre Apellido» por lote y sin descifrar (los dados de baja también; los
  inexistentes no aparecen).
- Al dar de baja un socio se cierran las sesiones de su cuenta (M-1).
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import SYSTEM_USER_ID, actor_scope, batch_scope
from app.core.crypto.keyring import Keyring
from app.core.security import hash_opaque_token, new_opaque_token
from app.modules.auth.models import RefreshToken
from app.modules.members import service
from tests.auth._cuentas import fila_usuario, filas_refresh
from tests.factories.members import KNOWN, make_member
from tests.factories.users import make_user
from tests.members._apoyo import auditoria_del_socio, operaciones

CORREO = KNOWN["email"]
puerto = service.member_port_impl


@pytest.fixture
def listo(bus_listo: Keyring, reloj: FrozenClock) -> Keyring:
    return bus_listo


async def _correo(session: AsyncSession, socio: UUID) -> tuple[bool, str | None]:
    session.expunge_all()
    with actor_scope(SYSTEM_USER_ID), batch_scope(uuid4()):
        login = await puerto.login_email(session, socio)
        await session.commit()
    return login.exists, login.email


async def test_login_email_devuelve_el_correo_con_una_fila_reveal_auth_link(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = (await make_member(session)).id
    assert await _correo(session, socio) == (True, CORREO)
    revelados = await auditoria_del_socio(session, socio, "reveal")
    assert [f["after"] for f in revelados] == [{"field": "email", "purpose": "auth_link"}]
    descifrados = await operaciones(session, verb="decrypt", record_id=socio)
    assert [f["data_class"] for f in descifrados] == ["member.email"]


async def test_un_socio_de_baja_o_inexistente_no_existe_y_no_descifra(
    session: AsyncSession, listo: Keyring
) -> None:
    baja = (await make_member(session)).id
    with actor_scope(SYSTEM_USER_ID):
        await service.deactivate(session, baja)
        await session.commit()
    assert await _correo(session, baja) == (False, None)
    assert await _correo(session, uuid4()) == (False, None)
    assert await operaciones(session, verb="decrypt", record_id=baja) == []
    assert await auditoria_del_socio(session, baja, "reveal") == []


async def test_un_socio_sin_correo_existe_con_email_nulo(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = (await make_member(session, email=None)).id
    assert await _correo(session, socio) == (True, None)
    assert await auditoria_del_socio(session, socio, "reveal") == []


async def test_is_alive_distingue_vivo_baja_e_inexistente(
    session: AsyncSession, listo: Keyring
) -> None:
    vivo = (await make_member(session)).id
    baja = (await make_member(session, document="1000000001")).id
    with actor_scope(SYSTEM_USER_ID):
        await service.deactivate(session, baja)
        await session.commit()
    assert await puerto.is_alive(session, vivo) is True
    assert await puerto.is_alive(session, baja) is False
    assert await puerto.is_alive(session, uuid4()) is False


async def test_names_resuelve_por_lote_sin_descifrar(session: AsyncSession, listo: Keyring) -> None:
    ana = (await make_member(session, first_name="Ana", last_name="Ríos")).id
    luis = (
        await make_member(session, first_name="Luis", last_name="Paz", document="1000000002")
    ).id
    ausente = uuid4()
    nombres = await puerto.names(session, [ana, luis, ausente, ana])
    assert nombres == {ana: "Ana Ríos", luis: "Luis Paz"}
    assert await puerto.names(session, []) == {}
    assert await operaciones(session, verb="decrypt", record_id=ana) == []
    assert await auditoria_del_socio(session, ana, "reveal") == []


async def test_names_incluye_a_los_dados_de_baja(session: AsyncSession, listo: Keyring) -> None:
    socio = (await make_member(session, first_name="Eva", last_name="Sol")).id
    with actor_scope(SYSTEM_USER_ID):
        await service.deactivate(session, socio)
        await session.commit()
    assert await puerto.names(session, [socio]) == {socio: "Eva Sol"}


async def test_dar_de_baja_al_socio_cierra_las_sesiones_de_su_cuenta(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = (await make_member(session)).id
    cuenta = await make_user(session, role="member", member_id=socio)
    with actor_scope(SYSTEM_USER_ID):
        session.add(
            RefreshToken(
                user_id=cuenta.id,
                token_hash=hash_opaque_token(new_opaque_token()),
                expires_at=reloj.now_utc() + timedelta(days=7),
                family_started_at=reloj.now_utc(),
                created_by=SYSTEM_USER_ID,
            )
        )
        await session.flush()
        await session.commit()
    reloj.set(reloj.now_utc() + timedelta(minutes=1))
    session.expunge_all()
    with actor_scope(SYSTEM_USER_ID):
        await service.deactivate(session, socio)
        await session.commit()
    (fila,) = await filas_refresh(session, cuenta.id)
    assert fila.revoked_at is not None
    assert (await fila_usuario(session, cuenta.id))["tokens_valid_after"] is not None


async def test_dar_de_baja_a_un_socio_sin_cuenta_sigue_funcionando(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = (await make_member(session)).id
    with actor_scope(SYSTEM_USER_ID):
        await service.deactivate(session, socio)
        await session.commit()
    assert await puerto.is_alive(session, socio) is False
