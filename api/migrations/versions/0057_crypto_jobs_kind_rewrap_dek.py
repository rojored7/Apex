"""Tipo de job `rewrap_dek`: re-envoltura de las DEK a ML-KEM-768 y de vuelta (S10-R1, US-199).

Revision ID: 0057_crypto_jobs_kind_rewrap_dek
Revises: 0056_crypto_keys_purpose_kem
Create Date: 2026-12-03

S10-D54. Solo cambia el CHECK `ck_crypto_jobs_kind` de `crypto.crypto_jobs`: suma `rewrap_dek`, el
tipo del job que abre `rewrap-keys` (reanudable, uno por corrida). Las guardas `guard_jobs_insert`
y `guard_jobs_update` no cambian (el api solo toca jobs `rotate`); tampoco los grants: el comando
corre con el rol propietario de `tools`.

`downgrade`: aborta nombrando el conteo si existe algún job `rewrap_dek` (los jobs son historia y
no se borran) y, si no, restaura el CHECK de `0003`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0057_crypto_jobs_kind_rewrap_dek"
down_revision: str | None = "0056_crypto_keys_purpose_kem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "crypto.crypto_jobs"
KINDS_VIEJOS = ("rotate", "reencrypt", "migrate_provider", "rewrap")
KINDS_NUEVOS = (*KINDS_VIEJOS, "rewrap_dek")


def _en(valores: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _cambiar_check(kinds: Sequence[str]) -> None:
    op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT ck_crypto_jobs_kind")
    op.execute(
        f"ALTER TABLE {TABLA} ADD CONSTRAINT ck_crypto_jobs_kind CHECK (kind IN ({_en(kinds)}))"
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _cambiar_check(KINDS_NUEVOS)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    cuenta = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM {TABLA} WHERE kind = 'rewrap_dek'"))  # noqa: S608
        .scalar_one()
    )
    if cuenta:
        raise RuntimeError(
            f"0057 downgrade aborta: {cuenta} job(s) rewrap_dek en crypto.crypto_jobs (los jobs "
            "son historia y nunca se borran); baje solo con una base sin esos jobs"
        )
    _cambiar_check(KINDS_VIEJOS)
