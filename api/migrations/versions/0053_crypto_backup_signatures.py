"""Firmas de los manifiestos de respaldo por el bus (S10-G2, US-196; S10-D5, S10-D17, S10-D56).

Revision ID: 0053_crypto_backup_signatures
Revises: 0052_notifications_record_target
Create Date: 2026-11-21

Tabla `crypto.backup_signatures` (append-only; una fila por firma de un manifiesto de respaldo
hecha por el bus con la clase `backup.signature`; calcada de `audit.signatures`, `0021`):
- comunes (`id`, `created_at`, `updated_at`, `created_by`); `manifest_name` (`text`; el nombre del
  juego, CHECK `^(apex|pre-deploy|pre-restore)-[0-9]{8}-[0-9]{6}$`), `manifest_sha256`
  (`char(64)`, el digest de los bytes EXACTOS de `latest.json` que minisign verificó; CHECK de 64
  hexadecimales en minúscula), `manifest_created_at`, `signature` (`text`, el blob
  `apx1.<key_id>.<alg>.<sig>`), `key_id` (`uuid`, llave foránea `ON DELETE RESTRICT` a
  `crypto.crypto_keys(id)`: la verificación elige la clave pública por `key_id`), `algorithm`
  (`Ed25519` o `ML-DSA-65`), `payload_version` (`smallint`, 1) y `signed_at`;
- único `uq_backup_signatures_sha256_key (manifest_sha256, key_id)` (S10-D56): un digest admite una
  segunda firma con OTRA llave (rotación), nunca dos con la misma;
- índice `ix_backup_signatures_signed_at (signed_at DESC)`;
- función `crypto.forbid_backup_signature_mutation()` y triggers `BEFORE UPDATE OR DELETE` (por
  fila) y `BEFORE TRUNCATE` con `ENABLE ALWAYS` (`tgenabled = 'A'`, como `0014` y `0021`: siguen
  disparando con `session_replication_role = replica`).
Sin `__audited__`: auditaría la auditoría; la firma deja su rastro en `crypto_ops(verb=sign)`.

Permisos (`infra/db/grants.sql`, mismo slice): `apex_worker` `SELECT, INSERT`; `apex_backup` lee por
`pg_read_all_data`; `apex_api` nada.

La firma NO se escribe en el volumen `backups` (el worker lo monta de solo lectura, S10-D5).
`downgrade` simétrico: triggers, función y tabla (la firma de los respaldos ya hechos se pierde: es
una restauración de esquema, no de datos). Todo el SQL es literal. `common_columns()` se declara
dentro del archivo porque Alembic carga cada revisión por ruta.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0053_crypto_backup_signatures"
down_revision: str | None = "0052_notifications_record_target"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA: Final = "crypto"
TABLE: Final = "backup_signatures"
UQ_SHA_KEY: Final = "uq_backup_signatures_sha256_key"
IX_SIGNED_AT: Final = "ix_backup_signatures_signed_at"

CHECK_NAME: Final = "manifest_name ~ '^(apex|pre-deploy|pre-restore)-[0-9]{8}-[0-9]{6}$'"
CHECK_SHA_SHAPE: Final = "manifest_sha256::text ~ '^[0-9a-f]{64}$'"
CHECK_ALGORITHM: Final = "algorithm IN ('Ed25519', 'ML-DSA-65')"
CHECK_PAYLOAD_VERSION: Final = "payload_version >= 1"

CREATE_FUNCTION: Final = (
    "CREATE FUNCTION crypto.forbid_backup_signature_mutation() RETURNS trigger LANGUAGE plpgsql "
    "SECURITY INVOKER SET search_path = pg_catalog AS $$ "
    "BEGIN RAISE EXCEPTION 'crypto.backup_signatures es append-only' USING ERRCODE = 'P0001'; "
    "END; $$"
)
CREATE_TRIGGERS: Final[tuple[str, ...]] = (
    "CREATE TRIGGER backup_signatures_forbid_mutation BEFORE UPDATE OR DELETE "
    "ON crypto.backup_signatures FOR EACH ROW "
    "EXECUTE FUNCTION crypto.forbid_backup_signature_mutation()",
    "CREATE TRIGGER backup_signatures_forbid_truncate BEFORE TRUNCATE "
    "ON crypto.backup_signatures FOR EACH STATEMENT "
    "EXECUTE FUNCTION crypto.forbid_backup_signature_mutation()",
)
ENABLE_ALWAYS: Final[tuple[str, ...]] = (
    "ALTER TABLE crypto.backup_signatures ENABLE ALWAYS TRIGGER backup_signatures_forbid_mutation",
    "ALTER TABLE crypto.backup_signatures ENABLE ALWAYS TRIGGER backup_signatures_forbid_truncate",
)
DROP_TRIGGERS: Final[tuple[str, ...]] = (
    "DROP TRIGGER IF EXISTS backup_signatures_forbid_truncate ON crypto.backup_signatures",
    "DROP TRIGGER IF EXISTS backup_signatures_forbid_mutation ON crypto.backup_signatures",
)


def common_columns() -> list[sa.Column[object]]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        TABLE,
        *common_columns(),
        sa.Column("manifest_name", sa.Text(), nullable=False),
        sa.Column("manifest_sha256", sa.CHAR(64), nullable=False),
        sa.Column("manifest_created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("key_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("algorithm", sa.Text(), nullable=False),
        sa.Column(
            "payload_version", sa.SmallInteger(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("signed_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["key_id"],
            ["crypto.crypto_keys.id"],
            name="fk_backup_signatures_key_id_crypto_keys",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(CHECK_NAME, name="manifest_name_shape"),
        sa.CheckConstraint(CHECK_SHA_SHAPE, name="manifest_sha256_shape"),
        sa.CheckConstraint(CHECK_ALGORITHM, name="algorithm"),
        sa.CheckConstraint(CHECK_PAYLOAD_VERSION, name="payload_version_positive"),
        schema=SCHEMA,
    )
    op.create_index(UQ_SHA_KEY, TABLE, ["manifest_sha256", "key_id"], unique=True, schema=SCHEMA)
    op.create_index(IX_SIGNED_AT, TABLE, [sa.text("signed_at DESC")], schema=SCHEMA)
    op.execute(CREATE_FUNCTION)
    for sentencia in (*CREATE_TRIGGERS, *ENABLE_ALWAYS):
        op.execute(sentencia)


def downgrade() -> None:
    for sentencia in DROP_TRIGGERS:
        op.execute(sentencia)
    op.execute("DROP FUNCTION IF EXISTS crypto.forbid_backup_signature_mutation()")
    op.drop_index(IX_SIGNED_AT, table_name=TABLE, schema=SCHEMA)
    op.drop_index(UQ_SHA_KEY, table_name=TABLE, schema=SCHEMA)
    op.drop_table(TABLE, schema=SCHEMA)
