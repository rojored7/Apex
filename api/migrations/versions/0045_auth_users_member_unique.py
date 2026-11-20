"""Una sola cuenta `member` viva por socio (S10-A1, US-185; S10-D24, S10-D25).

Revision ID: 0045_auth_users_member_unique
Revises: 0044_body_metrics_time_checks
Create Date: 2026-11-20

Índice único parcial `uq_users_member_id_alive` sobre `auth.users (member_id)` donde
`role = 'member' AND deleted_at IS NULL`: la carrera de dos altas de cuenta de portal para el
mismo socio la decide la base (la pierde con 23505). Una cuenta dada de baja no cuenta y el
personal (`admin`, `coach`) no entra. El predicado usa solo columnas desnudas (S8-D50).

`upgrade` aborta con un mensaje que lleva solo el CONTEO de socios con dos o más cuentas `member`
vivas (nunca ids ni correos) si ya existe alguna: hoy `create_user` no admite el rol `member`, así
que en una base real no hay filas. DDL transaccional: si aborta, no cambia nada. `downgrade` quita
el índice; no toca filas. SQL literal, sin interpolación de datos.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "0045_auth_users_member_unique"
down_revision: str | None = "0044_body_metrics_time_checks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA: Final = "auth"
TABLE: Final = "users"
INDEX: Final = "uq_users_member_id_alive"
PREDICATE: Final = "role = 'member' AND deleted_at IS NULL"
DUPLICATES: Final = sa.text(
    "SELECT count(*) FROM (SELECT member_id FROM auth.users "
    "WHERE role = 'member' AND deleted_at IS NULL "
    "GROUP BY member_id HAVING count(*) > 1) AS d"
)


def upgrade() -> None:
    duplicados = op.get_bind().execute(DUPLICATES).scalar_one()
    if duplicados:
        raise RuntimeError(
            f"0045: {duplicados} socio(s) con más de una cuenta member viva; "
            "se resuelven a mano antes de aplicar el índice único."
        )
    op.create_index(
        INDEX,
        TABLE,
        ["member_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text(PREDICATE),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
