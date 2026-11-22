"""Material de prueba con la forma real de una envoltura (S10-K2, L-10; `0056`).

Desde `0056` una fila de `crypto.crypto_keys` no admite `wrapped_material` sin el prefijo de su
`wrap_algorithm`. Las fábricas que insertan una fila a mano usan estas constantes en lugar de
`\\x00` o `b"x"`; no son una envoltura que abra, solo cumplen la forma.
"""

from __future__ import annotations

from typing import Final

APXW1: Final = b"apxw1" + bytes(40)
"""Forma de `A256GCMKW` (proveedor local)."""
VAULT: Final = b"vault:v1:" + b"x" * 40
"""Forma de `transit-aes256-gcm96` (OpenBao)."""
REFERENCIA: Final = b"local:sign-ed25519"
"""Referencia de una fila `sign` (`wrap_algorithm = 'reference'`)."""
SQL_APXW1: Final = "convert_to('apxw1' || repeat('0', 40), 'UTF8')"
"""`APXW1` como expresión SQL para los `INSERT` escritos a mano."""
HEX_APXW1: Final = "\\x" + APXW1.hex()
"""`APXW1` como literal `bytea` hexadecimal (`'\\x6170...'`)."""
