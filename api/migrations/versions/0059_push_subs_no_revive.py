"""Una suscripción push dada de baja no revive (V7, DB-M3; S10-D106).

Revision ID: 0059_push_subs_no_revive
Revises: 0058_results_member_rejected_ix
Create Date: 2026-12-08

`apex_api` y `apex_worker` tienen `UPDATE (disabled_at, disabled_reason, updated_at)` y el CHECK
`ck_push_subscriptions_disabled_pair` admite `(NULL, NULL)`: nada impedía revivir una baja ni
cambiar su motivo. Función `members.forbid_push_subscription_revival()` y trigger
`push_subscriptions_no_revive` (`BEFORE UPDATE`, por fila, `WHEN (OLD.disabled_at IS NOT NULL)`,
`ENABLE ALWAYS` como `0053`): con la fila ya dada de baja, `disabled_at` y `disabled_reason` no
cambian (`P0001`). La baja de una viva y el cambio de otras columnas siguen permitidos.

Sin datos ni permisos nuevos (`grants.sql` no cambia). `downgrade` simétrico: trigger y función.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "0059_push_subs_no_revive"
down_revision: str | None = "0058_results_member_rejected_ix"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE: Final = "members.push_subscriptions"
TRIGGER: Final = "push_subscriptions_no_revive"

CREATE_FUNCTION: Final = (
    "CREATE FUNCTION members.forbid_push_subscription_revival() RETURNS trigger LANGUAGE plpgsql "
    "SECURITY INVOKER SET search_path = pg_catalog AS $$ "
    "BEGIN IF NEW.disabled_at IS DISTINCT FROM OLD.disabled_at "
    "OR NEW.disabled_reason IS DISTINCT FROM OLD.disabled_reason THEN "
    "RAISE EXCEPTION 'members.push_subscriptions: una suscripcion dada de baja no revive ni "
    "cambia su motivo' USING ERRCODE = 'P0001'; END IF; RETURN NEW; END; $$"
)
CREATE_TRIGGER: Final = (
    f"CREATE TRIGGER {TRIGGER} BEFORE UPDATE ON {TABLE} FOR EACH ROW "
    "WHEN (OLD.disabled_at IS NOT NULL) "
    "EXECUTE FUNCTION members.forbid_push_subscription_revival()"
)
ENABLE_ALWAYS: Final = f"ALTER TABLE {TABLE} ENABLE ALWAYS TRIGGER {TRIGGER}"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(CREATE_FUNCTION)
    op.execute(CREATE_TRIGGER)
    op.execute(ENABLE_ALWAYS)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"DROP TRIGGER IF EXISTS {TRIGGER} ON {TABLE}")
    op.execute("DROP FUNCTION IF EXISTS members.forbid_push_subscription_revival()")
