"""Puerta única para envolver y abrir una DEK (S10-K1, US-198; S10-D52).

Nadie más llama `provider.wrap`, `provider.unwrap` ni `provider.rewrap`
(`tests/architecture/test_wrap_single_door.py`). El formato de una envoltura se decide por
`crypto_keys.wrap_algorithm`, nunca por `provider`: una fila `A256GCMKW` es la `apxw1` del proveedor
local y una `transit-aes256-gcm96` es la `vault:v<n>:` de OpenBao.

- `Sealed`: lo que se guarda en la fila (`material`, `wrap_algorithm`, `wrap_key_id`, `provider`).
- `Envelope`: `seal(dek, key_id=)` y `open(material, key_id=)`. `key_id` es el id de la fila de la
  DEK; las envolturas clásicas no lo usan, la `apxk1` de K2 lo ata a la etiqueta (H-1).
- `ClassicEnvelope(provider)`: compone `wrap` y `unwrap` del `KeyProvider`.
- `Unwrapper(resolver).open_row(fila)`: abre una fila por su `wrap_algorithm`. La rama
  `ML-KEM-768` lanza `unsupported` hasta K2; `reference` (filas `sign`) no es una envoltura.
- `envelope_for_new(creation)`: la envoltura de las DEK nuevas (hoy la clásica del proveedor de
  creación; K3 la elige por `CRYPTO_WRAP_ALG`).

La DEK que se pasa a `seal` no se modifica; quien llama la pone en ceros. El `repr` de `Sealed` no
muestra el material.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final, Protocol
from uuid import UUID

from app.core.crypto.errors import CryptoError
from app.core.crypto.provider import KeyProvider, ProviderResolver

CLASSIC_ALGORITHM: Final[dict[str, str]] = {
    "local": "A256GCMKW",
    "openbao": "transit-aes256-gcm96",
}
"""Nombre de proveedor -> `wrap_algorithm` de su envoltura clásica."""
_PROVIDER_OF: Final[dict[str, str]] = {alg: name for name, alg in CLASSIC_ALGORITHM.items()}


@dataclass(frozen=True, slots=True)
class Sealed:
    """Una DEK ya envuelta, con lo que la fila de `crypto_keys` debe guardar."""

    material: bytes = field(repr=False)
    wrap_algorithm: str
    wrap_key_id: UUID | None
    provider: str


class Envelope(Protocol):
    async def seal(self, dek: bytes | bytearray, *, key_id: UUID) -> Sealed: ...

    async def open(self, material: bytes, *, key_id: UUID) -> bytes: ...


class ClassicEnvelope:
    """La envoltura de siempre: `KeyProvider.wrap` y `KeyProvider.unwrap`."""

    def __init__(self, provider: KeyProvider) -> None:
        if provider.name not in CLASSIC_ALGORITHM:
            raise CryptoError("unsupported", "este proveedor no tiene envoltura clásica")
        self._provider = provider

    async def seal(self, dek: bytes | bytearray, *, key_id: UUID) -> Sealed:
        material = await self._provider.wrap(dek)
        name = self._provider.name
        return Sealed(material, CLASSIC_ALGORITHM[name], None, name)

    async def open(self, material: bytes, *, key_id: UUID) -> bytes:
        return await self._provider.unwrap(material)


class Unwrapper:
    """Abre filas de `crypto_keys` por su `wrap_algorithm` con el proveedor de cada fila."""

    def __init__(self, resolver: ProviderResolver) -> None:
        self._resolver = resolver

    async def open_row(self, fila: Any) -> bytes:
        """`fila` expone `id`, `provider`, `wrap_algorithm` y `wrapped_material`."""
        algoritmo = fila.wrap_algorithm
        if algoritmo == "ML-KEM-768":
            raise CryptoError("unsupported", "la envoltura ML-KEM-768 llega con K2")
        esperado = _PROVIDER_OF.get(algoritmo)
        if esperado is None:
            raise CryptoError("unsupported", "esta fila no guarda una DEK envuelta")
        if fila.provider != esperado:
            raise CryptoError("unwrap_failed", "el algoritmo de envoltura no coincide con la fila")
        envoltura = ClassicEnvelope(self._resolver(fila.provider))
        return await envoltura.open(bytes(fila.wrapped_material), key_id=fila.id)


def envelope_for_new(creation: KeyProvider) -> Envelope:
    """Envoltura de las DEK nuevas (`creation` es el proveedor de `CRYPTO_PROVIDER`)."""
    return ClassicEnvelope(creation)
