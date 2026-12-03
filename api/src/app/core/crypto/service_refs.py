"""Lecturas de solo conteo que `service.py` usa para decidir un retiro o una prueba de custodia
(S10-K4; parte de `service.py`, que las reexporta: quien las importa desde `service` no cambia).

Sin `FOR UPDATE` ni candados (esos viven en `service.py`, `test_guarded_calls.py`) y sin importar
`service.py`.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import column, func, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.context import SYSTEM_USER_ID
from app.core.crypto.models import CryptoKey, CryptoOp

_SIGNATURES = table("signatures", column("key_id"), schema="audit")
"""`audit.signatures` por nombre (sin importar `core/audit_sign`): solo se cuenta `key_id`."""
_BACKUP_SIGNATURES = table("backup_signatures", column("key_id"), schema="crypto")
"""`crypto.backup_signatures` por nombre (S10-G3; sin importar `core/backup_sign`)."""


async def signatures_reference(session: AsyncSession, key_id: UUID) -> bool:
    """Alguna firma (de la cadena o de un respaldo) se hizo con esa llave (S10-D56)."""
    for tabla in (_SIGNATURES, _BACKUP_SIGNATURES):
        cuantas = await session.scalar(
            select(func.count()).select_from(tabla).where(tabla.c.key_id == key_id)
        )
        if int(cuantas or 0) > 0:
            return True
    return False


async def wraps_live_deks(session: AsyncSession, kem_id: UUID) -> bool:
    """Alguna DEK no retirada está envuelta con esa fila `kem` (`wrap_key_id`, S10-D50)."""
    cuantas = await session.scalar(
        select(func.count())
        .select_from(CryptoKey)
        .where(CryptoKey.wrap_key_id == kem_id, CryptoKey.state != "retired")
    )
    return int(cuantas or 0) > 0


async def recent_kek_verify(session: AsyncSession, *, within: timedelta) -> bool:
    """Hay un `verify` `ok` de `kek.backup` de una persona (no el usuario técnico) en `within`."""
    desde = current_clock().now_utc() - within
    consulta = (
        select(func.count())
        .select_from(CryptoOp)
        .where(
            CryptoOp.verb == "verify",
            CryptoOp.data_class == "kek.backup",
            CryptoOp.result == "ok",
            CryptoOp.user_id != SYSTEM_USER_ID,
            CryptoOp.at >= desde,
        )
    )
    return int(await session.scalar(consulta) or 0) > 0
