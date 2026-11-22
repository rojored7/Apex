"""Algoritmo y llave de envoltura de cada fila de `crypto_keys` (S10-K1, US-198; S10-D49, S10-D58).

Revision ID: 0054_crypto_keys_wrap_alg
Revises: 0053_crypto_backup_signatures
Create Date: 2026-11-21

Añade a `crypto.crypto_keys`:
- `wrap_algorithm text` (nula hasta `0055`): cómo se envolvió el material. Vocabulario (CHECK
  `ck_crypto_keys_wrap_algorithm`): `A256GCMKW` (`apxw1` del proveedor local), `transit-aes256-gcm96`
  (`vault:v<n>:` de OpenBao), `ML-KEM-768` (K2) y `reference` (filas `sign`: guardan una referencia,
  no una envoltura);
- `wrap_key_id uuid` (nula): la fila `kem` que protege la DEK (K2); la llave foránea llega con `0056`.

Llenado DENTRO de la migración (S10-D6; excepción a la regla de datos 8, anotada en `CLAUDE.md`):
`sign` -> `reference`, `provider = 'local'` -> `A256GCMKW`, el resto -> `transit-aes256-gcm96`. Es
determinista por fila: no lee ni toca `wrapped_material` ni `updated_at` y pasa la guarda de `0025`,
que no nombra la columna. Tras el `UPDATE` el trigger diferido `crypto_keys_guard_cierre` deja
eventos pendientes y PostgreSQL rechazaría el `ALTER TABLE` siguiente (SQLSTATE 55006, sonda W0-5):
`SET CONSTRAINTS ... IMMEDIATE` los dispara ya y `DEFERRED` lo deja como estaba, porque `env.py`
corre todas las revisiones en una sola transacción.

`crypto.guard_keys_update()` pasa a ser el cuerpo LITERAL de `0025` (los archivos de versión no se
importan entre sí) más dos reglas: (1) `wrap_algorithm` y `wrap_key_id` solo cambian junto con
`wrapped_material`; (2) el api nunca las cambia. Como en `0025`, la migración aborta si el ancla no
está en el cuerpo.

`downgrade`: aborta si hay filas `ML-KEM-768` (la columna es lo único que las distingue), restaura el
cuerpo de `0025`, quita el CHECK y las dos columnas.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054_crypto_keys_wrap_alg"
down_revision: str | None = "0053_crypto_backup_signatures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ERR = "USING ERRCODE = 'check_violation'"
TRIGGER_CIERRE = "crypto.crypto_keys_guard_cierre"
VOCABULARIO = "'A256GCMKW', 'transit-aes256-gcm96', 'ML-KEM-768', 'reference'"

FILL_SQL = (
    "UPDATE crypto.crypto_keys SET wrap_algorithm = CASE "
    "WHEN purpose = 'sign' THEN 'reference' "
    "WHEN provider = 'local' THEN 'A256GCMKW' "
    "ELSE 'transit-aes256-gcm96' END"
)

# Cuerpo de `crypto.guard_keys_update()` tal como lo dejó `0025` (copia literal).
KEYS_0025_SQL = """
CREATE OR REPLACE FUNCTION crypto.guard_keys_update() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
DECLARE
    material_cambia boolean;
    proveedor_cambia boolean;
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'crypto.crypto_keys: las llaves nunca se borran' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_WHEN = 'AFTER' THEN
        -- Pasada diferida (crypto_keys_guard_cierre): las condiciones de H-2 sobre el estado final.
        IF current_user = 'apex_api' AND NEW.state IS DISTINCT FROM OLD.state THEN
            IF NOT EXISTS (
                SELECT 1 FROM crypto.crypto_keys k
                WHERE k.purpose = NEW.purpose AND k.data_class = NEW.data_class
                  AND k.state = 'active' AND k.version > NEW.version
            ) THEN
                RAISE EXCEPTION 'crypto.crypto_keys: falta la llave nueva active de la clase'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM crypto.crypto_jobs j
                WHERE j.kind = 'rotate' AND j.status = 'running'
                  AND j.data_class = NEW.data_class
            ) THEN
                RAISE EXCEPTION 'crypto.crypto_keys: falta el job de rotación running de la clase'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        RETURN NULL;
    END IF;
    IF OLD.public_key IS NOT NULL
       AND NEW.public_key IS DISTINCT FROM OLD.public_key THEN
        RAISE EXCEPTION 'crypto.crypto_keys: public_key no nula es inmutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.purpose IS DISTINCT FROM OLD.purpose
       OR NEW.data_class IS DISTINCT FROM OLD.data_class
       OR NEW.algorithm IS DISTINCT FROM OLD.algorithm
       OR NEW.version IS DISTINCT FROM OLD.version
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'crypto.crypto_keys: solo cambian state, rotated_*, '
            'provider y wrapped_material' USING ERRCODE = 'check_violation';
    END IF;
    IF current_user = 'apex_api' THEN
        IF NOT (OLD.purpose = 'encrypt' AND OLD.state = 'active'
                AND NEW.state = 'decrypt_only') THEN
            RAISE EXCEPTION 'crypto.crypto_keys: el api solo pasa una llave encrypt de active '
                'a decrypt_only' USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.provider IS DISTINCT FROM OLD.provider
           OR NEW.wrapped_material IS DISTINCT FROM OLD.wrapped_material THEN
            RAISE EXCEPTION 'crypto.crypto_keys: el api no cambia provider ni wrapped_material'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.rotated_at IS NULL OR NEW.rotated_by IS NULL
           OR NEW.rotated_by = '00000000-0000-0000-0000-000000000001'::uuid
           OR NOT EXISTS (SELECT 1 FROM auth.users u WHERE u.id = NEW.rotated_by) THEN
            RAISE EXCEPTION 'crypto.crypto_keys: rotated_at y rotated_by reales' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    material_cambia := NEW.wrapped_material IS DISTINCT FROM OLD.wrapped_material;
    proveedor_cambia := NEW.provider IS DISTINCT FROM OLD.provider;
    IF proveedor_cambia AND NOT material_cambia THEN
        RAISE EXCEPTION 'crypto.crypto_keys: provider solo cambia junto con wrapped_material'
            USING ERRCODE = 'check_violation';
    END IF;
    IF material_cambia THEN
        IF length(NEW.wrapped_material) = 0 THEN
            RAISE EXCEPTION 'crypto.crypto_keys: wrapped_material no puede quedar vacío' USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.provider NOT IN ('local', 'openbao') THEN
            RAISE EXCEPTION 'crypto.crypto_keys: proveedor no permitido (%)', NEW.provider USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.state IS DISTINCT FROM OLD.state THEN
            RAISE EXCEPTION 'crypto.crypto_keys: state no cambia junto con wrapped_material'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
        (OLD.state = 'active' AND NEW.state IN ('decrypt_only', 'retired'))
        OR (OLD.state = 'decrypt_only' AND NEW.state = 'retired')
    ) THEN
        RAISE EXCEPTION 'crypto.crypto_keys: transición de estado no permitida (% -> %)',
            OLD.state, NEW.state USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

