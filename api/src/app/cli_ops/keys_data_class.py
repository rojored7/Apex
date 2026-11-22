"""`init-keys --data-class <clase> [--as]` (S6-A2, S6-C1; S6-D72, D80, D81, D99).

Crea o completa la fila `sign` de una clase de firma (`audit.signature`, `backup.signature`) con su
referencia y la `public_key` del proveedor (con `public_key` ya puesta: «ya existe», 0; sin ella,
S6-D99, se completa una vez). `--algorithm` (S10-G1, S10-D55) elige el algoritmo: por omisión el
primero de la clase (`ML-DSA-65` en `backup.signature`); con OpenBao `Ed25519` solo si Transit no
interopera con ML-DSA-65. Antes de confirmar, la fila se AUTOVERIFICA: el proveedor firma un
mensaje fijo y la firma debe verificar en proceso con la pública de la fila (L-12); si no, 2 con un
texto fijo (nunca el del custodio) y ninguna fila. Con una clase cifrada sin columnas
(`attachment.sensitive`) crea la fila `encrypt` con una DEK nueva (envoltura por `CRYPTO_WRAP_ALG`,
S10-D51), sin persistir antes lo que `ensure_keys` crearía, para que la cree y la audite este
comando (`crypto.crypto_keys`, sin material). Otra clase: 2 `unknown_data_class`. Con
`ENV=production` exige `--as`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli_base import (
    RuntimeOptions,
    crypto_runtime,
    reject,
    resolve_admin_actor,
    unit_of_work,
)
from app.core import audit
from app.core.config import Settings
from app.core.crypto.class_rows import new_encrypt_row, new_kem_row
from app.core.crypto.errors import CryptoError
from app.core.crypto.models import CryptoKey
from app.core.crypto.provider import KeyProvider, current_provider
from app.core.crypto.registry import REGISTRY
from app.core.crypto.service import lock_class_in_transaction
from app.core.crypto.sign_keys import spec_for
from app.core.crypto.sign_selftest import SignKeyRejected, prepare_sign_key

COMMAND: Final = "init-keys"
AUDIT_TABLE: Final = "crypto.crypto_keys"
ALGORITMO_NO_ADMITIDO: Final = "algoritmo de firma no admitido para esta clase"


@dataclass(frozen=True)
class DataClassReport:
    outcome: str
    provider: str
    algorithm: str
    purpose: str = "sign"


async def _audit(
    session: AsyncSession, action: Literal["insert", "update"], fila: CryptoKey, actor: UUID
) -> None:
    detalle = {"op": "init_data_class", "data_class": fila.data_class, "version": fila.version}
    await audit.record(
        session, action=action, table_name=AUDIT_TABLE, record_id=fila.id, before=None,
        after=detalle, user_id=actor
    )  # fmt: skip


async def _persist(session: AsyncSession, nueva: CryptoKey, actor: UUID) -> DataClassReport:
    session.add(nueva)
    await session.flush()
    await _audit(session, "insert", nueva, actor)
    return DataClassReport("created", nueva.provider, nueva.algorithm, nueva.purpose)


async def _rows(session: AsyncSession, purpose: str, data_class: str) -> list[CryptoKey]:
    where = (CryptoKey.purpose == purpose, CryptoKey.data_class == data_class)
    return list(await session.scalars(select(CryptoKey).where(*where).order_by(CryptoKey.version)))


async def _prepare_sign_key(
    proveedor: KeyProvider, data_class: str, algoritmo: str
) -> tuple[str, str]:
    """Autoverifica la llave de firma (`core/crypto/sign_selftest.py`, L-12) y rechaza con 2."""
    try:
        return await prepare_sign_key(proveedor, data_class, algoritmo)
    except SignKeyRejected as rechazo:
        reject(str(rechazo), COMMAND)


async def ensure_data_class(
    session: AsyncSession,
    settings: Settings,
    data_class: str,
    actor: UUID,
    algorithm: str | None = None,
) -> DataClassReport:
    """Dentro de la transacción de quien llama (no confirma). Toma el candado de la clase (la clave
    de la rotación) para serializar con `rotate-key --provider`."""
    if (rechazo := data_class_error(data_class)) is not None:
        reject(rechazo, COMMAND)
    if (rechazo := algorithm_error(data_class, algorithm)) is not None:
        reject(rechazo, COMMAND)
    await lock_class_in_transaction(session, data_class)
    proveedor = current_provider()
    if REGISTRY[data_class].kem:
        return await _ensure_kem(session, data_class, actor)
    if not REGISTRY[data_class].sign:
        return await _ensure_encrypt(session, settings, data_class, actor)
    filas = await _rows(session, "sign", data_class)
    activa = next((f for f in filas if f.state == "active"), None)
    if activa is not None and activa.public_key is not None:
        return DataClassReport("exists", activa.provider, activa.algorithm)
    if activa is not None and activa.provider != proveedor.name:
        reject("la fila de firma es de otro proveedor; use rotate-key --provider", COMMAND)
    if activa is not None and algorithm is not None and algorithm != activa.algorithm:
        reject("la fila activa usa otro algoritmo; use rotate-key --provider", COMMAND)
    por_omision = activa.algorithm if activa else spec_for(data_class).default_algorithm
    algoritmo = algorithm or por_omision
    referencia, publica = await _prepare_sign_key(proveedor, data_class, algoritmo)
    if activa is not None:
        activa.public_key = publica
        await session.flush()
        await _audit(session, "update", activa, actor)
        return DataClassReport("completed", activa.provider, activa.algorithm)
    nueva = CryptoKey(
        purpose="sign",
        data_class=data_class,
        algorithm=algoritmo,
        provider=proveedor.name,
        version=max((f.version for f in filas), default=0) + 1,
        state="active",
        wrapped_material=referencia.encode("ascii"),
        wrap_algorithm="reference",
        public_key=publica,
        created_by=actor,
    )
    return await _persist(session, nueva, actor)


async def _ensure_encrypt(
    session: AsyncSession, settings: Settings, data_class: str, actor: UUID
) -> DataClassReport:
    """La DEK `encrypt` de una clase sin columnas (S6-D72); con `ML-KEM-768` sin `kem`: 2."""
    filas = await _rows(session, "encrypt", data_class)
    activa = next((f for f in filas if f.state == "active"), None)
    if activa is not None:
        return DataClassReport("exists", activa.provider, activa.algorithm, "encrypt")
    version = max((f.version for f in filas), default=0) + 1
    try:
        nueva = await new_encrypt_row(
            session, settings, current_provider(), data_class, version, actor
        )
    except CryptoError as error:
        reject(str(error), COMMAND)
    return await _persist(session, nueva, actor)


async def _ensure_kem(session: AsyncSession, data_class: str, actor: UUID) -> DataClassReport:
    """La fila `kem` de la clase `key.wrap` (S10-D50); sin rotación en v1.0."""
    filas = await _rows(session, "kem", data_class)
    activa = next((f for f in filas if f.state == "active"), None)
    if activa is not None:
        return DataClassReport("exists", activa.provider, activa.algorithm, "kem")
    version = max((f.version for f in filas), default=0) + 1
    return await _persist(session, await new_kem_row(current_provider(), version, actor), actor)


async def run(
    settings: Settings,
    options: RuntimeOptions,
    data_class: str,
    actor_email: str | None,
    algorithm: str | None = None,
) -> DataClassReport:
    """Arranque con `crypto_runtime` y atribución a un admin activo (o al usuario técnico)."""
    sign = REGISTRY[data_class].sign
    async with crypto_runtime(settings, options, persist_keys=sign) as session:
        async with session.begin():
            actor = await resolve_admin_actor(session, actor_email, required=False)
        with unit_of_work(actor):
            async with session.begin():
                return await ensure_data_class(session, settings, data_class, actor, algorithm)


def algorithm_error(data_class: str, algorithm: str | None) -> str | None:
    """Rechazo previo y puro de `--algorithm`: solo una clase de firma y uno de sus algoritmos."""
    if algorithm is None:
        return None
    spec = REGISTRY.get(data_class)
    if spec is None or not spec.sign or algorithm not in spec_for(data_class).algorithms:
        return ALGORITMO_NO_ADMITIDO
    return None


def data_class_error(data_class: str) -> str | None:
    """Rechazo previo y puro (sin `.env` ni base): la clase no existe, o ni se firma ni es una
    clase cifrada sin columnas (esas las crea el arranque)."""
    spec = REGISTRY.get(data_class)
    if spec is None or not (spec.sign or spec.kem or (spec.encrypt and not spec.columns)):
        return f"unknown_data_class: {data_class} no es una clase de firma, de adjuntos ni kem"
    return None
