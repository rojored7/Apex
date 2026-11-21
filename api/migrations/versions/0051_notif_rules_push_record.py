"""Reglas de aviso con canal `push` y disparador de récord (S10-D5; US-195 CA1, US-194 CA4).

Revision ID: 0051_notif_rules_push_record
Revises: 0050_channel_prefs_push
Create Date: 2026-11-21

Sobre `notifications.notification_rules` (tabla de configuración, sin datos personales):
- `ck_notification_rules_trigger` admite `personal_record_set`;
- `ck_notification_rules_channel` admite `push`;
- `ck_notification_rules_offset_days_sign` gana la tercera rama: `personal_record_set` exige
  `offset_days = 0` (no hay fecha de fin de la que contar);
- `ck_notification_rules_record_channel` (nuevo): `personal_record_set` solo con `push`.
El único parcial `uq_notification_rules_active_key` no cambia. Sin columnas, índices ni grants
nuevos. El CHECK de `notifications.notifications.channel` NO se toca aquí: lo amplía `0052` (D6).

`downgrade` falla con un mensaje claro si existe una regla de récord o con canal `push`: bajar
las perdería (las reglas no se borran, se desactivan, y los avisos las referencian con
`ON DELETE RESTRICT`). Sin ellas repone los tres CHECK de `0018` y quita `record_channel`. El
volcado `antes-0051` no hace falta (la migración no destruye datos). SQL literal, sin f-strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "0051_notif_rules_push_record"
down_revision: str | None = "0050_channel_prefs_push"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALTER: Final = "ALTER TABLE notifications.notification_rules "
DROP: Final = ALTER + "DROP CONSTRAINT "
ADD: Final = ALTER + "ADD CONSTRAINT "

DROP_TRIGGER: Final = DROP + "ck_notification_rules_trigger"
DROP_CHANNEL: Final = DROP + "ck_notification_rules_channel"
DROP_SIGN: Final = DROP + "ck_notification_rules_offset_days_sign"
DROP_RECORD_CHANNEL: Final = DROP + "ck_notification_rules_record_channel"

ADD_TRIGGER_0051: Final = (
    ADD + "ck_notification_rules_trigger "
    "CHECK (trigger IN ('membership_expiring', 'membership_expired', 'personal_record_set'))"
)
ADD_CHANNEL_0051: Final = (
    ADD + "ck_notification_rules_channel CHECK (channel IN ('email', 'whatsapp_link', 'push'))"
)
ADD_SIGN_0051: Final = (
    ADD + "ck_notification_rules_offset_days_sign "
    "CHECK ((trigger = 'membership_expiring' AND offset_days <= 0) "
    "OR (trigger = 'membership_expired' AND offset_days >= 1) "
    "OR (trigger = 'personal_record_set' AND offset_days = 0))"
)
ADD_RECORD_CHANNEL: Final = (
    ADD + "ck_notification_rules_record_channel "
    "CHECK (trigger <> 'personal_record_set' OR channel = 'push')"
)

ADD_TRIGGER_0018: Final = (
    ADD + "ck_notification_rules_trigger "
    "CHECK (trigger IN ('membership_expiring', 'membership_expired'))"
)
ADD_CHANNEL_0018: Final = (
    ADD + "ck_notification_rules_channel CHECK (channel IN ('email', 'whatsapp_link'))"
)
ADD_SIGN_0018: Final = (
    ADD + "ck_notification_rules_offset_days_sign "
    "CHECK ((trigger = 'membership_expiring' AND offset_days <= 0) "
    "OR (trigger = 'membership_expired' AND offset_days >= 1))"
)
COUNT_NEW_RULES: Final = sa.text(
    "SELECT count(*) FROM notifications.notification_rules "
    "WHERE trigger = 'personal_record_set' OR channel = 'push'"
)


# [DECISIÓN DE DISEÑO] ADD CONSTRAINT valida la tabla bajo ACCESS EXCLUSIVE; la tabla guarda unas
# pocas reglas (la siembra trae cinco) y la validación es instantánea.
def upgrade() -> None:
    op.execute(DROP_TRIGGER)
    op.execute(DROP_CHANNEL)
    op.execute(DROP_SIGN)
    op.execute(ADD_TRIGGER_0051)
    op.execute(ADD_CHANNEL_0051)
    op.execute(ADD_SIGN_0051)
    op.execute(ADD_RECORD_CHANNEL)


def downgrade() -> None:
    quedan = op.get_bind().execute(COUNT_NEW_RULES).scalar_one()
    if quedan:
        raise RuntimeError(
            "0051: no se puede bajar con reglas de récord o con canal push "
            f"({quedan}); sus avisos las referencian y no se borran: restaure el volcado "
            "'antes-0051' en lugar de bajar."
        )
    op.execute(DROP_RECORD_CHANNEL)
    op.execute(DROP_SIGN)
    op.execute(DROP_CHANNEL)
    op.execute(DROP_TRIGGER)
    op.execute(ADD_TRIGGER_0018)
    op.execute(ADD_CHANNEL_0018)
    op.execute(ADD_SIGN_0018)
