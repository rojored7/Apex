"""Formato de la firma `apx1.<key_id>.<alg>.<sig_b64url>` (US-027 T2; N-04; ADR-002).

Cuatro partes, sin nonce. `alg` en `SIGNATURE_ALGS` (`Ed25519` y `ML-DSA-65`; este último desde
S10-G1, en `backup.signature`). Funciones puras; los errores no incluyen la firma. Es, junto con
`local_provider.py`, el único archivo que importa `mldsa` (S10-D2).
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey

from app.core.crypto.errors import CryptoError

ED25519_PUBLIC_LEN: Final = 32
MLDSA65_PUBLIC_LEN: Final = 1952
MLDSA65_SIGNATURE_LEN: Final = 3309
SIGNATURE_PREFIX: Final = "apx1"
SIGNATURE_ALGS: Final[frozenset[str]] = frozenset({"Ed25519", "ML-DSA-65"})
_PARTS: Final = 4
_ALFABETO: Final = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


@dataclass(frozen=True)
class SignatureParts:
    key_id: UUID
    alg: str
    sig: bytes


def format_signature(key_id: UUID, alg: str, sig: bytes) -> str:
    if alg not in SIGNATURE_ALGS:
        raise CryptoError("unsupported", f"algoritmo de firma no soportado: {alg}")
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return ".".join([SIGNATURE_PREFIX, str(key_id).lower(), alg, sig_b64])


def parse_signature(signature: str) -> SignatureParts:
    partes = signature.split(".")
    if len(partes) != _PARTS:
        raise CryptoError("signature_invalid", "la firma debe tener exactamente cuatro partes")
    prefijo, key_texto, alg, sig_texto = partes
    if prefijo != SIGNATURE_PREFIX:
        raise CryptoError("signature_invalid", "la firma no tiene el prefijo apx1")
    try:
        key_id = UUID(key_texto)
    except ValueError:
        raise CryptoError("signature_invalid", "el key_id de la firma no es un UUID") from None
    if alg not in SIGNATURE_ALGS:
        raise CryptoError("signature_invalid", "la firma usa un algoritmo no soportado")
    if not sig_texto or any(c not in _ALFABETO for c in sig_texto):
        raise CryptoError("signature_invalid", "la firma no es base64url válido")
    try:
        sig = base64.urlsafe_b64decode(sig_texto + "=" * (-len(sig_texto) % 4))
    except (binascii.Error, ValueError):
        raise CryptoError("signature_invalid", "la firma no es base64url válido") from None
    return SignatureParts(key_id, alg, sig)


def verify_ed25519(public_key: str, data: bytes, signature: bytes) -> bool:
    """Verifica Ed25519 en proceso con la clave pública (base64 estándar de 32 bytes; S6-D62).

    `False` ante una firma que no corresponde, de largo incorrecto o una clave malformada; nunca
    devuelve `True` por una excepción tragada. No llama a ningún proveedor.
    """
    try:
        crudo = base64.b64decode(public_key, validate=True)
        if len(crudo) != ED25519_PUBLIC_LEN:
            return False
        Ed25519PublicKey.from_public_bytes(crudo).verify(signature, data)
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        return False
    return True


def verify_mldsa65(public_key: str, data: bytes, signature: bytes) -> bool:
    """Verifica ML-DSA-65 puro, de contexto vacío, con la pública (base64 estándar de 1.952 bytes).

    `False` ante una firma que no corresponde, de largo distinto de 3.309 o una clave malformada
    (S10-D55, S10-D78: es la forma que firma Transit `mldsa-65`, sin prehash ni contexto)."""
    try:
        crudo = base64.b64decode(public_key, validate=True)
        if len(crudo) != MLDSA65_PUBLIC_LEN or len(signature) != MLDSA65_SIGNATURE_LEN:
            return False
        MLDSA65PublicKey.from_public_bytes(crudo).verify(signature, data)
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        return False
    return True


def verify_signature(alg: str, public_key: str, data: bytes, signature: bytes) -> bool:
    """Despacha por el algoritmo de la FILA; un algoritmo desconocido da `False` (nunca cruza)."""
    if alg == "Ed25519":
        return verify_ed25519(public_key, data, signature)
    if alg == "ML-DSA-65":
        return verify_mldsa65(public_key, data, signature)
    return False
