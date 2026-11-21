"""Llave de firma por clase de dato (S10-G1; S10-D55; M-12, L-12).

El puerto `KeyProvider` ya no supone UNA llave de firma por proveedor: cada clase de firma
(`audit.signature`, `backup.signature`) tiene su referencia local, su archivo, su llave Transit y
los algoritmos que admite. Todo es puro: sin base, sin red y sin leer ningún archivo.

La llave ML-DSA local vive SIEMPRE en `sign/`, bajo la raíz fija del volumen (`exposure.KEYS_ROOT`),
nunca derivada de `CRYPTO_LOCAL_SIGNING_KEY_PATH` (M-12): así `--migrate-layout --reverse` no la
mueve a `custody/`, que el api monta.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from app.core.crypto import exposure
from app.core.crypto.errors import CryptoError

ALG_ED25519: Final = "Ed25519"
ALG_MLDSA65: Final = "ML-DSA-65"
SIGN_DIRNAME: Final = "sign"
MLDSA_FILENAME: Final = "sign-mldsa65.key"
ED25519_FILENAME: Final = "sign-ed25519.key"


@dataclass(frozen=True)
class SignKeySpec:
    data_class: str
    local_ref: str
    local_file: str
    transit_key: str
    algorithms: tuple[str, ...]

    @property
    def default_algorithm(self) -> str:
        return self.algorithms[0]


SIGN_KEYS: Final[dict[str, SignKeySpec]] = {
    "audit.signature": SignKeySpec(
        "audit.signature",
        "local:sign-ed25519",
        ED25519_FILENAME,
        "apex-sign-audit",
        (ALG_ED25519,),
    ),
    "backup.signature": SignKeySpec(
        "backup.signature",
        "local:sign-mldsa65",
        MLDSA_FILENAME,
        "apex-sign-backup",
        (ALG_MLDSA65, ALG_ED25519),
    ),
}


def spec_for(data_class: str) -> SignKeySpec:
    try:
        return SIGN_KEYS[data_class]
    except KeyError:
        raise CryptoError(
            "unknown_data_class", f"la clase {data_class} no tiene llave de firma"
        ) from None


def ref_is_valid(provider: str, data_class: str, ref: str) -> bool:
    """La referencia de una fila `sign` es la de SU clase y su proveedor: la local exacta o, con
    OpenBao, el nombre de la llave Transit (con sufijo opcional) de esa clase; nada más."""
    spec = SIGN_KEYS.get(data_class)
    if spec is None:
        return False
    if provider == "local":
        return ref == spec.local_ref
    return re.fullmatch(re.escape(spec.transit_key) + r"[a-z0-9-]*", ref) is not None


def spec_for_ref(ref: str) -> SignKeySpec:
    """La clase de la referencia (local exacta o Transit con sufijo); `key_missing` si ninguna."""
    for spec in SIGN_KEYS.values():
        if ref_is_valid("local", spec.data_class, ref) or ref_is_valid(
            "openbao", spec.data_class, ref
        ):
            return spec
    raise CryptoError("key_missing", "referencia de llave de firma desconocida")


def mldsa_key_path(root: Path | None = None) -> Path:
    """Ruta FIJA de la semilla ML-DSA: `<raíz del volumen>/sign/sign-mldsa65.key` (M-12)."""
    base = exposure.KEYS_ROOT if root is None else root
    return base / SIGN_DIRNAME / MLDSA_FILENAME
