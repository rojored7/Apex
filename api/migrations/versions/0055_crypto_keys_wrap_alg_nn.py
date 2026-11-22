"""`wrap_algorithm` obligatoria y relleno al insertar (S10-K1, US-198; S10-D58).

Revision ID: 0055_crypto_keys_wrap_alg_nn
Revises: 0054_crypto_keys_wrap_alg
Create Date: 2026-11-21

- Aborta nombrando el conteo (nunca valores) si queda alguna fila con `wrap_algorithm` nulo; `0054`
  las llenó todas, así que solo ocurre si algo insertó filas entre las dos revisiones.
- `ALTER COLUMN wrap_algorithm SET NOT NULL` (la tabla tiene decenas de filas).
- Función `crypto.fill_wrap_algorithm()` y trigger `crypto_keys_fill_wrap` `BEFORE INSERT`, por fila,
  `ENABLE ALWAYS`: si llega nula la llena con la regla de `0054` (`sign` -> `reference`, `local` ->
  `A256GCMKW`, el resto -> `transit-aes256-gcm96`). Efecto: un `INSERT` que no conoce la columna (la
  imagen anterior tras un rollback de imagen, el `ORM` con `server_default=FetchedValue()` sin
  asignar, las construcciones de `CryptoKey(...)` de las pruebas) sigue valiendo.

`downgrade`: quita el trigger y la función y deja la columna nula otra vez.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055_crypto_keys_wrap_alg_nn"
down_revision: str | None = "0054_crypto_keys_wrap_alg"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CREATE_FUNCTION = """
CREATE FUNCTION crypto.fill_wrap_algorithm() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    IF NEW.wrap_algorithm IS NULL THEN
        NEW.wrap_algorithm := CASE
            WHEN NEW.purpose = 'sign' THEN 'reference'
            WHEN NEW.provider = 'local' THEN 'A256GCMKW'
            ELSE 'transit-aes256-gcm96' END;
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    nulas = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM crypto.crypto_keys WHERE wrap_algorithm IS NULL"))
        .scalar_one()
    )
    if nulas:
        raise RuntimeError(
            f"0055_crypto_keys_wrap_alg_nn aborta: {nulas} fila(s) de crypto.crypto_keys con "
            "wrap_algorithm nulo; llénelas con la regla de 0054 antes de migrar"
        )
    op.execute("ALTER TABLE crypto.crypto_keys ALTER COLUMN wrap_algorithm SET NOT NULL")
    op.execute(CREATE_FUNCTION)
    op.execute(
        "CREATE TRIGGER crypto_keys_fill_wrap BEFORE INSERT ON crypto.crypto_keys "
        "FOR EACH ROW EXECUTE FUNCTION crypto.fill_wrap_algorithm()"
    )
    op.execute("ALTER TABLE crypto.crypto_keys ENABLE ALWAYS TRIGGER crypto_keys_fill_wrap")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TRIGGER crypto_keys_fill_wrap ON crypto.crypto_keys")
    op.execute("DROP FUNCTION crypto.fill_wrap_algorithm()")
    op.execute("ALTER TABLE crypto.crypto_keys ALTER COLUMN wrap_algorithm DROP NOT NULL")
