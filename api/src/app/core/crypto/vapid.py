"""Par de llaves VAPID (RFC 8292) para el web push (S10-D6; S10-D38, M-7).

Vive dentro del bus de cifrado porque usa `cryptography`: el resto de la aplicación (el canal
`notifications/channels/webpush.py`, el comando `vapid-keys`) solo ve cadenas.

- Pública: punto P-256 sin comprimir (65 bytes) en base64url sin relleno; es lo que el navegador
  recibe en `GET /me/push-public-key` y lo que `Settings.VAPID_PUBLIC_KEY` valida.
- Privada: el escalar de 32 bytes en base64url sin relleno (la forma `raw` que acepta `py_vapid`).
  Solo la leen el worker y `tools`; nunca se imprime ni se registra.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Final

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SCALAR_BYTES: Final = 32


@dataclass(frozen=True, slots=True)
class VapidPair:
    public: str
    private: str = field(repr=False)


def _b64url(crudo: bytes) -> str:
    return base64.urlsafe_b64encode(crudo).rstrip(b"=").decode("ascii")


def _public_of(clave: ec.EllipticCurvePrivateKey) -> str:
    return _b64url(clave.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def generate_vapid_pair() -> VapidPair:
    """Un par nuevo (P-256)."""
    clave = ec.generate_private_key(ec.SECP256R1())
    escalar = clave.private_numbers().private_value.to_bytes(SCALAR_BYTES, "big")
    return VapidPair(public=_public_of(clave), private=_b64url(escalar))


def public_from_private(private: str) -> str:
    """La pública de una privada `raw` (para comprobar que un par casa); `ValueError` si la
    privada no es un escalar P-256 válido (el mensaje nunca lleva el valor)."""
    try:
        crudo = base64.urlsafe_b64decode(private + "=" * (-len(private) % 4))
        clave = ec.derive_private_key(int.from_bytes(crudo, "big"), ec.SECP256R1())
    except ValueError:
        raise ValueError("llave privada VAPID inválida") from None
    return _public_of(clave)
