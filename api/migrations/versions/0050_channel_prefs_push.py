"""El canal `push` en las preferencias de aviso del socio (S10-D3, US-193, S10-D37).

Revision ID: 0050_channel_prefs_push
Revises: 0049_members_push_subscriptions
Create Date: 2026-11-21

`ck_member_channel_preferences_channel` pasa de `email|whatsapp_link` a
`email|whatsapp_link|push`. Sin columnas, índices ni grants nuevos: el api ya inserta y actualiza
la tabla (`0016`) y el worker solo la lee.

`downgrade` BORRA las preferencias `push` y repone el CHECK de dos valores: una preferencia
`push` es un interruptor del propio socio (no un dato de negocio) y sin la migración el canal no
existe; las filas de `audit.audit_log` que la nombran NO se tocan (la cadena es append-only); las
de `email` y `whatsapp_link` quedan intactas. Por eso el volcado
`antes-0050` (P-MIG, paso 1). SQL literal, sin f-strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "0050_channel_prefs_push"
down_revision: str | None = "0049_members_push_subscriptions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DROP_CHECK: Final = (
    "ALTER TABLE members.member_channel_preferences "
    "DROP CONSTRAINT ck_member_channel_preferences_channel"
)
ADD_CHECK_0050: Final = (
    "ALTER TABLE members.member_channel_preferences "
    "ADD CONSTRAINT ck_member_channel_preferences_channel "
    "CHECK (channel IN ('email', 'whatsapp_link', 'push'))"
)
ADD_CHECK_0016: Final = (
    "ALTER TABLE members.member_channel_preferences "
    "ADD CONSTRAINT ck_member_channel_preferences_channel "
    "CHECK (channel IN ('email', 'whatsapp_link'))"
)
DELETE_PUSH: Final = "DELETE FROM members.member_channel_preferences WHERE channel = 'push'"


# [DECISIÓN DE DISEÑO] ADD CONSTRAINT valida la tabla bajo ACCESS EXCLUSIVE; la tabla tiene como
# mucho tres filas por socio y la validación es breve.
def upgrade() -> None:
    op.execute(DROP_CHECK)
    op.execute(ADD_CHECK_0050)


def downgrade() -> None:
    op.execute(DELETE_PUSH)
    op.execute(DROP_CHECK)
    op.execute(ADD_CHECK_0016)
