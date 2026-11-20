"""`auth.service.revoke_sessions_for_member` (S10-A1, M-1, S10-D25). Rojo A1.

Revoca todos los refresh vivos de la cuenta `member` del socio y fija `tokens_valid_after`
(`revoke_all`); deja una fila de auditoría `SessionsRevoked` con `reason = "member_deleted"`
atribuida a quien da de baja. Un socio sin cuenta da 0 y no escribe nada; las cuentas de otros
socios y del personal no se tocan.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.security import hash_opaque_token, new_opaque_token
from app.modules.auth import service
from app.modules.auth.models import RefreshToken
from tests.auth._cuentas import fila_usuario, filas_auditoria, filas_refresh
from tests.factories.users import make_user

ADMIN = uuid4()


async def _refresh(session: AsyncSession, user_id: UUID, reloj: FrozenClock) -> None:
    ahora = reloj.now_utc()
    with actor_scope(SYSTEM_USER_ID):
        session.add(
            RefreshToken(
                user_id=user_id,
                token_hash=hash_opaque_token(new_opaque_token()),
                expires_at=ahora + timedelta(days=7),
                family_started_at=ahora,
                created_by=SYSTEM_USER_ID,
            )
        )
        await session.flush()
        await session.commit()


async def _revocar(session: AsyncSession, socio: UUID) -> int:
    session.expunge_all()
    with actor_scope(ADMIN):
        revocadas = await service.revoke_sessions_for_member(session, socio)
        await session.commit()
    return revocadas


async def test_revoca_los_refresh_vivos_y_fija_tokens_valid_after(
    session: AsyncSession, reloj: FrozenClock
) -> None:
    socio = uuid4()
    cuenta = await make_user(session, role="member", member_id=socio)
    await _refresh(session, cuenta.id, reloj)
    await _refresh(session, cuenta.id, reloj)
    reloj.set(reloj.now_utc() + timedelta(minutes=5))
    assert await _revocar(session, socio) == 2
    assert all(f.revoked_at is not None for f in await filas_refresh(session, cuenta.id))
    assert (await fila_usuario(session, cuenta.id))["tokens_valid_after"] is not None


async def test_deja_una_fila_de_auditoria_atribuida_a_quien_da_de_baja(
    session: AsyncSession, reloj: FrozenClock
) -> None:
    socio = uuid4()
    cuenta = await make_user(session, role="member", member_id=socio)
    await _refresh(session, cuenta.id, reloj)
    await _revocar(session, socio)
    eventos = [
        f
        for f in await filas_auditoria(session, "auth.users", cuenta.id)
        if (f["after"] or {}).get("event") == "SessionsRevoked"
    ]
    assert len(eventos) == 1
    assert eventos[0]["after"] == {
        "event": "SessionsRevoked",
        "reason": "member_deleted",
        "revoked": 1,
    }
    assert eventos[0]["user_id"] == ADMIN


async def test_un_socio_sin_cuenta_da_cero_y_no_escribe(session: AsyncSession) -> None:
    assert await _revocar(session, uuid4()) == 0


async def test_no_toca_las_sesiones_de_otro_socio(
    session: AsyncSession, reloj: FrozenClock
) -> None:
    socio, otro = uuid4(), uuid4()
    cuenta = await make_user(session, role="member", member_id=socio)
    ajena = await make_user(session, role="member", member_id=otro)
    await _refresh(session, cuenta.id, reloj)
    await _refresh(session, ajena.id, reloj)
    assert await _revocar(session, socio) == 1
    (fila_ajena,) = await filas_refresh(session, ajena.id)
    assert fila_ajena.revoked_at is None
    assert (await fila_usuario(session, ajena.id))["tokens_valid_after"] is None


async def test_sin_actor_falla_y_no_revoca(session: AsyncSession, reloj: FrozenClock) -> None:
    from app.core.context import MissingActorError

    socio = uuid4()
    cuenta = await make_user(session, role="member", member_id=socio)
    await _refresh(session, cuenta.id, reloj)
    session.expunge_all()
    with pytest.raises(MissingActorError):
        await service.revoke_sessions_for_member(session, socio)
    await session.rollback()
    (fila,) = await filas_refresh(session, cuenta.id)
    assert fila.revoked_at is None
