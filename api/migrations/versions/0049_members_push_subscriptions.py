"""Suscripciones web push de los socios (S10-D2, US-194; S10-D36; M-6, L-2, N-09).

Revision ID: 0049_members_push_subscriptions
Revises: 0048_results_reject
Create Date: 2026-11-21

Tabla `members.push_subscriptions` (una fila por navegador suscrito; la baja es lógica):
- comunes (`id`, `created_at`, `updated_at`, `created_by`), `member_id` con FK a `members.members`
  `ON DELETE RESTRICT`, `endpoint`, `p256dh` y `auth` obligatorias y EN CLARO (N-09: el worker las
  necesita para enviar; por eso la auditoría las excluye y ningún log las nombra), `user_agent`
  (hasta 200), `disabled_at` y `disabled_reason` (`member`, `gone` o `replaced`);
- CHECK de forma del `endpoint`: la MISMA expresión que `members.rules.valid_push_endpoint`
  (`^https://[a-z0-9.-]+/[A-Za-z0-9._~%:/?=&+-]+$`, hasta 2.048, sin punto final en el anfitrión;
  sin `@`, `\\`, espacios ni puerto por construcción). El anfitrión permitido lo decide la regla
  del dominio, no la base; de las llaves, base64url sin relleno con largo acotado;
  `(disabled_at IS NULL) = (disabled_reason IS NULL)`;
- único parcial `uq_push_subscriptions_endpoint_live (endpoint) WHERE disabled_at IS NULL` e
  `ix_push_subscriptions_member_live (member_id) WHERE disabled_at IS NULL`.
Sin triggers: es una tabla de datos vivos; el borrado lo impide el REVOKE (`grants.sql`: ni el api
ni el worker tienen `DELETE`).

`downgrade` borra la tabla: las suscripciones guardadas SE PIERDEN (los navegadores tendrían que
suscribirse de nuevo); por eso el volcado `antes-0049` (P-MIG, paso 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0049_members_push_subscriptions"
down_revision: str | None = "0048_results_reject"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA: Final = "members"
TABLE: Final = "push_subscriptions"
ENDPOINT_FORM: Final = r"^https://[a-z0-9.-]+/[A-Za-z0-9._~%:/?=&+-]+$"
KEY_FORM: Final = r"^[A-Za-z0-9_-]+$"
UNIQUE_LIVE: Final = "uq_push_subscriptions_endpoint_live"
MEMBER_LIVE: Final = "ix_push_subscriptions_member_live"


def _check(sql: str, name: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sql, name=op.f(f"ck_{TABLE}_{name}"))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "member_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("members.members.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("disabled_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("disabled_reason", sa.Text(), nullable=True),
        _check(
            f"endpoint ~ '{ENDPOINT_FORM}' AND char_length(endpoint) <= 2048 "
            "AND endpoint !~ '^https://([.]|[^/]*[.][.])' "
            "AND endpoint !~ '^https://[^/]*[.]/'",
            "endpoint_form",
        ),
        _check(f"p256dh ~ '{KEY_FORM}' AND char_length(p256dh) BETWEEN 80 AND 100", "p256dh_form"),
        _check(f"auth ~ '{KEY_FORM}' AND char_length(auth) BETWEEN 16 AND 48", "auth_form"),
        _check("user_agent IS NULL OR char_length(user_agent) <= 200", "user_agent"),
        _check(
            "disabled_reason IS NULL OR disabled_reason IN ('member', 'gone', 'replaced')",
            "disabled_reason",
        ),
        _check("(disabled_at IS NULL) = (disabled_reason IS NULL)", "disabled_pair"),
        schema=SCHEMA,
    )
    op.create_index(
        UNIQUE_LIVE,
        TABLE,
        ["endpoint"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("disabled_at IS NULL"),
    )
    op.create_index(
        MEMBER_LIVE,
        TABLE,
        ["member_id"],
        schema=SCHEMA,
        postgresql_where=sa.text("disabled_at IS NULL"),
    )


def downgrade() -> None:
    """Borra la tabla (los índices y los CHECK caen con ella): se pierden las suscripciones."""
    op.drop_table(TABLE, schema=SCHEMA)
