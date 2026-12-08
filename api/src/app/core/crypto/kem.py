"""Envoltura ML-KEM-768 de las DEK: formato `apxk1` (S10-D48, S10-D59; H-1; ADR-009).

Puro: sin base, sin red, sin estado. Es el ÚNICO archivo de `src/` que importa `mlkem` y `hpke`
(`tests/architecture/test_banned_imports.py`). El formato se congeló en S10-K0 y no se toca:

    wrapped = b"apxk1" || enc || ct || tag          5 + 1.088 + 48 + 32 = 1.173 bytes
    info    = b"apx-dek-wrap-kem-v1\n" + key_id + b"\n" + kem_id     (UUID en minúscula, ASCII)
    tag     = HMAC-SHA-256(K_auth, info || enc || ct)
    K_auth  = HKDF-SHA-256(semilla, salt=None, info=b"apx-dek-wrap-auth-v1")

Poner la semilla y la DEK en ceros es de MEJOR ESFUERZO (PY-L2, SEC-L2; S10-D106): solo el
`bytearray` que se pasa se borra; las copias inmutables `bytes` de Python (la derivada para la
privada, `K_auth`, la DEK devuelta) no se pueden borrar y viven hasta que el recolector las libera.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from typing import Final
from uuid import UUID

from cryptography.hazmat.primitives import hashes, hpke, serialization
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.crypto.errors import CryptoError

SEED_LEN: Final = 64
PUBLIC_LEN: Final = 1184
DEK_LEN: Final = 32
KEM_PREFIX: Final = b"apxk1"
ENC_LEN: Final = 1088
CT_LEN: Final = DEK_LEN + 16
TAG_LEN: Final = 32
KEM_WRAPPED_LEN: Final = len(KEM_PREFIX) + ENC_LEN + CT_LEN + TAG_LEN
INFO_PREFIX: Final = b"apx-dek-wrap-kem-v1\n"
AUTH_INFO: Final = b"apx-dek-wrap-auth-v1"


_FALLO: Final = "la envoltura no se pudo abrir"
UNWRAP_MESSAGE: Final = _FALLO
"""El mensaje único de todo fallo de apertura (lo reutiliza `envelope.KemWrapRejected`)."""


def _fallo() -> CryptoError:
    """El ÚNICO error de apertura: mismo código y mismo mensaje en todo fallo (sin oráculo)."""
    return CryptoError("unwrap_failed", _FALLO)


def _suite() -> hpke.Suite:
    return hpke.Suite(hpke.KEM.MLKEM768, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)


def _private(seed: bytes | bytearray) -> MLKEM768PrivateKey:
    if len(seed) != SEED_LEN:
        raise _fallo()
    return MLKEM768PrivateKey.from_seed_bytes(bytes(seed))


def _tag(seed: bytes | bytearray, info: bytes, enc_ct: bytes) -> bytes:
    k_auth = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=AUTH_INFO).derive(
        bytes(seed)
    )
    return hmac.new(k_auth, info + enc_ct, hashlib.sha256).digest()


def new_seed() -> bytearray:
    """Semilla nueva de 64 bytes del sistema operativo, en un `bytearray` que quien llama pone en
    ceros al terminar."""
    return bytearray(os.urandom(SEED_LEN))


def public_from_seed(seed: bytes | bytearray) -> str:
    """Pública ML-KEM-768 (1.184 bytes) derivada de la semilla, en base64 estándar."""
    publica = _private(seed).public_key()
    crudo = publica.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(crudo).decode("ascii")


def kem_info(key_id: UUID, kem_id: UUID) -> bytes:
    """`info` de HPKE y de la etiqueta: ata la envoltura a la fila de la DEK y a la fila `kem`."""
    return (
        INFO_PREFIX
        + str(key_id).lower().encode("ascii")
        + b"\n"
        + str(kem_id).lower().encode("ascii")
    )


def kem_seal(seed: bytes | bytearray, dek: bytes | bytearray, key_id: UUID, kem_id: UUID) -> bytes:
    """Envuelve `dek` con la pública DERIVADA de `seed` (nunca la de la columna) y la autentica."""
    if len(dek) != DEK_LEN:
        raise CryptoError("unsupported", "la DEK mide 32 bytes")
    if len(seed) != SEED_LEN:
        raise CryptoError("unsupported", "la semilla mide 64 bytes")
    info = kem_info(key_id, kem_id)
    enc_ct = _suite().encrypt(bytes(dek), _private(seed).public_key(), info)
    return KEM_PREFIX + enc_ct + _tag(seed, info, enc_ct)


def kem_open(seed: bytes | bytearray, wrapped: bytes, key_id: UUID, kem_id: UUID) -> bytes:
    """Abre una envoltura `apxk1`; la etiqueta se comprueba ANTES de desencapsular."""
    if len(seed) != SEED_LEN or len(wrapped) != KEM_WRAPPED_LEN:
        raise _fallo()
    if not hmac.compare_digest(wrapped[: len(KEM_PREFIX)], KEM_PREFIX):
        raise _fallo()
    enc_ct = wrapped[len(KEM_PREFIX) : -TAG_LEN]
    info = kem_info(key_id, kem_id)
    # La etiqueta va ANTES de desencapsular: sin ella no se toca ML-KEM ni AES-GCM (H-1).
    if not hmac.compare_digest(wrapped[-TAG_LEN:], _tag(seed, info, enc_ct)):
        raise _fallo()
    try:
        dek = _suite().decrypt(enc_ct, _private(seed), info)
    except Exception as exc:  # InvalidTag, ValueError de HPKE: un solo mensaje
        raise _fallo() from exc
    if len(dek) != DEK_LEN:
        raise _fallo()
    return dek


__all__ = [
    "KEM_PREFIX",
    "KEM_WRAPPED_LEN",
    "PUBLIC_LEN",
    "SEED_LEN",
    "CryptoError",
    "kem_info",
    "kem_open",
    "kem_seal",
    "new_seed",
    "public_from_seed",
]
