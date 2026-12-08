"""Índice parcial de los envíos descartados por socio (V7, DB-M1; S10-D106).

Revision ID: 0058_results_member_rejected_ix
Revises: 0057_crypto_jobs_kind_rewrap_dek
Create Date: 2026-12-08

`ix_wod_results_member_rejected (member_id, wod_id) WHERE rejected_at IS NOT NULL` en
`results.wod_results`: «mis resultados» con descartados (`reads._visible_rejected`) busca el último
descarte de cada WOD del socio y los índices parciales por `is_current` no lo cubren. Solo un
índice, sin datos: `downgrade` lo borra. `lock_timeout` de 5 s: no espera un candado sin límite.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "0058_results_member_rejected_ix"
down_revision: str | None = "0057_crypto_jobs_kind_rewrap_dek"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA: Final = "results"
TABLE: Final = "wod_results"
INDEX: Final = "ix_wod_results_member_rejected"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_index(
        INDEX,
        TABLE,
        ["member_id", "wod_id"],
        schema=SCHEMA,
        postgresql_where=sa.text("rejected_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
