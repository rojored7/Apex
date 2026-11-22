"""Creación idempotente de las DEK y las llaves de índice al arrancar (US-025 T5, US-026 T4).

Por cada clase con `encrypt=True` sin llave `active` genera 32 bytes de `os.urandom`, los
envuelve con el proveedor y ejecuta `INSERT ... ON CONFLICT (purpose, data_class) WHERE
state = 'active' DO NOTHING`, con `version = 1`, `provider = <nombre del proveedor de creación>` y
`created_by = SYSTEM_USER_ID` (N-15). Lo mismo con `purpose = index` (HMAC-SHA256) para las
clases con `index_kind`. Luego vuelve a leer, así dos procesos arrancando a la vez (api y
worker) terminan con una sola llave por clase. Lo llaman el lifespan de `main.py`, el
worker y los comandos del CLI que usan el bus; deja el keyring del proceso cargado.

Nunca crea filas `purpose = 'sign'` (S6-D72): la fila de la firma, con su referencia y su clave
pública, la crea `init-keys --data-class audit.signature`.
"""

from __future__ import annotations

import os
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID
from app.core.crypto import oplog
from app.core.crypto.envelope import CLASSIC_WRAP, Sealed, envelope_for_new_dek
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.models import DEK_PURPOSES, CryptoKey
from app.core.crypto.provider import KeyProvider, ProviderResolver
from app.core.crypto.registry import encrypting_specs, indexing_specs

DEK_LEN = 32
_ALGORITHM = {"encrypt": "A256GCM", "index": "HMAC-SHA256"}


async def _active_pairs(session: AsyncSession) -> set[tuple[str, str]]:
    filas = await session.execute(
        select(CryptoKey.purpose, CryptoKey.data_class).where(CryptoKey.state == "active")
    )
    return {(p, d) for p, d in filas.all()}


def _insert_stmt(key_id: UUID, purpose: str, data_class: str, sellada: Sealed) -> Insert:
    """`INSERT ... ON CONFLICT DO NOTHING` de la DEK o llave de índice `active` de la clase."""
    return (
        insert(CryptoKey)
        .values(
            id=key_id,
            purpose=purpose,
            data_class=data_class,
            algorithm=_ALGORITHM[purpose],
            provider=sellada.provider,
            version=1,
            state="active",
            wrapped_material=sellada.material,
            wrap_algorithm=sellada.wrap_algorithm,
            wrap_key_id=sellada.wrap_key_id,
            created_by=SYSTEM_USER_ID,
        )
        .on_conflict_do_nothing(
            # El predicado del índice parcial debe ir literal: con un parámetro ligado
            # PostgreSQL no reconoce el índice.
            index_elements=["purpose", "data_class"],
            index_where=text("state = 'active'"),
        )
    )


async def _create_missing(
    session: AsyncSession, provider: KeyProvider, resolver: ProviderResolver, wrap_alg: str
) -> int:
    """Intenta crear las llaves que faltan y devuelve cuántas faltaban (otro proceso puede haberse
    adelantado: el `ON CONFLICT` ya las dejó, y quien llama debe recargar de todos modos).

    La envoltura de las DEK nuevas se elige UNA vez y antes del primer `INSERT` (S10-D51): con
    `ML-KEM-768` y sin fila `kem` activa falla cerrado con `kem_missing` sin escribir nada."""
    deseadas = [("encrypt", s.name) for s in encrypting_specs()] + [
        ("index", s.name) for s in indexing_specs()
    ]
    activas = await _active_pairs(session)
    pendientes = [par for par in deseadas if par not in activas]
    if not pendientes:
        return 0
    envoltura = await envelope_for_new_dek(session, provider, resolver, wrap_alg)
    faltaban = 0
    for purpose, data_class in pendientes:
        key_id = uuid4()
        dek = bytearray(os.urandom(DEK_LEN))
        try:
            sellada = await envoltura.seal(dek, key_id=key_id)
        finally:
            dek[:] = bytes(len(dek))
        stmt = _insert_stmt(key_id, purpose, data_class, sellada)
        resultado = await session.execute(stmt)
        faltaban += 1
        if getattr(resultado, "rowcount", 0) == 1:
            oplog.record("wrap", data_class=data_class, key_id=key_id, key_version=1)
    return faltaban


async def ensure_keys(
    session: AsyncSession,
    provider: KeyProvider,
    resolver: ProviderResolver,
    *,
    wrap_alg: str = CLASSIC_WRAP,
) -> Keyring:
    """Abre lo que ya existe, crea lo que falta, carga el keyring del proceso y lo devuelve.

    S5-D14 (M-4): se abre primero lo existente. Si el proveedor no puede abrir las DEK que ya hay
    (`unwrap_failed`, `forbidden`, custodio caído), el error sube ANTES de envolver una DEK nueva:
    una KEK ajena nunca llega a guardar llaves que nadie más podría abrir.

    `wrap_alg` es `CRYPTO_WRAP_ALG` (S10-D51): solo cambia la envoltura de las DEK que haya que
    crear; las que ya existen se abren por su `wrap_algorithm`."""
    keyring = Keyring()
    await keyring.load_all(session, resolver)
    hay_envueltas = await session.scalar(
        select(func.count()).select_from(CryptoKey).where(CryptoKey.purpose.in_(DEK_PURPOSES))
    )
    if hay_envueltas and not any(k.purpose == "encrypt" for k in keyring.keys()):
        # L5 (S5-D200): hay llaves envueltas con la KEK (`encrypt` o `index`) y ninguna DEK de
        # cifrado abrió; crear otras sería envolver con una KEK que no es la de los datos. Las
        # filas `sign` no cuentan: guardan una referencia al proveedor (S6-A1), no material
        # envuelto; tampoco la `kem`, que guarda una semilla y no una DEK de cifrado (S10-K2).
        raise CryptoError("unwrap_failed", "ninguna DEK de cifrado existente se pudo abrir")
    if await _create_missing(session, provider, resolver, wrap_alg):
        await keyring.load_all(session, resolver)
    configure_keyring(keyring)
    return keyring