# Las dos reglas nuevas entran tras el bloque de columnas inmutables y antes de la rama del api.
_ANCLA = "    IF current_user = 'apex_api' THEN\n        IF NOT (OLD.purpose = 'encrypt'"
_REGLAS = f"""    IF current_user = 'apex_api'
       AND (NEW.wrap_algorithm IS DISTINCT FROM OLD.wrap_algorithm
            OR NEW.wrap_key_id IS DISTINCT FROM OLD.wrap_key_id) THEN
        RAISE EXCEPTION 'crypto.crypto_keys: el api no cambia wrap_algorithm ni wrap_key_id' {ERR};
    END IF;
    IF NEW.wrapped_material IS NOT DISTINCT FROM OLD.wrapped_material
       AND (NEW.wrap_algorithm IS DISTINCT FROM OLD.wrap_algorithm
            OR NEW.wrap_key_id IS DISTINCT FROM OLD.wrap_key_id) THEN
        RAISE EXCEPTION 'crypto.crypto_keys: wrap_algorithm y wrap_key_id solo cambian junto con '
            'wrapped_material' {ERR};
    END IF;
"""
KEYS_0054_SQL = KEYS_0025_SQL.replace(_ANCLA, _REGLAS + _ANCLA, 1)

if KEYS_0054_SQL == KEYS_0025_SQL:  # pragma: no cover
    raise RuntimeError("0054: el ancla de las reglas nuevas no está en el cuerpo de 0025")


def _abortar_si_hay_ml_kem() -> None:
    bind = op.get_bind()
    cuenta = bind.execute(
        sa.text("SELECT count(*) FROM crypto.crypto_keys WHERE wrap_algorithm = 'ML-KEM-768'")
    ).scalar_one()
    if cuenta:
        raise RuntimeError(
            f"0054 downgrade aborta: {cuenta} fila(s) con wrap_algorithm ML-KEM-768; "
            "vuelva a envolverlas con la envoltura clásica antes de bajar (rewrap-keys --to classic)"
        )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE crypto.crypto_keys ADD COLUMN wrap_algorithm text")
    op.execute("ALTER TABLE crypto.crypto_keys ADD COLUMN wrap_key_id uuid")
    op.execute(FILL_SQL)
    op.execute(f"SET CONSTRAINTS {TRIGGER_CIERRE} IMMEDIATE")
    op.execute(f"SET CONSTRAINTS {TRIGGER_CIERRE} DEFERRED")
    # Directo, sin NOT VALID: la transaccion ya tiene el candado del ADD COLUMN y son decenas de filas.
    op.execute(
        "ALTER TABLE crypto.crypto_keys ADD CONSTRAINT ck_crypto_keys_wrap_algorithm "
        f"CHECK (wrap_algorithm IN ({VOCABULARIO}))"
    )
    op.execute(KEYS_0054_SQL)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _abortar_si_hay_ml_kem()
    op.execute(KEYS_0025_SQL)
    op.execute("ALTER TABLE crypto.crypto_keys DROP CONSTRAINT ck_crypto_keys_wrap_algorithm")
    op.execute("ALTER TABLE crypto.crypto_keys DROP COLUMN wrap_key_id")
    op.execute("ALTER TABLE crypto.crypto_keys DROP COLUMN wrap_algorithm")
