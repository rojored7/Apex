"""Correo de acceso de las cuentas `member` (S10-A2; S10-D22, S10-D26, S10-D73; H-2). Privado del
módulo (`PRIVATE_HELPERS`); se usa a través de `auth.service`.

Una cuenta `member` no guarda su correo en claro (regla 5 del bus): `auth.users.email_cipher` lleva
el blob de la clase `auth.login_email` (`aad` = id del usuario) y `email_idx` su índice ciego.

- `blind_index_of(correo)` y `seal(user_id, correo)`: el índice y el par `(blob, índice)` del correo
  normalizado (minúsculas y sin espacios). La fila `User` suele sellarse sola por el ORM
  (`Secret.from_plain`); `seal` es para quien necesita el blob suelto.
- `find_member_user(session, correo)`: la cuenta `member` viva con ese índice, siempre dentro de
  `actor_scope(SYSTEM_USER_ID)` (S10-D73): antes de autenticar, y en `forgot_deliver` en segundo
  plano, no hay actor y la fila `index` de `crypto_ops` lo exige. Un correo inexistente no
  confirma nada: la fila `index` se descarta con el rollback. Con el custodio sellado no se puede
  calcular el índice: devuelve `None` con una línea de log SIN el correo (S10-D26); con
  `strict=True` el error del bus se propaga (comprobaciones de unicidad).
- `member_account_exists` y `member_account_id`: para `email_taken` y el CLI, sin pagar el bus si
  no existe ninguna cuenta `member`.
- `_decrypt_login_email(user, purpose)`: la CUARTA puerta de `types.reveal` del sistema y la única
  de `auth` (`test_reveal_single_door.py`): propósitos `auth_link` (el correo del enlace, en
  segundo plano) y `self` (el socio lee su propio correo en `GET /auth/me`). Deja una fila
  `decrypt` con ese propósito.
- `destination(user)`: el correo al que se envía algo a esa cuenta (el del personal, o el cifrado
  descifrado con `auth_link`).
"""

from __future__ import annotations

import logging
from typing import Final, Literal, get_args
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus, types
from app.core.crypto.errors import CryptoError
from app.modules.auth.models import User
from app.modules.auth.rules import normalize_login_email

logger = logging.getLogger("app.auth")

DATA_CLASS: Final = "auth.login_email"
EMAIL_FIELD: Final = "email_cipher"
LoginEmailPurpose = Literal["auth_link", "self"]
PURPOSES: Final[frozenset[str]] = frozenset(get_args(LoginEmailPurpose))
INDEX_PREFIX: Final = "idx:"
"""Prefijo de las claves de las cubetas de cuenta de un socio (`idx:<hex>`, S10-D76)."""


def blind_index_of(correo: str) -> str:
    """Índice ciego del correo normalizado; deja una fila `index` atribuida al actor vigente."""
    return bus.blind_index(DATA_CLASS, normalize_login_email(correo))


def seal(user_id: UUID, correo: str) -> tuple[str, str]:
    """`(blob, índice)` del correo normalizado con `aad` = `user_id` (filas `encrypt` e `index`)."""
    normal = normalize_login_email(correo)
    blob = bus.encrypt(DATA_CLASS, normal.encode("utf-8"), bus.aad_for(user_id), record_id=user_id)
    return blob, bus.blind_index(DATA_CLASS, normal, record_id=user_id)


async def find_member_user(
    session: AsyncSession, correo: str, *, strict: bool = False
) -> User | None:
    """La cuenta `member` viva con ese correo (por índice), o `None`; ver el módulo."""
    with actor_scope(SYSTEM_USER_ID):
        try:
            indice = blind_index_of(correo)
        except CryptoError as error:
            if strict:
                raise
            logger.warning(
                "búsqueda de cuentas de socio omitida: no hay índice",
                extra={"codigo": error.code},
            )
            return None
        return await session.scalar(
            select(User)
            .where(
                User.email_idx == indice,
                User.role == "member",
                User.deleted_at.is_(None),
                User.id != SYSTEM_USER_ID,
            )
            .execution_options(populate_existing=True)
        )


async def member_account_exists(session: AsyncSession) -> bool:
    """¿Hay alguna cuenta `member` viva? Evita pagar el bus donde no puede haber choque."""
    return bool(
        await session.scalar(
            select(exists().where(User.role == "member", User.deleted_at.is_(None)))
        )
    )


async def member_account_id(session: AsyncSession, correo: str) -> UUID | None:
    """Id de la cuenta `member` viva con ese correo; sin cuentas `member` no toca el bus. Con el
    custodio sellado el error se propaga (503): una comprobación de unicidad no puede asumir."""
    if not await member_account_exists(session):
        return None
    usuario = await find_member_user(session, correo, strict=True)
    return None if usuario is None else usuario.id


def _decrypt_login_email(user: User, purpose: LoginEmailPurpose) -> str:
    """La cuarta puerta de `types.reveal` (S10-D26): el correo de acceso de una cuenta `member`."""
    if purpose not in PURPOSES:
        raise ValueError("propósito no admitido para el correo de acceso")
    valor = types.reveal(user, EMAIL_FIELD, purpose)
    if not isinstance(valor, str):
        raise CryptoError("blob_invalid", "la cuenta no tiene correo de acceso cifrado")
    return valor


def destination(user: User) -> str:
    """Correo al que se escribe a la cuenta: el del personal o el cifrado (`auth_link`)."""
    if user.email is not None:
        return user.email
    return _decrypt_login_email(user, "auth_link")


def own_email(user: User) -> str:
    """El correo propio de la cuenta para `GET /auth/me` (el del socio, con propósito `self`)."""
    if user.email is not None:
        return user.email
    return _decrypt_login_email(user, "self")
