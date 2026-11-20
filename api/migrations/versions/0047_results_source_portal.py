"""Origen `portal` de un resultado (S10-C1, US-189, S10-D32).

Revision ID: 0047_results_source_portal
Revises: 0046_auth_users_login_cipher
Create Date: 2026-11-20

`ck_wod_results_source` pasa de `desk|kiosk` a `desk|kiosk|portal`. Un resultado enviado por el
socio nace `pending`, sin validación, con `source = 'portal'`. La guarda de `0040` ya impide
cambiar `source` y no se toca. Sin columnas nuevas ni grants (los `UPDATE` de validación son de
`0048`). `downgrade` repone el CHECK de dos valores: con filas `portal` el `ADD CONSTRAINT` falla
y la transacción aborta (no se reescribe el origen de un resultado). SQL literal.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "0047_results_source_portal"
down_revision: str | None = "0046_auth_users_login_cipher"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DROP_SOURCE: Final = "ALTER TABLE results.wod_results DROP CONSTRAINT ck_wod_results_source"
ADD_SOURCE_0047: Final = (
    "ALTER TABLE results.wod_results ADD CONSTRAINT ck_wod_results_source "
    "CHECK (source IN ('desk', 'kiosk', 'portal'))"
)
ADD_SOURCE_0046: Final = (
    "ALTER TABLE results.wod_results ADD CONSTRAINT ck_wod_results_source "
    "CHECK (source IN ('desk', 'kiosk'))"
)


# [DECISIÓN DE DISEÑO] ADD CONSTRAINT valida la tabla bajo ACCESS EXCLUSIVE; con el volumen de un
# gimnasio es breve y NOT VALID no ayuda en el downgrade (debe abortar con filas `portal`).
def upgrade() -> None:
    op.execute(DROP_SOURCE)
    op.execute(ADD_SOURCE_0047)


def downgrade() -> None:
    op.execute(DROP_SOURCE)
    op.execute(ADD_SOURCE_0046)  # falla si hay filas `portal`: no se reescriben
