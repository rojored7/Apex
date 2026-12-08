"""Puerta única para envolver y abrir una DEK (S10-K1/K2, US-198; S10-D50, S10-D52, S10-D91).

Nadie más llama `provider.wrap`, `provider.unwrap` ni `provider.rewrap`
(`tests/architecture/test_wrap_single_door.py`). El formato de una envoltura se decide por
`crypto_keys.wrap_algorithm`, nunca por `provider`: una fila `A256GCMKW` es la `apxw1` del proveedor
local, una `transit-aes256-gcm96` es la `vault:v<n>:` de OpenBao y una `ML-KEM-768` es la `apxk1`
(`kem.py`, ADR-009) que abre la semilla de la fila `kem` a la que apunta `wrap_key_id`.

- `Sealed`: lo que se guarda en la fila (`material`, `wrap_algorithm`, `wrap_key_id`, `provider`).
- `Envelope`: `seal(dek, key_id=)` y `open(material, key_id=)`; `key_id` es el id de la fila de la
  DEK; las clásicas no lo usan, la `apxk1` lo ata a la etiqueta (H-1).
- `ClassicEnvelope(provider)`: compone `wrap` y `unwrap` del `KeyProvider`.
- `KemEnvelope(kem_id, provider, seed_loader)`: la `apxk1`. La semilla (64 bytes) NO vive en el
  keyring (M-11): `seed_loader` la abre bajo demanda en un `bytearray` que cada operación pone en
  ceros al terminar. Sella con la pública DERIVADA de la semilla (`kem_seal`), nunca con la columna.
- `seal_kem_seed(provider, seed, kem_id)`: envuelve la semilla con la KEK ATADA a su fila (S10-D91):
  el texto claro es `kem_id (16 bytes) || semilla`, así que el `wrapped_material` copiado a otra
  fila no abre (`Unwrapper.open_kem_seed` compara el id).
- `Unwrapper(resolver).open_row(fila, session=)`: abre una fila por su `wrap_algorithm`. Una
  `ML-KEM-768` necesita `session` para leer la fila `kem`; una etiqueta que no verifica lanza
  `KemWrapRejected` (el keyring la salta con una alerta, H-1). `reference` (filas `sign`) no es una
  envoltura y la propia `kem` no se abre como DEK (`open_kem_seed`).
- `envelope_for_new(creation, kem=)`: la envoltura de las DEK nuevas (la clásica del proveedor de
  creación, o la `kem` que se le dé).
- `envelope_for_new_dek(session, creation, resolver, wrap_alg)` (S10-K3, S10-D51): la elige por
  `CRYPTO_WRAP_ALG` (`configured_wrap_alg()`). `classic` es la del proveedor de creación;
  `ML-KEM-768` usa la fila `kem` ACTIVA y, sin ella, falla cerrado con `kem_missing` antes de que
  quien llama escriba nada. Solo afecta a las DEK nuevas: la lectura decide por la fila.

La DEK que se pasa a `seal` no se modifica; quien llama la pone en ceros. El `repr` de `Sealed` no
muestra el material. Poner en ceros semilla y DEK es de MEJOR ESFUERZO (PY-L2, SEC-L2; S10-D106):
las copias inmutables `bytes` que Python crea por el camino no se pueden borrar.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy import select

from app.core.config import ConfigError, get_settings
from app.core.config_env import is_production_env
from app.core.crypto import kem as kem_format
from app.core.crypto.errors import CryptoError
from app.core.crypto.models import CryptoKey
from app.core.crypto.provider import KeyProvider, ProviderResolver

logger = logging.getLogger(__name__)

CLASSIC_ALGORITHM: Final[dict[str, str]] = {
    "local": "A256GCMKW",
    "openbao": "transit-aes256-gcm96",
}
"""Nombre de proveedor -> `wrap_algorithm` de su envoltura clásica."""
_PROVIDER_OF: Final[dict[str, str]] = {alg: name for name, alg in CLASSIC_ALGORITHM.items()}
KEM_ALGORITHM: Final = "ML-KEM-768"
CLASSIC_WRAP: Final = "classic"
"""Valor de `CRYPTO_WRAP_ALG` que deja la envoltura de siempre (apagada por defecto, S10-D18)."""
_ID_LEN: Final = 16
_DEK_LEN: Final = 32
_LOADABLE: Final = frozenset({"active", "decrypt_only"})


class KemWrapRejected(CryptoError):
    """La etiqueta de una envoltura `apxk1` no verifica (H-1): mismo código y mensaje de siempre."""

    def __init__(self) -> None:
        super().__init__("unwrap_failed", kem_format.UNWRAP_MESSAGE)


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


SeedLoader = Callable[[], Awaitable[bytearray]]
"""Abre la semilla de la `kem` en un `bytearray` nuevo; quien la recibe la pone en ceros."""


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


class KemEnvelope:
    """La envoltura `apxk1`: la semilla se abre por operación y se pone en ceros al terminar."""

    def __init__(
        self, kem_id: UUID, provider: str, seed_loader: SeedLoader, *, can_seal: bool = True
    ) -> None:
        self._can_seal = can_seal
        self._kem_id = kem_id
        self._provider = provider
        self._load = seed_loader

    async def seal(self, dek: bytes | bytearray, *, key_id: UUID) -> Sealed:
        if not self._can_seal:
            raise CryptoError("unsupported", "solo una fila kem activa envuelve DEK nuevas")
        semilla = await self._load()
        try:
            material = kem_format.kem_seal(semilla, dek, key_id, self._kem_id)
        finally:
            semilla[:] = bytes(len(semilla))
        return Sealed(material, KEM_ALGORITHM, self._kem_id, self._provider)

    async def open(self, material: bytes, *, key_id: UUID) -> bytes:
        semilla = await self._load()
        try:
            return kem_format.kem_open(semilla, material, key_id, self._kem_id)
        except CryptoError as error:
            if error.code == "unwrap_failed":
                raise KemWrapRejected() from None
            raise
        finally:
            semilla[:] = bytes(len(semilla))


async def seal_kem_seed(provider: KeyProvider, seed: bytes | bytearray, kem_id: UUID) -> Sealed:
    """Envuelve la semilla con la KEK, atada al id de su fila (`kem_id.bytes || semilla`)."""
    if len(seed) != kem_format.SEED_LEN:
        raise CryptoError("unsupported", "la semilla mide 64 bytes")
    carga = bytearray(kem_id.bytes) + bytearray(seed)
    try:
        return await ClassicEnvelope(provider).seal(carga, key_id=kem_id)
    finally:
        carga[:] = bytes(len(carga))


class Unwrapper:
    """Abre filas de `crypto_keys` por su `wrap_algorithm` con el proveedor de cada fila."""

    def __init__(self, resolver: ProviderResolver) -> None:
        self._resolver = resolver

    async def _open_classic(self, fila: Any) -> bytes:
        esperado = _PROVIDER_OF.get(fila.wrap_algorithm)
        if esperado is None:
            raise CryptoError("unsupported", "esta fila no guarda una DEK envuelta")
        if fila.provider != esperado:
            raise CryptoError("unwrap_failed", "el algoritmo de envoltura no coincide con la fila")
        envoltura = ClassicEnvelope(self._resolver(fila.provider))
        return await envoltura.open(bytes(fila.wrapped_material), key_id=fila.id)

    async def open_kem_seed(self, fila_kem: Any) -> bytearray:
        """La semilla de una fila `kem`, en un `bytearray` que quien llama pone en ceros (M-11).

        El texto claro es `id || semilla`: si el id no es el de la fila, el material fue copiado de
        otra (S10-D91) y no abre."""
        carga = bytearray(await self._open_classic(fila_kem))
        try:
            esperado = fila_kem.id.bytes
            if len(carga) != _ID_LEN + kem_format.SEED_LEN or not hmac.compare_digest(
                bytes(carga[:_ID_LEN]), esperado
            ):
                raise CryptoError("unwrap_failed", "la semilla no corresponde a esta fila")
            return bytearray(carga[_ID_LEN:])
        finally:
            carga[:] = bytes(len(carga))

    def kem_envelope(self, fila_kem: Any) -> KemEnvelope:
        """La `apxk1` de una fila `kem` ya leída (la semilla se abre en cada operación)."""
        if fila_kem.purpose != "kem" or fila_kem.state not in _LOADABLE:
            raise CryptoError("unwrap_failed", "la fila kem no sirve para envolver")
        return KemEnvelope(
            fila_kem.id,
            fila_kem.provider,
            lambda: self.open_kem_seed(fila_kem),
            can_seal=fila_kem.state == "active",
        )

    async def _open_kem_row(self, fila: Any, session: Any) -> bytes:
        if session is None or fila.wrap_key_id is None:
            raise CryptoError("unsupported", "la envoltura ML-KEM-768 necesita la fila kem")
        fila_kem = await session.get(CryptoKey, fila.wrap_key_id)
        if fila_kem is None:
            raise CryptoError("unwrap_failed", "la fila kem no existe")
        return await self.kem_envelope(fila_kem).open(bytes(fila.wrapped_material), key_id=fila.id)

    async def open_row(self, fila: Any, *, session: Any = None) -> bytes:
        """`fila` expone `id`, `provider`, `wrap_algorithm`, `wrap_key_id` y `wrapped_material`."""
        if getattr(fila, "purpose", None) == "kem":  # la semilla no se abre como una DEK (M-11)
            raise CryptoError("unwrap_failed", "la fila kem no es una DEK")
        if fila.wrap_algorithm == KEM_ALGORITHM:
            dek = await self._open_kem_row(fila, session)
        else:
            dek = await self._open_classic(fila)
        if len(dek) != _DEK_LEN:  # `id || semilla` copiado a una fila de DEK: no se carga
            raise CryptoError("unwrap_failed", "la envoltura no contiene una DEK")
        return dek


def envelope_for_new(creation: KeyProvider, *, kem: Envelope | None = None) -> Envelope:
    """Envoltura de las DEK nuevas: `kem` si se la da, si no la clásica de `creation`."""
    return kem if kem is not None else ClassicEnvelope(creation)


def configured_wrap_alg() -> str:
    """`CRYPTO_WRAP_ALG` del proceso. Un proceso real ya cargó `Settings`: si no carga, en
    producción es un error y se propaga (V7, PY-L4: caer a `classic` ocultaba una configuración
    rota). Solo en desarrollo (pruebas, herramientas) la clásica, el valor que no cambia nada."""
    try:
        return str(get_settings().CRYPTO_WRAP_ALG)
    except ConfigError:
        if is_production_env():
            raise
        logger.warning("CRYPTO_WRAP_ALG: configuración no cargable; se usa la envoltura classic")
        return CLASSIC_WRAP


async def envelope_for_new_dek(
    session: Any, creation: KeyProvider, resolver: ProviderResolver, wrap_alg: str
) -> Envelope:
    """Envoltura de las DEK NUEVAS según `CRYPTO_WRAP_ALG`; se pide ANTES de escribir nada."""
    if wrap_alg == CLASSIC_WRAP:
        return envelope_for_new(creation)
    if wrap_alg != KEM_ALGORITHM:
        raise CryptoError("unsupported", "CRYPTO_WRAP_ALG no admite ese valor")
    fila_kem = await session.scalar(
        select(CryptoKey)
        .where(CryptoKey.purpose == "kem", CryptoKey.state == "active")
        .order_by(CryptoKey.version.desc())
        .limit(1)
    )
    if fila_kem is None:
        raise CryptoError(
            "kem_missing",
            "CRYPTO_WRAP_ALG=ML-KEM-768 exige una fila kem activa: init-keys --data-class key.wrap",
        )
    return envelope_for_new(creation, kem=Unwrapper(resolver).kem_envelope(fila_kem))
