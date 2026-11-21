"""Autoverificación de una llave de firma antes de crear su fila (S10-G1; L-12, S10-D55).

`prepare_sign_key` pide al proveedor la referencia y la pública de la llave de la clase, le hace
firmar un mensaje fijo y verifica la firma EN PROCESO con esa pública y con el algoritmo pedido.
Todo rechazo es `SignKeyRejected` con un texto fijo: nunca el del custodio, ni rutas ni material.
Sin base ni red propias; el `KeyProvider` es quien habla con el custodio.
"""

from __future__ import annotations

from typing import Final

from app.core.crypto.errors import CryptoError, CryptoUnavailable
from app.core.crypto.provider import KeyProvider
from app.core.crypto.sign_keys import spec_for
from app.core.crypto.signature import verify_signature

SELFTEST_MESSAGE: Final = b"apex-init-keys-selftest-v1"
NO_INTEROPERA: Final = (
    "Transit no interopera con ML-DSA-65 (la llave no existe o su firma no verifica en proceso); "
    "si el custodio no admite ML-DSA-65, cree antes apex-sign-backup como ed25519 y repita con "
    "--algorithm Ed25519"
)
LLAVE_OTRO_ALGORITMO: Final = "la llave de Transit no es del algoritmo pedido"
AUTOVERIFICACION: Final = "la autoverificación de la llave de firma falló: no se crea la fila"


class SignKeyRejected(ValueError):
    """La llave de firma no pasa la autoverificación; el texto es fijo."""


def _fallo(proveedor: KeyProvider, algoritmo: str) -> SignKeyRejected:
    if proveedor.name == "openbao":
        return SignKeyRejected(NO_INTEROPERA if algoritmo == "ML-DSA-65" else LLAVE_OTRO_ALGORITMO)
    return SignKeyRejected(AUTOVERIFICACION)


async def prepare_sign_key(
    proveedor: KeyProvider, data_class: str, algoritmo: str
) -> tuple[str, str]:
    """`(referencia, pública)` de la llave de la clase, ya autoverificada."""
    spec = spec_for(data_class)
    if proveedor.name == "local" and algoritmo != spec.default_algorithm:
        raise SignKeyRejected(
            f"con el proveedor local {data_class} siempre es {spec.default_algorithm}"
        )
    referencia = proveedor.sign_key_ref(data_class)
    try:
        info = await proveedor.key_info(referencia)
        publica = await proveedor.sign_public_key(referencia)
        firma = await proveedor.sign(referencia, SELFTEST_MESSAGE)
    except CryptoUnavailable:
        raise
    except CryptoError as error:
        if proveedor.name == "openbao":
            raise _fallo(proveedor, algoritmo) from None
        raise SignKeyRejected(f"la llave de firma no está disponible: {error.code}") from None
    if info.algorithm != algoritmo or not verify_signature(
        algoritmo, publica, SELFTEST_MESSAGE, firma
    ):
        raise _fallo(proveedor, algoritmo)
    return referencia, publica
