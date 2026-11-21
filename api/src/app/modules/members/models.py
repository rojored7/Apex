"""Tabla `members.members` (S2-B7, US-069; migración `0006_members`; S2-D16, M-4, M-5).

- Nombres en claro (`first_name`, `last_name`: van al leaderboard), `sex`, `status`,
  `document_type` (`CC` por defecto), `data_consent_at` (lo fija el servidor, M-4) y
  `data_consent_version` (nula en v0.1). Sin `notes` (M-5) y sin columnas `*_hint` (N-02).
- Cifradas por el bus con `aad = id`: `document` (obligatoria), `phone`, `email`, `birth_date`,
  `emergency_contact`. Índices ciegos `document_idx`, `phone_idx`, `email_idx`. El módulo asigna
  siempre `Secret.from_plain(...)`; nunca llama a `bus.encrypt`.
- `__audited__` con `__audit_subject__ = "id"`: la fila de auditoría lleva
  `subject_member_id = id` y los campos cifrados como blob.
- Único parcial `uq_members_document_idx_alive`: un socio dado de baja libera su documento.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.crypto.secret import Secret
from app.core.crypto.types import BlindIndexed, Encrypted
from app.core.db import Base, CommonColumnsMixin, SoftDeleteMixin

SEXES: tuple[str, ...] = ("f", "m", "x")
STATUSES: tuple[str, ...] = ("active", "inactive")
DOCUMENT_TYPES: tuple[str, ...] = ("CC", "CE", "TI", "PA")
ENCRYPTED_FIELDS: tuple[str, ...] = (
    "document",
    "phone",
    "email",
    "birth_date",
    "emergency_contact",
)


def _blob(columna: str) -> CheckConstraint:
    return CheckConstraint(f"{columna} IS NULL OR {columna} LIKE 'apx1.%'", name=f"{columna}_blob")


class Member(CommonColumnsMixin, SoftDeleteMixin, Base):
    __tablename__ = "members"
    __table_args__ = (
        CheckConstraint("sex IN ('f', 'm', 'x')", name="sex"),
        CheckConstraint("status IN ('active', 'inactive')", name="status"),
        CheckConstraint("document_type IN ('CC', 'CE', 'TI', 'PA')", name="document_type"),
        CheckConstraint("btrim(first_name) <> ''", name="first_name_not_blank"),
        CheckConstraint("btrim(last_name) <> ''", name="last_name_not_blank"),
        *(_blob(c) for c in ENCRYPTED_FIELDS),
        CheckConstraint("(phone IS NULL) = (phone_idx IS NULL)", name="phone_idx_pair"),
        CheckConstraint("(email IS NULL) = (email_idx IS NULL)", name="email_idx_pair"),
        Index(
            "uq_members_document_idx_alive",
            "document_idx",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_members_phone_idx", "phone_idx"),
        Index("ix_members_email_idx", "email_idx"),
        Index(
            "ix_members_alive_last_name",
            "last_name",
            "first_name",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"schema": "members"},
    )
    __audited__: ClassVar[bool] = True
    __audit_subject__: ClassVar[str] = "id"
    # HMAC con llave: en la auditoría permitirían correlacionar socios (revisión S2-B7, MEDIUM-1).
    __audit_redact__: ClassVar[frozenset[str]] = frozenset(
        {"document_idx", "phone_idx", "email_idx"}
    )

    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    sex: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    document_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="CC", server_default=text("'CC'")
    )
    data_consent_at: Mapped[datetime | None] = mapped_column(nullable=True)
    data_consent_version: Mapped[str | None] = mapped_column(Text, nullable=True)

    document: Mapped[Secret] = mapped_column(Encrypted("member.document"), nullable=False)
    document_idx: Mapped[str] = mapped_column(
        BlindIndexed("member.document", source="document"), nullable=False
    )
    phone: Mapped[Secret | None] = mapped_column(Encrypted("member.phone"), nullable=True)
    phone_idx: Mapped[str | None] = mapped_column(
        BlindIndexed("member.phone", source="phone"), nullable=True
    )
    email: Mapped[Secret | None] = mapped_column(Encrypted("member.email"), nullable=True)
    email_idx: Mapped[str | None] = mapped_column(
        BlindIndexed("member.email", source="email"), nullable=True
    )
    birth_date: Mapped[Secret | None] = mapped_column(Encrypted("member.birth_date"), nullable=True)
    emergency_contact: Mapped[Secret | None] = mapped_column(
        Encrypted("member.emergency_contact"), nullable=True
    )


CHANNELS: tuple[str, ...] = ("email", "whatsapp_link", "push")


class MemberChannelPreference(CommonColumnsMixin, Base):
    """Preferencia explícita de un canal de aviso de un socio (S5-B5, D31; migración `0016`;
    `push` desde `0050`, S10-D3).

    Sin fila rige el valor por defecto de `rules.effective_channels`. `__audited__` con
    `__audit_subject__ = "member_id"`: la fila de auditoría lleva el socio como sujeto.
    """

    __tablename__ = "member_channel_preferences"
    __table_args__ = (
        CheckConstraint("channel IN ('email', 'whatsapp_link', 'push')", name="channel"),
        UniqueConstraint(
            "member_id", "channel", name="uq_member_channel_preferences_member_id_channel"
        ),
        {"schema": "members"},
    )
    __audited__: ClassVar[bool] = True
    __audit_subject__: ClassVar[str] = "member_id"

    member_id: Mapped[UUID] = mapped_column(
        ForeignKey("members.members.id", ondelete="RESTRICT"), nullable=False
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


PUSH_DISABLED_REASONS: tuple[str, ...] = ("member", "gone", "replaced")
PUSH_ENDPOINT_FORM = r"^https://[a-z0-9.-]+/[A-Za-z0-9._~%:/?=&+-]+$"
"""Forma del `endpoint` push (S10-D36, M-6): la misma expresión que `rules.valid_push_endpoint` y
que el CHECK de `0049`. El anfitrión permitido lo decide la regla."""
PUSH_KEY_FORM = r"^[A-Za-z0-9_-]+$"


class PushSubscription(CommonColumnsMixin, Base):
    """Suscripción web push de un socio (S10-D2, US-194; migración `0049`; S10-D36, M-6, L-2).

    `endpoint`, `p256dh` y `auth` son secretos de la suscripción y van en claro (N-09): el worker
    los necesita para enviar. `__audit_exclude__` los deja fuera de `before` y `after`; ningún log
    ni evento los lleva. Sin borrado físico: la baja es `disabled_at` con `disabled_reason`.
    """

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        CheckConstraint(
            f"endpoint ~ '{PUSH_ENDPOINT_FORM}' AND char_length(endpoint) <= 2048 "
            "AND endpoint !~ '^https://([.]|[^/]*[.][.])' "
            "AND endpoint !~ '^https://[^/]*[.]/'",
            name="endpoint_form",
        ),
        CheckConstraint(
            f"p256dh ~ '{PUSH_KEY_FORM}' AND char_length(p256dh) BETWEEN 80 AND 100",
            name="p256dh_form",
        ),
        CheckConstraint(
            f"auth ~ '{PUSH_KEY_FORM}' AND char_length(auth) BETWEEN 16 AND 48", name="auth_form"
        ),
        CheckConstraint("user_agent IS NULL OR char_length(user_agent) <= 200", name="user_agent"),
        CheckConstraint(
            "disabled_reason IS NULL OR disabled_reason IN ('member', 'gone', 'replaced')",
            name="disabled_reason",
        ),
        CheckConstraint("(disabled_at IS NULL) = (disabled_reason IS NULL)", name="disabled_pair"),
        Index(
            "uq_push_subscriptions_endpoint_live",
            "endpoint",
            unique=True,
            postgresql_where=text("disabled_at IS NULL"),
        ),
        Index(
            "ix_push_subscriptions_member_live",
            "member_id",
            postgresql_where=text("disabled_at IS NULL"),
        ),
        {"schema": "members"},
    )
    __audited__: ClassVar[bool] = True
    __audit_subject__: ClassVar[str] = "member_id"
    __audit_exclude__: ClassVar[tuple[str, ...]] = ("endpoint", "p256dh", "auth")

    member_id: Mapped[UUID] = mapped_column(
        ForeignKey("members.members.id", ondelete="RESTRICT"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(nullable=True)
    disabled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        """Sin `endpoint` ni llaves: un `repr` en un log o un traceback no las filtra."""
        return f"PushSubscription(id={self.id}, member_id={self.member_id})"
