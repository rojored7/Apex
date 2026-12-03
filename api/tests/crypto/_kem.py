"""Apoyo de las pruebas de la envoltura `apxk1` (S10-K2): filas `kem` y DEK `ML-KEM-768`."""

from __future__ import annotations

import os
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import kem
from app.core.crypto.envelope import seal_kem_seed
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey


async def crear_kem(
    session: AsyncSession, proveedor: LocalFileProvider, *, version: int = 1, state: str = "active"
) -> tuple[CryptoKey, bytearray]:
    """Una fila `kem` real (semilla envuelta con la KEK y atada a su id) y su semilla."""
    semilla = kem.new_seed()
    kem_id = uuid4()
    sellada = await seal_kem_seed(proveedor, semilla, kem_id)
    fila = CryptoKey(
        id=kem_id,
        purpose="kem",
        data_class="key.wrap",
        algorithm="ML-KEM-768",
        provider=sellada.provider,
        version=version,
        state=state,
        wrapped_material=sellada.material,
        wrap_algorithm=sellada.wrap_algorithm,
        public_key=kem.public_from_seed(semilla),
        created_by=SYSTEM_USER_ID,
    )
    with actor_scope(SYSTEM_USER_ID):
        session.add(fila)
        await session.flush()
    return fila, semilla


async def crear_dek_kem(
    session: AsyncSession,
    fila_kem: CryptoKey,
    semilla: bytearray,
    *,
    data_class: str = "member.phone",
    purpose: str = "encrypt",
    version: int = 1,
    state: str = "active",
    dek: bytes | None = None,
    key_id: UUID | None = None,
) -> tuple[CryptoKey, bytes]:
    """Una DEK `apxk1` sellada con `semilla` para `fila_kem`; devuelve la fila y la DEK."""
    dek = dek or os.urandom(32)
    key_id = key_id or uuid4()
    fila = CryptoKey(
        id=key_id,
        purpose=purpose,
        data_class=data_class,
        algorithm="A256GCM" if purpose == "encrypt" else "HMAC-SHA256",
        provider=fila_kem.provider,
        version=version,
        state=state,
        wrapped_material=kem.kem_seal(semilla, dek, key_id, fila_kem.id),
        wrap_algorithm="ML-KEM-768",
        wrap_key_id=fila_kem.id,
        created_by=SYSTEM_USER_ID,
    )
    with actor_scope(SYSTEM_USER_ID):
        session.add(fila)
        await session.flush()
    return fila, dek


async def sembrar_kem_y_deks(
    fabrica: Any, proveedor: LocalFileProvider, clases: tuple[str, ...]
) -> tuple[UUID, dict[UUID, bytes]]:
    """Una `kem` y una DEK `apxk1` `decrypt_only` por clase (K4); devuelve el id y las DEK."""
    deks: dict[UUID, bytes] = {}
    async with fabrica() as sesion:
        with actor_scope(SYSTEM_USER_ID):
            fila_kem, semilla = await crear_kem(sesion, proveedor)
            for clase in clases:
                fila, dek = await crear_dek_kem(
                    sesion, fila_kem, semilla, data_class=clase, state="decrypt_only"
                )
                deks[fila.id] = dek
            await sesion.commit()
    return fila_kem.id, deks
