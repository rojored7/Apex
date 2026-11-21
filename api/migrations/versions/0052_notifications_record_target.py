"""Avisos con destino de récord y canal `push` (S10-D6; US-194 y US-195; S10-D38).

Revision ID: 0052_notifications_record_target
Revises: 0051_notif_rules_push_record
Create Date: 2026-11-21

Sobre `notifications.notifications`:
- `membership_id` admite nulo y nace `record_id UUID NULL` (el récord que dio origen al aviso; sin
  FK entre esquemas, N-37);
- la restricción única `uq_notifications_rule_membership_target` de `0019` se reemplaza, EN LA
  MISMA migración, por un índice único PARCIAL con el MISMO nombre sobre
  `(rule_id, membership_id, target_date)` donde `membership_id IS NOT NULL`: `generate.py` sigue
  reconociendo el choque por el nombre (`violated_constraint` devuelve también índices) y los
  avisos de récord no chocan entre sí por un `NULL`;
- `uq_notifications_rule_record (rule_id, record_id)` donde `record_id IS NOT NULL`: un aviso por
  regla y récord;
- `ck_notifications_target`: exactamente uno de los dos destinos (`membership_id` o `record_id`);
- `ck_notifications_channel` admite `push`.
Sin grants nuevos (la tabla ya está clasificada y `record_id` entra por el `INSERT` existente) ni
triggers.

`downgrade` FALLA con un mensaje claro si existe un aviso de récord o con canal `push`: bajar los
perdería y la auditoría los referencia. Sin ellos repone `0019` (columna obligatoria, restricción
única y CHECK de dos canales). Volcado `antes-0052` (P-MIG) antes de aplicarla. SQL literal, sin
f-strings; `ADD CONSTRAINT` valida la tabla bajo `ACCESS EXCLUSIVE` y los avisos son pocos.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "0052_notifications_record_target"
down_revision: str | None = "0051_notif_rules_push_record"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALTER: Final = "ALTER TABLE notifications.notifications "
UNIQUE_MEMBERSHIP: Final = "uq_notifications_rule_membership_target"
UNIQUE_RECORD: Final = "uq_notifications_rule_record"

COUNT_NEW: Final = sa.text(
    "SELECT count(*) FROM notifications.notifications "
    "WHERE record_id IS NOT NULL OR channel = 'push'"
)

LOCK_TABLE: Final = "LOCK TABLE notifications.notifications IN ACCESS EXCLUSIVE MODE"

# upgrade
DROP_COLUMN_NOT_NULL: Final = ALTER + "ALTER COLUMN membership_id DROP NOT NULL"
ADD_RECORD_ID: Final = ALTER + "ADD COLUMN record_id uuid"
DROP_UNIQUE: Final = ALTER + "DROP CONSTRAINT " + UNIQUE_MEMBERSHIP
CREATE_UNIQUE_MEMBERSHIP: Final = (
    "CREATE UNIQUE INDEX " + UNIQUE_MEMBERSHIP + " ON notifications.notifications "
    "(rule_id, membership_id, target_date) WHERE membership_id IS NOT NULL"
)
CREATE_UNIQUE_RECORD: Final = (
    "CREATE UNIQUE INDEX " + UNIQUE_RECORD + " ON notifications.notifications "
    "(rule_id, record_id) WHERE record_id IS NOT NULL"
)
ADD_TARGET: Final = (
    ALTER + "ADD CONSTRAINT ck_notifications_target "
    "CHECK ((membership_id IS NULL) <> (record_id IS NULL))"
)
DROP_CHANNEL: Final = ALTER + "DROP CONSTRAINT ck_notifications_channel"
ADD_CHANNEL_0052: Final = (
    ALTER + "ADD CONSTRAINT ck_notifications_channel "
    "CHECK (channel IN ('email', 'whatsapp_link', 'push'))"
)

# downgrade
DROP_TARGET: Final = ALTER + "DROP CONSTRAINT ck_notifications_target"
DROP_INDEX_RECORD: Final = "DROP INDEX notifications." + UNIQUE_RECORD
DROP_INDEX_MEMBERSHIP: Final = "DROP INDEX notifications." + UNIQUE_MEMBERSHIP
ADD_UNIQUE: Final = (
    ALTER + "ADD CONSTRAINT " + UNIQUE_MEMBERSHIP + " UNIQUE (rule_id, membership_id, target_date)"
)
DROP_RECORD_ID: Final = ALTER + "DROP COLUMN record_id"
SET_NOT_NULL: Final = ALTER + "ALTER COLUMN membership_id SET NOT NULL"
ADD_CHANNEL_0019: Final = (
    ALTER + "ADD CONSTRAINT ck_notifications_channel CHECK (channel IN ('email', 'whatsapp_link'))"
)


def upgrade() -> None:
    op.execute(DROP_COLUMN_NOT_NULL)
    op.execute(ADD_RECORD_ID)
    op.execute(DROP_UNIQUE)
    op.execute(CREATE_UNIQUE_MEMBERSHIP)
    op.execute(CREATE_UNIQUE_RECORD)
    op.execute(ADD_TARGET)
    op.execute(DROP_CHANNEL)
    op.execute(ADD_CHANNEL_0052)


def downgrade() -> None:
    op.execute(LOCK_TABLE)  # nadie inserta un aviso nuevo entre el conteo y los DROP
    quedan = op.get_bind().execute(COUNT_NEW).scalar_one()
    if quedan:
        raise RuntimeError(
            "0052: no se puede bajar con avisos de récord o con canal push "
            f"({quedan}); se perderían: restaure el volcado 'antes-0052' en lugar de bajar."
        )
    op.execute(DROP_CHANNEL)
    op.execute(ADD_CHANNEL_0019)
    op.execute(DROP_TARGET)
    op.execute(DROP_INDEX_RECORD)
    op.execute(DROP_INDEX_MEMBERSHIP)
    op.execute(ADD_UNIQUE)
    op.execute(DROP_RECORD_ID)
    op.execute(SET_NOT_NULL)
