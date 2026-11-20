"""Tablas del esquema `auth` (US-041 T4): `users`, `refresh_tokens`, `one_time_tokens`.

- `User` se audita con `password_hash` redactado (`"***"`) y `last_login_at` fuera del diff
  (US-042). `member_id` es un UUID sin FK entre esquemas (S7); la base exige `member_id` para
  el rol `member`. El correo de login del personal va en claro (P5); el de una cuenta
  `member`, cifrado con `auth.login_email` (S10-A2).
- `User` (S2-B2, `0005b_auth_security`): `must_change_password` (M-8), `failed_login_count`
  con CHECK no negativo (L-10, S2-D10) y `tokens_valid_after` (H-3). El contador y el corte
  quedan fuera del diff de auditoría (los cambia un `UPDATE` directo; S2-D49).
- `RefreshToken` no se audita: rota cada 15 minutos; `replaced_by_id` detecta reuso (N-13) y
  `family_started_at` fija el tope absoluto de la familia (L-4); el service lo escribe siempre
  con el reloj de la app y la rotación lo hereda.
- `OneTimeToken` (activación y restablecimiento, US-047/048) sí se audita.
Los usuarios nunca se borran físicamente (RN-14; `test_no_physical_delete.py`, S3-B10).
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto.secret import Secret
from app.core.crypto.types import BlindIndexed, Encrypted
from app.core.db import Base, CommonColumnsMixin, SoftDeleteMixin
from app.core.security import Role

ROLES: tuple[str, ...] = ("admin", "coach", "member")
OTT_PURPOSES: tuple[str, ...] = ("activate", "reset")


class User(CommonColumnsMixin, SoftDeleteMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'coach', 'member')", name="role"),
        CheckConstraint("role <> 'member' OR member_id IS NOT NULL", name="member_id_for_member"),
        CheckConstraint("email = lower(btrim(email))", name="email_normalized"),
        # S10-A2 (S10-D26): una cuenta `member` guarda el correo cifrado (nunca en claro); el
        # personal, en claro y sin los dos campos nuevos.
        CheckConstraint(
            "(role = 'member' AND email IS NULL AND email_cipher IS NOT NULL "
            "AND email_idx IS NOT NULL) OR (role <> 'member' AND email IS NOT NULL "
            "AND email_cipher IS NULL AND email_idx IS NULL)",
            name="login_shape",
        ),
        CheckConstraint(
            "email_cipher IS NULL OR email_cipher ~ "
            r"'^apx1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$'",
            name="email_cipher_blob",
        ),
        CheckConstraint("email_idx IS NULL OR email_idx ~ '^[0-9a-f]{64}$'", name="email_idx_hex"),
        Index(
            "uq_users_email_idx_alive",
            "email_idx",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint("failed_login_count >= 0", name="failed_login_count_non_negative"),
        Index(
            "uq_users_email_alive",
            "email",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_users_member_id_alive",
            "member_id",
            unique=True,
            postgresql_where=text("role = 'member' AND deleted_at IS NULL"),
        ),
        {"schema": "auth"},
    )
    __audited__: ClassVar[bool] = True
    # `email_idx` (HMAC con llave) permitiría correlacionar cuentas en la auditoría (como
    # en socios);
    # `email_cipher` se audita como blob (el serializador lo sustituye por su marcador).
    __audit_redact__: ClassVar[frozenset[str]] = frozenset({"password_hash", "email_idx"})
    # `last_login_at`, `failed_login_count` y `tokens_valid_after` fuera del diff (S2-D49, L-10).
    __audit_exclude__: ClassVar[frozenset[str]] = frozenset(
        {"last_login_at", "failed_login_count", "tokens_valid_after"}
    )

    email: Mapped[str | None] = mapped_column(Text, nullable=True)  # nulo en las cuentas `member`
    email_cipher: Mapped[Secret | None] = mapped_column(
        Encrypted("auth.login_email"), nullable=True
    )
    email_idx: Mapped[str | None] = mapped_column(
        BlindIndexed("auth.login_email", source="email_cipher"), nullable=True
    )
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[Role] = mapped_column(Text, nullable=False)  # M9: el Literal de `core.security`
    member_id: Mapped[UUID | None] = mapped_column(nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    locked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(nullable=True)
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    tokens_valid_after: Mapped[datetime | None] = mapped_column(nullable=True)

    def __repr__(self) -> str:  # sin password_hash
        return f"User(id={self.id}, role={self.role!r})"


class RefreshToken(CommonColumnsMixin, Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("ix_refresh_tokens_user_id", "user_id"),
        CheckConstraint(
            "kiosk_path IS NULL OR kiosk_path ~ "
            "'^/clases/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/"
            "(checkin|resultados)$'",
            name="kiosk_path_shape",
        ),
        {"schema": "auth"},
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("auth.users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    replaced_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("auth.refresh_tokens.id"), nullable=True
    )
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    family_started_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=text("now()")
    )
    # S7-D41: la ruta del check-in a la que queda confinada la sesión de la tablet; se copia al
    # rotar y se borra con el logout o la salida con contraseña.
    kiosk_path: Mapped[str | None] = mapped_column(Text, nullable=True)


class OneTimeToken(CommonColumnsMixin, Base):
    __tablename__ = "one_time_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('activate', 'reset')", name="purpose"),
        Index(
            "ix_ott_user_purpose_open",
            "user_id",
            "purpose",
            postgresql_where=text("used_at IS NULL"),
        ),
        {"schema": "auth"},
    )
    __audited__: ClassVar[bool] = True
    __audit_redact__: ClassVar[frozenset[str]] = frozenset({"token_hash"})

    user_id: Mapped[UUID] = mapped_column(ForeignKey("auth.users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(nullable=True)
