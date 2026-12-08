"""Reglas puras de sesión (S2-B2; S2-D4, privado del módulo auth: solo los archivos de auth lo
importan; regla `private_helper`).

- `user_status` (S2-D1, precedencia `deleted > locked > inactive > pending_activation >
  active`) y su espejo SQL `status_filter`.
- `account_may_authenticate` y su espejo SQL `AUTH_FILTER` (M-7): el único predicado de
  "esta cuenta puede autenticarse", usado por el cargador, login y refresh. El usuario técnico
  (`SYSTEM_USER_ID`, N-15) queda fuera por id, no solo por `is_active = false`.
- `is_refresh_usable` (vigente, no revocado, familia de menos de `absolute_ttl` y cuenta que
  puede autenticarse), `is_reuse` (rotado y fuera de la gracia de M-2) y `should_auto_lock`
  (S2-D10, H-4: el último admin activo nunca se bloquea).
- `AuthPolicy`: los parámetros de sesión salidos de `Settings` (`cookies.policy_from`).

S2-B3 (US-045, US-046, US-047):
- `validate_password_policy(password, *, current_hash=None, field="password")`: la política de
  `core.security` (L-5: `too_long` en 129, `too_short`, `too_common`) traducida a `AuthError`
  422 `weak_password` con el `field` pedido (`new_password` en cambio y reset); con
  `current_hash`, la nueva debe ser distinta de la actual.
- `activation_url(base_url, token)`: `<FRONT_BASE_URL>/restablecer/<token>` (blueprint 7.2);
  `ACTIVATE_TTL` (72 h) y `RESET_TTL` (1 h).
- `user_row(user, *, active_sessions)` y `user_out(user)`: las salidas con `status` calculado
  por `user_status`; nunca llevan `password_hash`.

S2-B4 (US-048, US-052): `is_one_time_token_usable(token, user, now)` (S2-D40) y
`link_purpose_for(user)`.

S2-B5 (US-049, US-050): `would_remove_last_admin(active_admin_ids, target_id, *, new_role,
deleting)` y `lock_precondition(user, by_id, *, is_last_admin)` (orden fijo de errores:
`CannotLockSelf`, `AlreadyLocked`, `LastAdmin`).

Revisión Python H1: `normalize_login_email` y `truncate` (antes en `service.py`), compartidas
por `sessions.py`, `users.py` y `links.py`. `escape_like` se movió a `core/search.py` (H3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_

from app.core.context import SYSTEM_USER_ID
from app.core.security import WeakPasswordError, verify_password
from app.core.security import validate_password_policy as core_password_policy
from app.modules.auth.exceptions import AlreadyLocked, AuthError, CannotLockSelf, LastAdmin
from app.modules.auth.models import OneTimeToken, RefreshToken, User
from app.modules.auth.schemas import Role, UserOut, UserRow, UserStatus

ACTIVATE_TTL: Final = timedelta(hours=72)
RESET_TTL: Final = timedelta(hours=1)
RESET_PATH: Final = "/restablecer/"


@dataclass(frozen=True, kw_only=True)
class AuthPolicy:
    """Parámetros de sesión (valores de `Settings`; E5, S2-D10, M-2, M-6, L-4)."""

    access_ttl_s: int
    refresh_ttl: timedelta
    refresh_absolute_ttl: timedelta
    reuse_grace: timedelta
    account_limit: int
    account_window_s: int
    account_global_limit: int
    account_global_window_s: int
    lock_after: int
    member_lock_minutes: int
    min_duration_ms: int


def user_status(user: User) -> UserStatus:
    """Estado calculado con la precedencia de S2-D1."""
    if user.deleted_at is not None:
        return "deleted"
    if user.locked_at is not None:
        return "locked"
    if not user.is_active:
        return "inactive"
    if user.password_hash is None:
        return "pending_activation"
    return "active"


_VIVO = User.deleted_at.is_(None)
_SIN_BLOQUEO = User.locked_at.is_(None)
_ACTIVO = User.is_active.is_(True)
_CON_HASH = User.password_hash.is_not(None)


def status_filter(status: UserStatus) -> ColumnElement[bool]:
    """Espejo SQL de `user_status`: la misma precedencia, una condición por estado."""
    if status == "deleted":
        return User.deleted_at.is_not(None)
    if status == "locked":
        return and_(_VIVO, User.locked_at.is_not(None))
    if status == "inactive":
        return and_(_VIVO, _SIN_BLOQUEO, User.is_active.is_(False))
    if status == "pending_activation":
        return and_(_VIVO, _SIN_BLOQUEO, _ACTIVO, User.password_hash.is_(None))
    return and_(_VIVO, _SIN_BLOQUEO, _ACTIVO, _CON_HASH)


def account_may_authenticate(user: User) -> bool:
    """El único predicado de `puede autenticarse` (M-7); espejo de `AUTH_FILTER`."""
    return user.id != SYSTEM_USER_ID and user_status(user) == "active"


# Espejo SQL de `account_may_authenticate` (M-7).
AUTH_FILTER: ColumnElement[bool] = and_(User.id != SYSTEM_USER_ID, status_filter("active"))


def member_lock_expired(user: User, now: datetime, *, lock_after: int, lock_minutes: int) -> bool:
    """SEC-M1 (S10-D106): el bloqueo POR FALLOS de una cuenta `member` caduca a `lock_minutes`.

    Solo cuenta como bloqueo por fallos el que dejó `failed_login_count >= lock_after`: el de un
    admin (`lock`) no suma fallos y no caduca, y mientras la cuenta sigue bloqueada el contador de
    un socio no avanza (`sessions._register_failure`), así que un atacante no puede convertir un
    bloqueo manual en uno que caduca. El personal no caduca nunca (S2-D10)."""
    return (
        user.role == "member"
        and user.deleted_at is None
        and user.locked_at is not None
        and user.failed_login_count >= lock_after
        and now >= user.locked_at + timedelta(minutes=lock_minutes)
    )


def is_active_admin(user: User) -> bool:
    """Admin que puede autenticarse."""
    return user.role == "admin" and account_may_authenticate(user)


def should_auto_lock(failed_count: int, lock_after: int, *, is_last_admin: bool) -> bool:
    """S2-D10: bloquear a los `lock_after` fallos, nunca al último admin activo."""
    return not is_last_admin and failed_count >= lock_after


def is_refresh_usable(
    token: RefreshToken, user: User, now: datetime, *, absolute_ttl: timedelta
) -> bool:
    """Refresh vigente, sin revocar, de una familia joven y de una cuenta activa."""
    return (
        token.revoked_at is None
        and now < token.expires_at
        and now < token.family_started_at + absolute_ttl
        and account_may_authenticate(user)
    )


def is_reuse(token: RefreshToken, now: datetime, grace: timedelta) -> bool:
    """Un refresh rotado (con sucesor) usado de nuevo fuera de la gracia. Cerrado por logout
    (sin `replaced_by_id`) nunca es reuso; dentro de la gracia es concurrencia benigna (M-2)."""
    return (
        token.revoked_at is not None
        and token.replaced_by_id is not None
        and now - token.revoked_at >= grace
    )


# S2-B3 · contraseñas, enlaces y salidas ------------------------------------------------


def validate_password_policy(
    password: str, *, current_hash: str | None = None, field: str = "password"
) -> None:
    """N-10 y L-5: `too_long` (129), `too_short`, `too_common`, en ese orden, y luego (con
    `current_hash`) distinta de la actual. La igualdad cuesta un argon2: solo se revisa si la
    longitud y la lista ya pasaron. El mensaje nunca repite la contraseña."""
    try:
        core_password_policy(password)
    except WeakPasswordError as error:
        raise AuthError(
            "weak_password", "La contraseña es demasiado débil.", field=field
        ) from error
    if current_hash is not None and verify_password(current_hash, password):
        raise AuthError(
            "weak_password", "La contraseña nueva debe ser distinta de la actual.", field=field
        )


def activation_url(base_url: str, token: str) -> str:
    """`<base sin barras finales>/restablecer/<token>`; el token es base64url y no se escapa."""
    return f"{base_url.rstrip('/')}{RESET_PATH}{token}"


def user_row(user: User, *, active_sessions: int) -> UserRow:
    """La fila de `GET /users` (sin `password_hash`)."""
    return UserRow(
        id=user.id,
        email=user.email,
        role=user.role,
        status=user_status(user),
        member_id=user.member_id,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        active_sessions=active_sessions,
    )


def user_out(user: User) -> UserOut:
    """La salida de una cuenta (sin `password_hash`)."""
    return UserOut(
        id=user.id,
        email=user.email,
        role=user.role,
        member_id=user.member_id,
        status=user_status(user),
        must_change_password=user.must_change_password,
    )


# S2-B4 · enlaces de un solo uso (US-048, US-052) ------------------------------------------

# `account_may_authenticate` sin la exigencia de hash: los dos estados que un `activate` admite.
_MAY_ACTIVATE: Final[frozenset[UserStatus]] = frozenset({"active", "pending_activation"})


def is_one_time_token_usable(token: OneTimeToken, user: User, now: datetime) -> bool:
    """S2-D40: sin usar, `expires_at > now` y `account_may_authenticate(user)`, salvo la
    exigencia de hash cuando el propósito es `activate` (un pendiente solo activa)."""
    if token.used_at is not None or not now < token.expires_at:
        return False
    if token.purpose == "activate":
        return user.id != SYSTEM_USER_ID and user_status(user) in _MAY_ACTIVATE
    return account_may_authenticate(user)


def link_purpose_for(user: User) -> Literal["activate", "reset"]:
    """`activate` si la cuenta no tiene hash; si no, `reset` (blueprint S2-B4)."""
    return "activate" if user.password_hash is None else "reset"


# S2-B5 · ciclo de vida del usuario (US-049, US-050) ---------------------------------------


def would_remove_last_admin(
    active_admin_ids: frozenset[UUID],
    target_id: UUID,
    *,
    new_role: Role | None,
    deleting: bool,
) -> bool:
    """Verdadero si dar de baja a `target_id` (o cambiarle el rol a uno que no es `admin`) deja
    sin admins activos: `target_id` es el único de `active_admin_ids` (de
    `tokens.lock_active_admins`). Un objetivo que no está en el conjunto nunca lo es."""
    if target_id not in active_admin_ids or len(active_admin_ids) != 1:
        return False
    return deleting or (new_role is not None and new_role != "admin")


def lock_precondition(user: User, by_id: UUID, *, is_last_admin: bool) -> None:
    """Reglas del bloqueo por un admin, en orden fijo: `CannotLockSelf` (`user.id == by_id`),
    `AlreadyLocked` (`locked_at` lleno) y `LastAdmin` (`is_last_admin`)."""
    if user.id == by_id:
        raise CannotLockSelf()
    if user.locked_at is not None:
        raise AlreadyLocked()
    if is_last_admin:
        raise LastAdmin()


# Normalización compartida por sesiones, cuentas y enlaces (revisión Python H1) -------------


def normalize_login_email(email: str) -> str:
    """El correo como se guarda y se busca: sin espacios en los extremos y en minúsculas."""
    return email.strip().lower()


def truncate(value: str | None, limit: int) -> str | None:
    """`value` cortado a `limit` caracteres (el agente de usuario de L-8); `None` queda igual."""
    return value[:limit] if value is not None else None
