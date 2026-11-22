"""Filas de `crypto_keys` que crea `init-keys --data-class` (S6-D72, S10-K2; S10-D50).

Dos constructores, sin base ni confirmación (quien llama añade la fila, la audita y confirma):
- `new_encrypt_row`: la DEK `encrypt` de una clase cifrada sin columnas (`attachment.sensitive`),
  envuelta por la envoltura de las DEK nuevas (`CRYPTO_WRAP_ALG`, S10-D51; con `ML-KEM-768` y sin
  fila `kem` activa falla con `kem_missing` antes de generar nada); deja la DEK en ceros y anota la
  fila `wrap`.
- `new_kem_row`: la fila `kem` de la clase `key.wrap` (S10-D50). La semilla ML-KEM-768 nace del
  sistema operativo, se envuelve con la KEK del proveedor ATADA al id de la fila (S10-D91), la
  pública se DERIVA de la semilla (H-1) y la semilla queda en ceros. No escribe `crypto_ops`:
  crear la fila no cifra nada con una llave de datos.
"""

from __future__ import annotations

import os
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import kem, oplog
from app.core.crypto.bootstrap import DEK_LEN
from app.core.crypto.envelope import envelope_for_new_dek, seal_kem_seed
from app.core.crypto.models import CryptoKey
from app.core.crypto.provider import KeyProvider, make_resolver

KEM_CLASS = "key.wrap"
"""Clase de dato de la fila `kem`: no cifra, firma ni indexa; solo nombra la fila."""


async def new_encrypt_row(
    session: AsyncSession,
    settings: Settings,
    provider: KeyProvider,
    data_class: str,
    version: int,
    created_by: UUID,
) -> CryptoKey:
    resolver = make_resolver(settings, creation=provider)
    envoltura = await envelope_for_new_dek(session, provider, resolver, settings.CRYPTO_WRAP_ALG)
    key_id, dek = uuid4(), bytearray(os.urandom(DEK_LEN))
    try:
        sellada = await envoltura.seal(dek, key_id=key_id)
    finally:
        dek[:] = bytes(len(dek))
    fila = CryptoKey(
        id=key_id,
        purpose="encrypt",
        data_class=data_class,
        algorithm="A256GCM",
        provider=sellada.provider,
        version=version,
        state="active",
        wrapped_material=sellada.material,
        wrap_algorithm=sellada.wrap_algorithm,
        wrap_key_id=sellada.wrap_key_id,
        created_by=created_by,
    )
    oplog.record("wrap", data_class=data_class, key_id=fila.id, key_version=version)
    return fila


async def new_kem_row(provider: KeyProvider, version: int, created_by: UUID) -> CryptoKey:
    kem_id, semilla = uuid4(), kem.new_seed()
    try:
        sellada = await seal_kem_seed(provider, semilla, kem_id)
        publica = kem.public_from_seed(semilla)
    finally:
        semilla[:] = bytes(len(semilla))
    return CryptoKey(
        id=kem_id,
        purpose="kem",
        data_class=KEM_CLASS,
        algorithm="ML-KEM-768",
        provider=sellada.provider,
        version=version,
        state="active",
        wrapped_material=sellada.material,
        wrap_algorithm=sellada.wrap_algorithm,
        public_key=publica,
        created_by=created_by,
    )
