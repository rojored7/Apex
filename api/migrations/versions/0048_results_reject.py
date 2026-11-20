"""Descartar un envío del socio (S10-C2, US-190, S10-D34, M-5).

Revision ID: 0048_results_reject
Revises: 0047_results_source_portal
Create Date: 2026-11-20

`results.wod_results` gana `rejected_by`, `rejected_at` y `reject_reason` (nulos). CHECK:
`ck_wod_results_reject_reason` (lista cerrada: `marca_incorrecta`, `no_asistio`, `duplicado`,
`otro`), `ck_wod_results_rejected_shape` (las tres o ninguna) y `ck_wod_results_rejected_state`
(un descartado es `pending`, no vigente y de origen `portal`).

Las funciones se reemplazan con `CREATE OR REPLACE` (no se edita `0040`):
- `guard_wod_results_update` (cuerpo literal de `0040` más el descarte): los tres campos pasan de
  NULL a valor solo en el `UPDATE` que apaga un `pending` vigente de origen `portal` sin cambiar
  `status`, y no se reescriben.
- `guard_wod_results_insert`: además, una fila nunca nace descartada.
- `require_successor`: una fila con `rejected_at` no exige sucesor (se descarta sin reemplazo).
`downgrade` aborta con un error explícito si hay filas descartadas (no se reescriben ni se pierden)
y repone `0040`. SQL literal, sin interpolación.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op

revision: str = "0048_results_reject"
down_revision: str | None = "0047_results_source_portal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEAD_UPDATE: Final = (
    "CREATE OR REPLACE FUNCTION results.guard_wod_results_update() RETURNS trigger "
    "LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$ "
)
# Cuerpo literal de `0040` (FROZEN, STATUS, VALIDATION, VOID_FIELDS, NO_BACKWARDS).
FROZEN: Final = (
    "BEGIN "
    "IF NEW.id IS DISTINCT FROM OLD.id "
    "OR NEW.created_at IS DISTINCT FROM OLD.created_at "
    "OR NEW.created_by IS DISTINCT FROM OLD.created_by "
    "OR NEW.wod_id IS DISTINCT FROM OLD.wod_id "
    "OR NEW.member_id IS DISTINCT FROM OLD.member_id "
    "OR NEW.session_id IS DISTINCT FROM OLD.session_id "
    "OR NEW.wod_date IS DISTINCT FROM OLD.wod_date "
    "OR NEW.benchmark_id IS DISTINCT FROM OLD.benchmark_id "
    "OR NEW.level IS DISTINCT FROM OLD.level "
    "OR NEW.seconds IS DISTINCT FROM OLD.seconds "
    "OR NEW.rounds IS DISTINCT FROM OLD.rounds "
    "OR NEW.reps IS DISTINCT FROM OLD.reps "
    "OR NEW.load_g IS DISTINCT FROM OLD.load_g "
    "OR NEW.capped IS DISTINCT FROM OLD.capped "
    "OR NEW.scaled_movement_ids IS DISTINCT FROM OLD.scaled_movement_ids "
    "OR NEW.recorded_by IS DISTINCT FROM OLD.recorded_by "
    "OR NEW.supersedes_id IS DISTINCT FROM OLD.supersedes_id "
    "OR NEW.source IS DISTINCT FROM OLD.source THEN "
    "RAISE EXCEPTION 'results.wod_results: el resultado registrado no cambia' "
    "USING ERRCODE = 'P0001'; END IF; "
)
STATUS: Final = (
    "IF NEW.status IS DISTINCT FROM OLD.status "
    "AND NOT (OLD.status = 'pending' AND NEW.status = 'validated') "
    "AND NOT (OLD.status = 'validated' AND NEW.status = 'voided' AND OLD.is_current) THEN "
    "RAISE EXCEPTION 'results.wod_results: transicion de estado no permitida' "
    "USING ERRCODE = 'P0001'; END IF; "
)
VALIDATION: Final = (
    "IF (NEW.validated_by IS DISTINCT FROM OLD.validated_by "
    "OR NEW.validated_at IS DISTINCT FROM OLD.validated_at) "
    "AND NOT (OLD.validated_by IS NULL AND OLD.validated_at IS NULL "
    "AND OLD.status = 'pending' AND NEW.status = 'validated') THEN "
    "RAISE EXCEPTION 'results.wod_results: la validacion no se reescribe' "
    "USING ERRCODE = 'P0001'; END IF; "
    "IF NEW.is_current IS DISTINCT FROM OLD.is_current "
    "AND NOT (OLD.is_current AND NOT NEW.is_current) THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado apagado no vuelve a ser vigente' "
    "USING ERRCODE = 'P0001'; END IF; "
)
VOID_FIELDS: Final = (
    "IF (NEW.voided_by IS DISTINCT FROM OLD.voided_by "
    "OR NEW.voided_at IS DISTINCT FROM OLD.voided_at "
    "OR NEW.void_reason IS DISTINCT FROM OLD.void_reason) "
    "AND NOT (OLD.voided_by IS NULL AND OLD.voided_at IS NULL AND OLD.void_reason IS NULL "
    "AND OLD.status = 'validated' AND NEW.status = 'voided') THEN "
    "RAISE EXCEPTION 'results.wod_results: la anulacion no se reescribe' "
    "USING ERRCODE = 'P0001'; END IF; "
)
# Nuevo (S10-D34): el descarte solo apaga un `pending` vigente del portal, sin cambiar `status`.
REJECT_FIELDS: Final = (
    "IF (NEW.rejected_by IS DISTINCT FROM OLD.rejected_by "
    "OR NEW.rejected_at IS DISTINCT FROM OLD.rejected_at "
    "OR NEW.reject_reason IS DISTINCT FROM OLD.reject_reason) "
    "AND NOT (OLD.rejected_by IS NULL AND OLD.rejected_at IS NULL AND OLD.reject_reason IS NULL "
    "AND OLD.status = 'pending' AND NEW.status = 'pending' "
    "AND OLD.is_current AND NOT NEW.is_current AND OLD.source = 'portal') THEN "
    "RAISE EXCEPTION 'results.wod_results: el descarte no se reescribe' "
    "USING ERRCODE = 'P0001'; END IF; "
)
NO_BACKWARDS: Final = (
    "IF NEW.updated_at < OLD.updated_at THEN "
    "RAISE EXCEPTION 'results.wod_results: updated_at no retrocede' "
    "USING ERRCODE = 'P0001'; END IF; "
)
UPDATE_0040: Final = (
    HEAD_UPDATE + FROZEN + STATUS + VALIDATION + VOID_FIELDS + NO_BACKWARDS + "RETURN NEW; END; $$"
)
UPDATE_0048: Final = (
    HEAD_UPDATE
    + FROZEN
    + STATUS
    + VALIDATION
    + VOID_FIELDS
    + REJECT_FIELDS
    + NO_BACKWARDS
    + "RETURN NEW; END; $$"
)
INSERT_HEAD: Final = (
    "CREATE OR REPLACE FUNCTION results.guard_wod_results_insert() RETURNS trigger "
    "LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$ "
    "DECLARE anterior text; "
)
INSERT_TAIL: Final = (
    # S8-C1b (L-4): FOR SHARE espera a una anulación en vuelo del anterior y la ve al seguir.
    "IF NEW.supersedes_id IS NOT NULL THEN "
    "SELECT p.status INTO anterior FROM results.wod_results p "
    "WHERE p.id = NEW.supersedes_id FOR SHARE; "
    "IF anterior = 'voided' THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado anulado no tiene sucesor' "
    "USING ERRCODE = 'P0001'; END IF; END IF; RETURN NEW; END; $$"
)
INSERT_0040: Final = (
    INSERT_HEAD + "BEGIN IF NEW.is_current IS NOT TRUE OR NEW.status = 'voided' THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado nuevo nace vigente y no anulado' "
    "USING ERRCODE = 'P0001'; END IF; " + INSERT_TAIL
)
INSERT_TAIL_0048: Final = (
    # Revisión de BD: tampoco hay sucesor de una fila descartada (se descarta sin reemplazo).
    "IF NEW.supersedes_id IS NOT NULL THEN "
    "SELECT p.status, p.rejected_at IS NOT NULL INTO anterior, descartado "
    "FROM results.wod_results p WHERE p.id = NEW.supersedes_id FOR SHARE; "
    "IF anterior = 'voided' OR descartado THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado anulado o descartado no tiene sucesor' "
    "USING ERRCODE = 'P0001'; END IF; END IF; RETURN NEW; END; $$"
)
INSERT_0048: Final = (
    INSERT_HEAD
    + "descartado boolean; "
    + "BEGIN IF NEW.is_current IS NOT TRUE OR NEW.status = 'voided' THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado nuevo nace vigente y no anulado' "
    "USING ERRCODE = 'P0001'; END IF; "
    "IF NEW.rejected_by IS NOT NULL OR NEW.rejected_at IS NOT NULL "
    "OR NEW.reject_reason IS NOT NULL THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado nuevo no nace descartado' "
    "USING ERRCODE = 'P0001'; END IF; " + INSERT_TAIL_0048
)
SUCCESSOR_0040: Final = (
    "CREATE OR REPLACE FUNCTION results.require_successor() RETURNS trigger LANGUAGE plpgsql "
    "SECURITY INVOKER SET search_path = pg_catalog AS $$ "
    "BEGIN IF NEW.is_current IS FALSE AND NEW.status <> 'voided' AND NOT EXISTS "
    "(SELECT 1 FROM results.wod_results s WHERE s.supersedes_id = NEW.id) THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado apagado exige su sucesor' "
    "USING ERRCODE = 'P0001'; END IF; RETURN NULL; END; $$"
)
SUCCESSOR_0048: Final = (
    "CREATE OR REPLACE FUNCTION results.require_successor() RETURNS trigger LANGUAGE plpgsql "
    "SECURITY INVOKER SET search_path = pg_catalog AS $$ "
    "BEGIN IF NEW.is_current IS FALSE AND NEW.status <> 'voided' AND NEW.rejected_at IS NULL "
    "AND NOT EXISTS "
    "(SELECT 1 FROM results.wod_results s WHERE s.supersedes_id = NEW.id) THEN "
    "RAISE EXCEPTION 'results.wod_results: un resultado apagado exige su sucesor' "
    "USING ERRCODE = 'P0001'; END IF; RETURN NULL; END; $$"
)

ADD_COLUMNS: Final[tuple[str, ...]] = (
    "ALTER TABLE results.wod_results ADD COLUMN rejected_by uuid",
    "ALTER TABLE results.wod_results ADD COLUMN rejected_at timestamptz",
    "ALTER TABLE results.wod_results ADD COLUMN reject_reason text",
)
# [DECISIÓN DE DISEÑO] ADD CONSTRAINT valida la tabla bajo ACCESS EXCLUSIVE; con el volumen de un
# gimnasio es breve y las columnas nuevas son nulas, así que la validación no encuentra violaciones.
ADD_CHECKS: Final[tuple[str, ...]] = (
    "ALTER TABLE results.wod_results ADD CONSTRAINT ck_wod_results_reject_reason "
    "CHECK (reject_reason IS NULL OR reject_reason IN "
    "('marca_incorrecta', 'no_asistio', 'duplicado', 'otro'))",
    "ALTER TABLE results.wod_results ADD CONSTRAINT ck_wod_results_rejected_shape "
    "CHECK ((rejected_by IS NULL) = (rejected_at IS NULL) "
    "AND (rejected_at IS NULL) = (reject_reason IS NULL))",
    "ALTER TABLE results.wod_results ADD CONSTRAINT ck_wod_results_rejected_state "
    "CHECK (rejected_at IS NULL OR (status = 'pending' AND NOT is_current AND source = 'portal'))",
)
DROP_CHECKS: Final[tuple[str, ...]] = (
    "ALTER TABLE results.wod_results DROP CONSTRAINT ck_wod_results_rejected_state",
    "ALTER TABLE results.wod_results DROP CONSTRAINT ck_wod_results_rejected_shape",
    "ALTER TABLE results.wod_results DROP CONSTRAINT ck_wod_results_reject_reason",
)
DROP_COLUMNS: Final[tuple[str, ...]] = (
    "ALTER TABLE results.wod_results DROP COLUMN reject_reason",
    "ALTER TABLE results.wod_results DROP COLUMN rejected_at",
    "ALTER TABLE results.wod_results DROP COLUMN rejected_by",
)
ABORT_IF_REJECTED: Final = (
    "DO $$ BEGIN IF EXISTS (SELECT 1 FROM results.wod_results WHERE rejected_at IS NOT NULL) "
    "THEN RAISE EXCEPTION 'results.wod_results: hay resultados descartados; no se reescriben' "
    "USING ERRCODE = 'P0001'; END IF; END $$"
)


def upgrade() -> None:
    for sentencia in (*ADD_COLUMNS, *ADD_CHECKS):
        op.execute(sentencia)
    for sentencia in (UPDATE_0048, INSERT_0048, SUCCESSOR_0048):
        op.execute(sentencia)


def downgrade() -> None:
    op.execute(ABORT_IF_REJECTED)  # los descartes no se pierden ni se reescriben
    for sentencia in (UPDATE_0040, INSERT_0040, SUCCESSOR_0040):
        op.execute(sentencia)
    for sentencia in (*DROP_CHECKS, *DROP_COLUMNS):
        op.execute(sentencia)
