"""Keyring en memoria (US-025 T4): las DEK y llaves de índice abiertas del proceso.

- `load_all` desenvuelve con el `KeyProvider` las llaves `active` y `decrypt_only`.
- `refresh_if_stale` compara una marca de `crypto_keys` (conteo, último `updated_at` y la
  firma `id:state` de todas las filas; la tabla tiene decenas de filas como mucho) con lo
  cargado y recarga solo si cambió (rotación de US-030 desde otro proceso). US-029 lo
  cablea al inicio de cada unidad de trabajo.
- El material vive en `bytearray` sin `__repr__`; el keyring no tiene getters que devuelvan
  una DEK y su `repr` solo muestra conteos.
- `current_keyring()` es el keyring del proceso, fijado por `bootstrap.ensure_keys`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import String, cast, func, literal_column, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import alerts
from app.core.crypto import oplog
from app.core.crypto.envelope import KemWrapRejected, Unwrapper
from app.core.crypto.errors import CryptoError, CryptoUnavailable
from app.core.crypto.models import CryptoKey
from app.core.crypto.provider import KeyProvider, ProviderResolver, current_provider

LOADABLE_STATES: frozenset[str] = frozenset({"active", "decrypt_only"})
logger = logging.getLogger(__name__)
REFRESH_COOLDOWN_S = 30.0
_monotonic = time.monotonic  # las pruebas lo parchean
_proximo_intento = 0.0


@dataclass(eq=False)
class LoadedKey:
    key_id: UUID
    purpose: str
    data_class: str
    version: int
    state: str
    material: bytearray = field(repr=False)
    provider: str = "local"
    algorithm: str = ""  # el de la fila `crypto_keys.algorithm` (S6-D40)
    public_key: str | None = None  # base64 de la pública Ed25519 de las filas `sign` (S6-D81)
    wrap_algorithm: str = ""  # cómo se envolvió la fila (S10-D49); solo inventario

    def __repr__(self) -> str:
        return f"LoadedKey({self.purpose}:{self.data_class} v{self.version} {self.state})"


@dataclass(frozen=True)
class KemRef:
    """De la fila `kem` el keyring guarda solo esto (M-11): la semilla no es una `LoadedKey`; el
    `Unwrapper` la abre bajo demanda y la pone en ceros."""

    id: UUID
    public_key: str = field(repr=False)


class Keyring:
    def __init__(self) -> None:
        self._kems: dict[UUID, KemRef] = {}
        self._keys: dict[UUID, LoadedKey] = {}
        self._active: dict[tuple[str, str], LoadedKey] = {}
        self._marca_cargada: tuple[int, datetime | None, str | None] = (0, None, None)
        self.provider: KeyProvider | None = None  # el último que abrió una fila (informativo)
        self._resolver: ProviderResolver | None = None
        self._providers: dict[str, KeyProvider] = {}
        self._unwrapper = Unwrapper(self.provider_for)
        self._classes: frozenset[str] | None = None

    def __repr__(self) -> str:
        return f"Keyring(llaves={len(self._keys)}, activas={len(self._active)})"

    def keys(self) -> list[LoadedKey]:
        return list(self._keys.values())

    def kem_refs(self) -> list[KemRef]:
        return list(self._kems.values())

    def get(self, key_id: UUID) -> LoadedKey | None:
        return self._keys.get(key_id)

    def active_for(self, purpose: str, data_class: str) -> LoadedKey:
        try:
            return self._active[(purpose, data_class)]
        except KeyError:
            raise CryptoError(
                "key_missing", f"no hay llave {purpose} activa para {data_class}"
            ) from None

    @property
    def resolver(self) -> ProviderResolver | None:
        return self._resolver

    def provider_for(self, name: str) -> KeyProvider:
        """Proveedor de una fila (S5-D3): se resuelve al pedirlo y se guarda."""
        if name not in self._providers:
            if self._resolver is None:
                raise CryptoUnavailable("not_loaded")
            self._providers[name] = self._resolver(name)
        return self._providers[name]

    async def _load_rows(self, session: AsyncSession, rows: list[CryptoKey]) -> None:
        for fila in sorted(rows, key=lambda f: f.purpose != "kem"):  # la kem va primero
            if fila.purpose == "kem":
                self._register_kem(fila)  # pasa el filtro `classes`: abre las DEK de otras clases
                continue
            if self._classes is not None and fila.data_class not in self._classes:
                continue
            existente = self._keys.get(fila.id)
            if existente is not None:
                existente.state = fila.state
            else:
                if fila.purpose == "sign":
                    # La privada vive en el proveedor: la fila guarda su referencia y se
                    # conserva en todos los estados porque la pública sigue verificando (Q27).
                    material = bytearray(fila.wrapped_material)
                elif fila.state in LOADABLE_STATES:
                    try:
                        material = bytearray(await self._unwrapper.open_row(fila, session=session))
                    except KemWrapRejected:
                        # H-1: una `apxk1` sin etiqueta válida no entra; alerta sin ids.
                        alerts.alert("kem_wrap_rejected")
                        logger.error("envoltura apxk1 rechazada: la fila no se carga")
                        continue
                    self.provider = self.provider_for(fila.provider)  # solo tras abrir (S5-D192)
                    oplog.record(
                        "unwrap",
                        data_class=fila.data_class,
                        key_id=fila.id,
                        key_version=fila.version,
                    )
                else:
                    continue
                existente = LoadedKey(
                    key_id=fila.id,
                    purpose=fila.purpose,
                    data_class=fila.data_class,
                    version=fila.version,
                    state=fila.state,
                    material=material,
                    provider=fila.provider,
                    algorithm=fila.algorithm,
                    public_key=fila.public_key,
                    wrap_algorithm=fila.wrap_algorithm,
                )
                self._keys[fila.id] = existente
            par = (fila.purpose, fila.data_class)
            if fila.state == "active":
                self._active[par] = existente
            elif self._active.get(par) is existente:
                del self._active[par]

    def _register_kem(self, fila: CryptoKey) -> None:
        if fila.state in LOADABLE_STATES and fila.public_key is not None:
            self._kems[fila.id] = KemRef(fila.id, fila.public_key)
        else:
            self._kems.pop(fila.id, None)

    async def _marca(self, session: AsyncSession) -> tuple[int, datetime | None, str | None]:
        firma = func.string_agg(
            func.concat(cast(CryptoKey.id, String), ":", CryptoKey.state),
            aggregate_order_by(literal_column("','"), CryptoKey.id),
        )
        fila = (
            await session.execute(
                select(func.count(), func.max(CryptoKey.updated_at), firma).select_from(CryptoKey)
            )
        ).one()
        return int(fila[0]), fila[1], fila[2]

    async def load_all(
        self,
        session: AsyncSession,
        resolver: ProviderResolver,
        *,
        classes: frozenset[str] | None = None,
    ) -> None:
        self._resolver = resolver
        self._classes = classes
        self._providers = {}
        self._kems = {}
        filas = list((await session.scalars(select(CryptoKey).order_by(CryptoKey.version))).all())
        await self._load_rows(session, filas)
        self._marca_cargada = await self._marca(session)

    async def refresh_if_stale(self, session: AsyncSession, provider: KeyProvider) -> bool:
        """Recarga si cambió el conteo o el último `updated_at`. Devuelve si recargó."""
        if await self._marca(session) == self._marca_cargada:
            return False
        await self.load_all(session, self._resolver or (lambda _n: provider), classes=self._classes)
        return True

    async def ensure_loaded(
        self, session: AsyncSession, provider: KeyProvider, key_id: UUID
    ) -> LoadedKey | None:
        """Carga bajo demanda una llave creada por otro proceso (un blob con `key_id` nuevo)."""
        if key_id in self._keys:
            return self._keys[key_id]
        fila = await session.get(CryptoKey, key_id)
        if fila is None:
            return None
        if self._resolver is None:
            self._resolver = lambda _n: provider
        await self._load_rows(session, [fila])
        return self._keys.get(key_id)


_current: Keyring | None = None


def configure_keyring(keyring: Keyring | None) -> None:
    global _current, _proximo_intento
    _current = keyring
    _proximo_intento = 0.0


def current_keyring() -> Keyring:
    if _current is None:
        raise CryptoUnavailable("not_loaded", "el keyring no está cargado (ensure_keys)")
    return _current


async def refresh_current(session: AsyncSession) -> None:
    """Recarga el keyring del proceso si otro proceso rotó llaves (S2-D11, M-3 del Sprint 1).

    Sin keyring cargado no hace nada. `current_user` la llama solo tras validar el token, así
    las rutas públicas (login, refresh) y un token inválido no abren `crypto_keys`.
    """
    keyring = _current
    if keyring is None:
        return
    global _proximo_intento
    if _monotonic() < _proximo_intento:
        return  # enfriamiento (S5-D162): ni consulta de la marca ni log en cada petición
    try:
        await keyring.refresh_if_stale(session, keyring.provider or current_provider())
    except CryptoError as error:
        # M-4: el custodio caído no tumba la petición; se conserva el keyring y se reintenta.
        _proximo_intento = _monotonic() + REFRESH_COOLDOWN_S
        razon = error.reason if isinstance(error, CryptoUnavailable) else error.code
        logger.warning("keyring sin refrescar: %s", razon)
