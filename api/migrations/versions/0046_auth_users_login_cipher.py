"""Correo de acceso de las cuentas member cifrado con índice ciego (S10-A2; S10-D22, S10-D26; H-2).

Revision ID: 0046_auth_users_login_cipher
Revises: 0045_auth_users_member_unique
Create Date: 2026-11-20

`auth.users` gana `email_cipher` (blob `apx1` de la clase `auth.login_email`, `aad` = id) y
`email_idx` (HMAC-SHA-256 en 64 hexadecimales), ambos nulos, y `email` pasa a admitir nulo.

- `ck_users_login_shape`: una cuenta `member` tiene `email` nulo y los dos campos nuevos; el
  personal tiene `email` y los dos nuevos nulos (el correo de un socio nunca queda en claro).
- `ck_users_email_cipher_blob` (forma `apx1.<llave>.<alg>.<nonce>.<cifrado>`) y
  `ck_users_email_idx_hex` (64 hexadecimales minúsculas).
- `uq_users_email_idx_alive`: índice único parcial sobre `email_idx` de las cuentas vivas; la
  carrera de dos altas con el mismo correo la decide la base. El predicado usa columnas desnudas.

`upgrade` aborta con solo el CONTEO (nunca ids ni correos) si ya existe una fila con rol `member`:
hoy `create_user` no las crea y una cuenta así tendría el correo en claro. `downgrade` aborta con
el conteo si existe una cuenta `member` (perdería el correo); si no, repone `email NOT NULL`. DDL
transaccional: si aborta, no cambia nada. SQL literal, sin interpolación de datos.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "0046_auth_users_login_cipher"
down_revision: str | None = "0045_auth_users_member_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA: Final = "auth"
TABLE: Final = "users"
INDEX: Final = "uq_users_email_idx_alive"
FORMA: Final = "login_shape"
BLOB: Final = "email_cipher_blob"
HEX: Final = "email_idx_hex"
CUENTAS_MEMBER: Final = sa.text("SELECT count(*) FROM auth.users WHERE role = 'member'")

SHAPE_SQL: Final = (
    "(role = 'member' AND email IS NULL AND email_cipher IS NOT NULL AND email_idx IS NOT NULL) "
    "OR (role <> 'member' AND email IS NOT NULL AND email_cipher IS NULL AND email_idx IS NULL)"
)
BLOB_SQL: Final = (
    "email_cipher IS NULL OR email_cipher ~ "
    r"'^apx1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$'"
)
HEX_SQL: Final = "email_idx IS NULL OR email_idx ~ '^[0-9a-f]{64}$'"


def _contar() -> int:
    return int(op.get_bind().execute(CUENTAS_MEMBER).scalar_one())


def upgrade() -> None:
    previas = _contar()
    if previas:
        raise RuntimeError(
            f"0046: {previas} cuenta(s) member con el correo en claro; se resuelven a mano "
            "antes de aplicar la migración."
        )
    op.add_column(TABLE, sa.Column("email_cipher", sa.Text(), nullable=True), schema=SCHEMA)
    op.add_column(TABLE, sa.Column("email_idx", sa.Text(), nullable=True), schema=SCHEMA)
    op.alter_column(TABLE, "email", existing_type=sa.Text(), nullable=True, schema=SCHEMA)
    op.create_check_constraint(op.f(f"ck_{TABLE}_{FORMA}"), TABLE, SHAPE_SQL, schema=SCHEMA)
    op.create_check_constraint(op.f(f"ck_{TABLE}_{BLOB}"), TABLE, BLOB_SQL, schema=SCHEMA)
    op.create_check_constraint(op.f(f"ck_{TABLE}_{HEX}"), TABLE, HEX_SQL, schema=SCHEMA)
    op.create_index(
        INDEX,
        TABLE,
        ["email_idx"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    existentes = _contar()
    if existentes:
        raise RuntimeError(
            f"0046: {existentes} cuenta(s) member con el correo cifrado; el downgrade las "
            "dejaría sin correo de acceso. Se dan de baja o se migran a mano antes."
        )
    op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
    op.drop_constraint(op.f(f"ck_{TABLE}_{HEX}"), TABLE, schema=SCHEMA, type_="check")
    op.drop_constraint(op.f(f"ck_{TABLE}_{BLOB}"), TABLE, schema=SCHEMA, type_="check")
    op.drop_constraint(op.f(f"ck_{TABLE}_{FORMA}"), TABLE, schema=SCHEMA, type_="check")
    op.alter_column(TABLE, "email", existing_type=sa.Text(), nullable=False, schema=SCHEMA)
    op.drop_column(TABLE, "email_idx", schema=SCHEMA)
    op.drop_column(TABLE, "email_cipher", schema=SCHEMA)
