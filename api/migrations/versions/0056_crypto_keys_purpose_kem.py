# ruff: noqa: S608
"""Propósito `kem`, forma del material y referencia entre filas de `crypto_keys` (S10-K2, US-198).

Revision ID: 0056_crypto_keys_purpose_kem
Revises: 0055_crypto_keys_wrap_alg_nn
Create Date: 2026-11-21

S10-D49, S10-D50, S10-D52; H-1, L-10. Sobre `crypto.crypto_keys`:
- `purpose = 'kem'` y `algorithm = 'ML-KEM-768'` entran a `ck_crypto_keys_purpose`,
  `ck_crypto_keys_algorithm` y `ck_crypto_keys_purpose_algorithm`. `public_key` pasa a ser
  obligatoria para `sign` Y `kem` (`ck_crypto_keys_sign_iff_public_key`) y en la `kem` mide 1.580
  caracteres, los 1.184 bytes de la pública en base64 (`ck_crypto_keys_kem_public`);
- `ck_crypto_keys_wrap_shape` (L-10) ata `wrap_algorithm` a la forma del material y a `wrap_key_id`:
  `A256GCMKW` empieza por `apxw1`, `transit-aes256-gcm96` por `vault:v`, `ML-KEM-768` mide 1.173
  bytes, empieza por `apxk1` y exige `wrap_key_id`, `reference` solo vale para `sign`. La semilla de
  la `kem` se envuelve con la KEK (clásica), nunca con ML-KEM. Si alguna fila existente no cumple,
  la migración aborta nombrando el conteo (nunca valores);
- llave foránea `fk_crypto_keys_wrap_key_id_crypto_keys` y el trigger `crypto_keys_check_wrap_ref`
  (`BEFORE INSERT OR UPDATE OF wrap_key_id`, `ENABLE ALWAYS`): la fila apuntada debe ser una
  `kem` no retirada (una FK sola no mira el propósito);
- `crypto.guard_keys_update()` suma una regla al cuerpo vigente (`0054`): una `kem` no pasa a
  `retired` mientras alguna DEK no retirada dependa de ella (`wrap_key_id`). El cuerpo se lee de
  `pg_proc` y se parchea en el ancla; si el ancla no está, la migración aborta.

`downgrade`: aborta si hay filas `kem` (las DEK `ML-KEM-768` no pueden existir sin ellas), quita la
regla de la guarda, el trigger, la función, la FK y los CHECK nuevos, y restaura los de `0054`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0056_crypto_keys_purpose_kem"
down_revision: str | None = "0055_crypto_keys_wrap_alg_nn"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ERR = "USING ERRCODE = 'check_violation'"
TABLA = "crypto.crypto_keys"

WRAP_SHAPE = (
    "(wrap_algorithm = 'A256GCMKW' AND purpose IN ('encrypt', 'index', 'kem') "
    "AND wrap_key_id IS NULL AND substring(wrapped_material FROM 1 FOR 5) = 'apxw1'::bytea) OR "
    "(wrap_algorithm = 'transit-aes256-gcm96' AND purpose IN ('encrypt', 'index', 'kem') "
    "AND wrap_key_id IS NULL AND substring(wrapped_material FROM 1 FOR 7) = 'vault:v'::bytea) OR "
    "(wrap_algorithm = 'ML-KEM-768' AND purpose IN ('encrypt', 'index') "
    "AND wrap_key_id IS NOT NULL AND length(wrapped_material) = 1173 "
    "AND substring(wrapped_material FROM 1 FOR 5) = 'apxk1'::bytea) OR "
    "(wrap_algorithm = 'reference' AND purpose = 'sign' AND wrap_key_id IS NULL)"
)

PURPOSE_NUEVO = "purpose IN ('encrypt', 'index', 'sign', 'kem')"
PURPOSE_VIEJO = "purpose IN ('encrypt', 'index', 'sign')"
ALGORITHM_NUEVO = "algorithm IN ('A256GCM', 'HMAC-SHA256', 'Ed25519', 'ML-DSA-65', 'ML-KEM-768')"
ALGORITHM_VIEJO = "algorithm IN ('A256GCM', 'HMAC-SHA256', 'Ed25519', 'ML-DSA-65')"
_PA_BASE = (
    "(purpose = 'encrypt' AND algorithm = 'A256GCM') OR "
    "(purpose = 'index' AND algorithm = 'HMAC-SHA256') OR "
    "(purpose = 'sign' AND algorithm IN ('Ed25519', 'ML-DSA-65'))"
)
PURPOSE_ALGORITHM_NUEVO = _PA_BASE + " OR (purpose = 'kem' AND algorithm = 'ML-KEM-768')"
PURPOSE_ALGORITHM_VIEJO = _PA_BASE
SIGN_PUBLIC_NUEVO = "(purpose IN ('sign', 'kem')) = (public_key IS NOT NULL)"
SIGN_PUBLIC_VIEJO = "(purpose = 'sign') = (public_key IS NOT NULL)"

CHECKS = (
    ("purpose", PURPOSE_NUEVO, PURPOSE_VIEJO),
    ("algorithm", ALGORITHM_NUEVO, ALGORITHM_VIEJO),
    ("purpose_algorithm", PURPOSE_ALGORITHM_NUEVO, PURPOSE_ALGORITHM_VIEJO),
    ("sign_iff_public_key", SIGN_PUBLIC_NUEVO, SIGN_PUBLIC_VIEJO),
)

CHECK_REF_FUNCTION = f"""
CREATE FUNCTION crypto.check_wrap_ref() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    -- FOR SHARE: un retiro concurrente de la kem espera a este INSERT y su guarda ve la DEK nueva.
    IF NEW.wrap_key_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM crypto.crypto_keys k
        WHERE k.id = NEW.wrap_key_id AND k.purpose = 'kem' AND k.state <> 'retired'
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'crypto.crypto_keys: wrap_key_id debe apuntar a una fila kem no retirada'
            {ERR};
    END IF;
    RETURN NEW;
