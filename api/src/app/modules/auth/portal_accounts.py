"""Cuenta de portal del socio (S10-A3, US-185; S10-D26, S10-D28; L-1, H-2). Privado del módulo
(`PRIVATE_HELPERS`); se usa a través de `auth.service`.

- `create_portal_account`: crea la cuenta `member` de un socio vivo, sin contraseña, y le manda el
  enlace de activación. Orden (el de `core/locks.py`): `lock_member` ANTES de cualquier flush
  auditado y, dentro del candado, se vuelve a comprobar que el socio sigue vivo (MEDIUM de A1: sin
  esto una baja concurrente dejaría una cuenta nacida después de la baja; la baja, si llega
  después, revoca la cuenta recién creada). Luego: cuenta existente (409 `existing_id`), correo
  del socio por el puerto `MemberPort` (una fila `reveal` con `auth_link` y solo el correo;
  sin correo, 422), unicidad del correo contra el personal y contra otros socios con el MISMO
  candado de transacción por correo que `users.id_taken_by` (no hay carrera personal-socio), y el
  alta. El correo viaja cifrado: `auth.users.email` queda nulo (S10-D26).
- El correo de activación sale directo con texto fijo (N-36), DESPUÉS de confirmar el alta (sin
  retener los candados durante el SMTP). `activation_url` solo viaja si el
  correo no salió (S10-D28; L-1) y nunca se registra: los logs llevan ids, nunca el correo ni el
  enlace.
- `portal_account_status`: `none`, `invited`, `active` o `locked` para la ficha del socio; no
  descifra nada.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final, NoReturn
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.core.clock import current_clock
from app.core.config import Settings
from app.core.crypto.secret import Secret
from app.core.db import violated_constraint
from app.core.locks import lock_member
from app.modules.auth import mail_texts, rules, tokens, users
from app.modules.auth.events import UserCreated
from app.modules.auth.exceptions import (
    EmailTaken,
    PortalAccountExists,
    PortalEmailMissing,
    PortalMemberNotFound,
)
from app.modules.auth.member_port import member_port
from app.modules.auth.models import User
from app.modules.auth.rules import normalize_login_email, user_status
from app.modules.auth.schemas import PortalAccountOut, PortalAccountState, PortalAccountStatusOut

logger = logging.getLogger("app.auth")

MEMBER_ACCOUNT_INDEX: Final = "uq_users_member_id_alive"

# Los cinco estados de `user_status` que una cuenta viva puede tener, en los cuatro de la ficha.
# `inactive` no puede entrar y el panel lo ve como bloqueada; `deleted` no llega (solo se leen
# cuentas vivas).
_STATE_OF: Final[dict[str, PortalAccountState]] = {
    "pending_activation": "invited",
    "active": "active",
    "locked": "locked",
    "inactive": "locked",
}


async def _live_account(session: AsyncSession, member_id: UUID) -> User | None:
    return await session.scalar(
        select(User)
        .where(User.role == "member", User.member_id == member_id, User.deleted_at.is_(None))
        .execution_options(populate_existing=True)
    )


async def _member_email(session: AsyncSession, member_id: UUID) -> str:
    """El correo normalizado del socio para su cuenta; ver `create_portal_account` por el orden.
    Toma el candado de transacción del correo al comprobar que nadie más lo usa."""
    puerto = member_port()
    if not await puerto.is_alive(session, member_id):  # dentro del candado: la baja no se cuela
        raise PortalMemberNotFound()
    existente = await _live_account(session, member_id)
    if existente is not None:
        raise PortalAccountExists(existing_id=existente.id)
    login = await puerto.login_email(session, member_id)
    if not login.exists:
        raise PortalMemberNotFound()
    if login.email is None or not login.email.strip():
        raise PortalEmailMissing(field="email")
    correo = normalize_login_email(login.email)
    ocupado = await users.id_taken_by(session, correo)
    if ocupado is not None:
        raise EmailTaken(field="email", existing_id=ocupado)
    return correo


async def _insert_account(session: AsyncSession, member_id: UUID, correo: str, by: UUID) -> User:
    usuario = User(
        email=None,
        email_cipher=Secret.from_plain(correo),
        password_hash=None,
        role="member",
        member_id=member_id,
        is_active=True,
        must_change_password=False,
        created_by=by,
    )
    try:
        async with session.begin_nested():
            session.add(usuario)
            await session.flush()
    except IntegrityError as error:
        await _raise_conflict(session, error, member_id)  # siempre lanza
    return usuario


async def create_portal_account(
    session: AsyncSession,
    member_id: UUID,
    *,
    by: UUID,
    front_base_url: str,
    settings: Settings | None = None,
) -> PortalAccountOut:
    """US-185: la cuenta de portal del socio; ver el módulo. Errores: `PortalMemberNotFound`
    (404), `PortalAccountExists` (409), `PortalEmailMissing` (422) y `EmailTaken` (409).
    Confirma la transacción por su cuenta antes de enviar el correo: no se compone con otras
    escrituras en la misma transacción."""
    await lock_member(session, member_id)  # primero y antes del primer flush auditado
    correo = await _member_email(session, member_id)
    usuario = await _insert_account(session, member_id, correo, by)
    # S5-D239: la configuración se lee ANTES del token y sin `except`: un error de base se propaga.
    remitente = await mail_texts.email_sender_name(session, settings) if settings else None
    claro, fila = await tokens.issue_one_time_token(
        session, usuario.id, "activate", now=current_clock().now_utc()
    )
    await events.emit(UserCreated(user_id=usuario.id, role="member", by=by), session)
    logger.info(
        "cuenta de portal creada",
        extra={"user_id": str(usuario.id), "member_id": str(member_id)},
    )
    url = rules.activation_url(front_base_url, claro)
    user_id, expires_at = usuario.id, fila.expires_at  # antes del commit: expira los atributos
    # El alta (cuenta, token y auditoría) se confirma ANTES del envío: así se sueltan `lock_member`
    # y el candado por correo y un SMTP lento (tope `AUTH_MAIL_TIMEOUT_S`) no los retiene. La
    # respuesta sigue llevando `email_sent`; si el envío falla, la cuenta ya existe y el enlace
    # viaja en `activation_url`. Tras el commit solo se toca la red, nunca la sesión.
    await session.commit()
    # `shield`: si el cliente corta la conexión durante el SMTP, el envío termina igual (la cuenta
    # ya está confirmada y el admin puede usar `resend-link`).
    enviado = await asyncio.shield(
        users.send_activation_mail(settings, remitente, to=correo, url=url)
    )
    return PortalAccountOut(
        user_id=user_id,
        status="invited",
        email_sent=enviado,
        activation_url=None if enviado else url,
        expires_at=expires_at,
    )


async def _raise_conflict(
    session: AsyncSession, error: IntegrityError, member_id: UUID
) -> NoReturn:
    """Respaldo de la carrera: el índice único decide si el candado no la evitó."""
    restriccion = violated_constraint(error)
    if restriccion == MEMBER_ACCOUNT_INDEX:
        ganador = await _live_account(session, member_id)
        raise PortalAccountExists(existing_id=None if ganador is None else ganador.id) from None
    if restriccion == users.EMAIL_IDX_ALIVE_INDEX:
        raise EmailTaken(field="email") from None
    raise error


async def portal_account_status(session: AsyncSession, member_id: UUID) -> PortalAccountStatusOut:
    """La cuenta viva del socio y su estado; sin cuenta, `none` si el socio está vivo y 404 si no
    (el socio de baja que conserva su cuenta sí la muestra)."""
    cuenta = await _live_account(session, member_id)
    if cuenta is not None:
        return PortalAccountStatusOut(status=_STATE_OF[user_status(cuenta)], user_id=cuenta.id)
    if not await member_port().is_alive(session, member_id):
        raise PortalMemberNotFound()
    return PortalAccountStatusOut(status="none", user_id=None)
