"""Prueba de una KEK exportada contra las DEK envueltas de la base (S4B-B3a; S4B-D58, S4B-D62).

`verify_wrapped` abre cada DEK `active` y `decrypt_only` con `AESGCM` y `parse_wrapped` (nunca las
`retired`: su KEK pudo ser otra) y pone en ceros el `bytearray` de la KEK al terminar, haya o no
fallos. `load_wrapped` es una consulta de solo lectura propia de `core/crypto`: una sola sentencia
`SELECT` sobre `crypto.crypto_keys`. Ninguna función imprime, registra ni conserva la KEK, y el
módulo no expone un lector de ella.
"""

from __future__ import annotations

import hmac
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto.archive import VerifyKekResult
from app.core.crypto.errors import CryptoError
from app.core.crypto.local_provider import WRAP_AAD, parse_wrapped
from app.core.crypto.models import WRAPPED_PURPOSES, CryptoKey

CLASSIC_LOCAL: Final = "A256GCMKW"
"""`wrap_algorithm` de la envoltura que abre la KEK local (`apxw1`, AES-GCM)."""
VERIFIED_STATES: Final = frozenset({"active", "decrypt_only"})
"""Estados cuyas DEK deben abrirse con la KEK exportada; las `retired` no cuentan."""


@dataclass(frozen=True)
class WrappedDek:
    """Una fila de `crypto.crypto_keys` con su material envuelto (nunca la DEK en claro)."""

    key_id: str
    version: int
    state: str
    wrapped_material: bytes
    wrap_algorithm: str = CLASSIC_LOCAL
    wrap_key_id: str | None = None

    def __repr__(self) -> str:  # sin el material envuelto
        return f"WrappedDek(key_id={self.key_id!r}, version={self.version}, state={self.state!r})"


def _opens(aead: AESGCM, wrapped: bytes) -> bool:
    try:
        nonce, cifrado = parse_wrapped(wrapped)
        aead.decrypt(nonce, cifrado, WRAP_AAD)
    except (CryptoError, InvalidTag):
        return False
    return True


def verify_wrapped(
    kek: bytearray, wrapped: Sequence[WrappedDek], *, current: bytearray | None = None
) -> VerifyKekResult:
    """Prueba `unwrap` de cada DEK `active`/`decrypt_only` con `kek`; deja `kek` en ceros.

    Con `current` (la KEK del archivo vivo) compara en tiempo constante y también lo deja en
    ceros (S5-D187).
    """
    try:
        aead = AESGCM(bytes(kek))
        contadas = [d for d in wrapped if d.state in VERIFIED_STATES]
        if any(d.wrap_algorithm != CLASSIC_LOCAL for d in contadas):
            raise CryptoError("unsupported", "este algoritmo de envoltura no se verifica hasta K2")
        fallidas = tuple(d.key_id for d in contadas if not _opens(aead, d.wrapped_material))
        if current is None:
            return VerifyKekResult(total=len(contadas), failed_key_ids=fallidas)
        igual = hmac.compare_digest(kek, current)
        return VerifyKekResult(len(contadas), fallidas, file_checked=True, file_matches=igual)
    finally:
        kek[:] = bytes(len(kek))
        if current is not None:
            current[:] = bytes(len(current))


async def local_kek_present(session: AsyncSession, *, file_present: bool) -> bool:
    """Existe una KEK local: el archivo `kek.bin` (`file_present`) o alguna fila de
    `WRAPPED_PURPOSES`
    con `provider = 'local'` o envoltura `A256GCMKW` (cualquier estado; la unión es la lectura
    conservadora para `retire-local-kek`). Las filas `sign` locales guardan una
    referencia a la semilla y no se envuelven con la KEK: no cuentan. Sin KEK local la
    KEK vive solo en OpenBao (ADR-005) y la prueba de custodia es la instantánea del respaldo."""
    if file_present:
        return True
    consulta = (
        select(func.count())
        .select_from(CryptoKey)
        .where(
            or_(CryptoKey.provider == "local", CryptoKey.wrap_algorithm == CLASSIC_LOCAL),
            CryptoKey.purpose.in_(WRAPPED_PURPOSES),
        )
    )
    return int(await session.scalar(consulta) or 0) > 0


async def load_wrapped(session: AsyncSession) -> list[WrappedDek]:
    """Lee las filas `local` de `crypto_keys` (solo lectura, una consulta `SELECT`).

    Solo las `local`: las de OpenBao no se abren con la KEK local (S5-D187). Solo los propósitos de
    `WRAPPED_PURPOSES`: la fila `sign` (S6-D81) guarda una referencia a la semilla, no una DEK
    envuelta, y no se abre con `AESGCM`. Cada fila trae su `wrap_algorithm` y `wrap_key_id`.
    """
    filas = await session.execute(
        select(
            CryptoKey.id,
            CryptoKey.version,
            CryptoKey.state,
            CryptoKey.wrapped_material,
            CryptoKey.wrap_algorithm,
            CryptoKey.wrap_key_id,
        )
        .where(CryptoKey.provider == "local", CryptoKey.purpose.in_(WRAPPED_PURPOSES))
        .order_by(CryptoKey.purpose, CryptoKey.data_class, CryptoKey.version)
    )
    return [
        WrappedDek(str(i), int(v), str(s), bytes(m), str(a), None if k is None else str(k))
        for i, v, s, m, a, k in filas.all()
    ]