END;
$$
"""

# La regla nueva entra antes de la rama del api de las dos reglas de `0054` (su primera línea).
_ANCLA = (
    "    IF current_user = 'apex_api'\n"
    "       AND (NEW.wrap_algorithm IS DISTINCT FROM OLD.wrap_algorithm"
)
_REGLA = f"""    IF OLD.purpose = 'kem' AND NEW.state = 'retired'
       AND OLD.state IS DISTINCT FROM 'retired'
       AND EXISTS (SELECT 1 FROM crypto.crypto_keys d
                   WHERE d.wrap_key_id = OLD.id AND d.state <> 'retired') THEN
        RAISE EXCEPTION 'crypto.crypto_keys: la llave kem tiene DEK dependientes sin retirar' {ERR};
    END IF;
"""


def _guarda(cuerpo: str) -> str:
    return (
        "CREATE OR REPLACE FUNCTION crypto.guard_keys_update() RETURNS trigger\n"
        "LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$"
        f"{cuerpo}$$"
    )


def _cuerpo_actual() -> str:
    cuerpo = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'crypto' AND p.proname = 'guard_keys_update'"
            )
        )
        .scalar_one()
    )
    return str(cuerpo)


def _contar(sql: str) -> int:
    return int(op.get_bind().execute(sa.text(sql)).scalar_one())


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    malas = _contar(f"SELECT count(*) FROM {TABLA} WHERE NOT ({WRAP_SHAPE})")
    if malas:
        raise RuntimeError(
            f"0056_crypto_keys_purpose_kem aborta: {malas} fila(s) de crypto.crypto_keys no "
            "cumplen ck_crypto_keys_wrap_shape (wrap_algorithm no coincide con la forma del "
            "material); "
            "corrija wrap_algorithm o el material antes de migrar"
        )
    for nombre, nuevo, _viejo in CHECKS:
        op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT ck_crypto_keys_{nombre}")
        op.execute(f"ALTER TABLE {TABLA} ADD CONSTRAINT ck_crypto_keys_{nombre} CHECK ({nuevo})")
    op.execute(f"ALTER TABLE {TABLA} ADD CONSTRAINT ck_crypto_keys_wrap_shape CHECK ({WRAP_SHAPE})")
    op.execute(
        f"ALTER TABLE {TABLA} ADD CONSTRAINT ck_crypto_keys_kem_public "
        "CHECK (purpose <> 'kem' OR length(public_key) = 1580)"
    )
    op.execute(
        f"ALTER TABLE {TABLA} ADD CONSTRAINT fk_crypto_keys_wrap_key_id_crypto_keys "
        f"FOREIGN KEY (wrap_key_id) REFERENCES {TABLA} (id)"
    )
    op.execute(CHECK_REF_FUNCTION)
    op.execute(
        f"CREATE TRIGGER crypto_keys_check_wrap_ref BEFORE INSERT OR UPDATE OF wrap_key_id "
        f"ON {TABLA} FOR EACH ROW EXECUTE FUNCTION crypto.check_wrap_ref()"
    )
    op.execute(f"ALTER TABLE {TABLA} ENABLE ALWAYS TRIGGER crypto_keys_check_wrap_ref")
    cuerpo = _cuerpo_actual()
    if _ANCLA not in cuerpo:
        raise RuntimeError("0056: el ancla de la regla de la kem no está en la guarda vigente")
    op.execute(_guarda(cuerpo.replace(_ANCLA, _REGLA + _ANCLA, 1)))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    kems = _contar(f"SELECT count(*) FROM {TABLA} WHERE purpose = 'kem'")
    if kems:
        raise RuntimeError(
            f"0056 downgrade aborta: {kems} fila(s) kem (las llaves nunca se borran, tampoco las "
            "retiradas); baje solo con una base sin filas kem"
        )
    actual = _cuerpo_actual()
    if _REGLA not in actual:
        raise RuntimeError("0056 downgrade: la regla de la kem no está en la guarda vigente")
    op.execute(_guarda(actual.replace(_REGLA, "", 1)))
    op.execute(f"DROP TRIGGER crypto_keys_check_wrap_ref ON {TABLA}")
    op.execute("DROP FUNCTION crypto.check_wrap_ref()")
    op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT fk_crypto_keys_wrap_key_id_crypto_keys")
    op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT ck_crypto_keys_kem_public")
    op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT ck_crypto_keys_wrap_shape")
    for nombre, _nuevo, viejo in reversed(CHECKS):
        op.execute(f"ALTER TABLE {TABLA} DROP CONSTRAINT ck_crypto_keys_{nombre}")
        op.execute(f"ALTER TABLE {TABLA} ADD CONSTRAINT ck_crypto_keys_{nombre} CHECK ({viejo})")
