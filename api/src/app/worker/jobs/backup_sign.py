"""Job diario `backup_sign`: firma por el bus el manifiesto del último respaldo (US-196; S10-D5,
S10-D17, S10-D56; ADR-008).

`run(ctx)`:
1. lee `latest.json` de `Settings.BACKUP_DIR` (volumen `backups`, SOLO LECTURA en el worker) con
   `bus.verified_manifest_bytes`: abre el archivo UNA vez y devuelve los bytes solo si la firma
   minisign verifica con `BACKUP_SIGN_PUBKEY`. Sin llave, sin manifiesto, con minisign ausente o
   mala, o con un manifiesto que no parsea: no firma y devuelve `ok` con `omitida = 1` (esa alarma
   es de `backup_check`; el bus nunca firma lo que minisign no avaló);
2. cada intento carga el keyring SOLO con `backup.signature` (`recovery.try_load`), firma con
   `core.backup_sign.sign_manifest` (candado `4_270_007`) con `statement_timeout` acotado y
   confirma; el intento entero vence a los `ATTEMPT_TIMEOUT_S` y hace rollback;
3. custodio sellado, inalcanzable o intento vencido: primer intento y hasta tres reintentos con
   esperas `RETRY_WAITS_S`; agotados, `ok=False`, `sellado = 1` y la alerta `backup_sign_failed`;
4. cualquier otro `CryptoError` (por ejemplo `key_missing`) no se reintenta (`attempts = 1`).
La firma se guarda en la base; el job no escribe en la carpeta de respaldos. Los `details` son
enteros; las alertas y los logs no llevan firmas ni digests (solo tipo y conteos).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Final

from sqlalchemy.exc import DBAPIError

from app.core.alerts import alert
from app.core.audit_sign import limit_statement_time
from app.core.backup_sign import BackupSignOutcome, read_verified_manifest, sign_manifest
from app.core.config import get_settings
from app.core.crypto import recovery
from app.core.crypto.errors import CryptoError
from app.worker.jobs.backup_check import Manifest, parse_manifest
from app.worker.registry import get_registry
from app.worker.runner import JobContext, JobResult

NAME: Final = "backup_sign"
CRYPTO_CLASSES: Final = frozenset({"backup.signature"})
RETRY_WAITS_S: Final = (2, 4, 8)
ATTEMPT_TIMEOUT_S: Final = 10
"""Tope por intento: `statement_timeout` y el timeout del proveedor no pasan de 10 s; un intento
colgado vence, hace rollback y libera el candado."""
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

UNAVAILABLE: Final = "crypto_unavailable"
ATTEMPT_TIMED_OUT: Final = "attempt_timeout"
DB_TIMEOUT: Final = "db_timeout"

logger = logging.getLogger("app.worker")

__all__ = [
    "ATTEMPT_TIMEOUT_S",
    "CRYPTO_CLASSES",
    "NAME",
    "RETRY_WAITS_S",
    "get_settings",
    "run",
    "sleep",
]


class _Retryable(Exception):
    """Fallo que merece reintento; `code` es un nombre de tipo sin texto del proveedor."""

    def __init__(self, code: str, *, sealed: bool) -> None:
        super().__init__(code)
        self.code = code
        self.sealed = sealed


def _classes() -> frozenset[str]:
    """Las clases de su `JobSpec`; sin registro, las del módulo."""
    return next((s.crypto_classes for s in get_registry() if s.name == NAME), CRYPTO_CLASSES)


async def _attempt(ctx: JobContext, manifiesto: Manifest, datos: bytes) -> BackupSignOutcome:
    estado = await recovery.try_load(
        ctx.session_factory,
        get_settings(),
        create_missing=False,
        classes=_classes(),
        with_signing=True,
    )
    if estado != "ok":
        raise _Retryable(UNAVAILABLE, sealed=True)
    try:
        async with ctx.session_factory() as session:
            await limit_statement_time(session, ATTEMPT_TIMEOUT_S)
            resultado = await sign_manifest(
                session,
                name=manifiesto.name,
                created_at=manifiesto.created_at,
                manifest_bytes=datos,
            )
            await session.commit()
    except CryptoError as error:
        if error.code == UNAVAILABLE:
            raise _Retryable(UNAVAILABLE, sealed=True) from None
        raise
    return resultado


async def _bounded_attempt(
    ctx: JobContext, manifiesto: Manifest, datos: bytes
) -> BackupSignOutcome:
    try:
        return await asyncio.wait_for(_attempt(ctx, manifiesto, datos), ATTEMPT_TIMEOUT_S)
    except DBAPIError:  # statement_timeout, conexión caída: reintentable, nunca crudo al runner
        raise _Retryable(DB_TIMEOUT, sealed=False) from None
    except TimeoutError:
        raise _Retryable(ATTEMPT_TIMED_OUT, sealed=False) from None


def _failed(details: dict[str, int], error_type: str, attempts: int) -> JobResult:
    alert("backup_sign_failed", job=NAME, result="error", error_type=error_type, attempts=attempts)
    return JobResult(ok=False, details=details)


async def _manifiesto_verificado(
    carpeta: Path, pubkey: str | None
) -> tuple[Manifest, bytes] | None:
    """El manifiesto y sus bytes si minisign los avaló; `None` en cualquier otro caso."""
    if pubkey is None:
        logger.warning("backup_sign sin BACKUP_SIGN_PUBKEY: no hay con qué avalar el manifiesto")
        return None
    datos = await asyncio.to_thread(read_verified_manifest, carpeta, pubkey)
    if datos is None:
        return None
    manifiesto = parse_manifest(datos)
    return None if manifiesto is None else (manifiesto, datos)


async def run(ctx: JobContext) -> JobResult:
    details = dict.fromkeys(("firmadas", "nada_nuevo", "reintentos", "sellado", "omitida"), 0)
    ajustes = get_settings()
    avalado = await _manifiesto_verificado(Path(ajustes.BACKUP_DIR), ajustes.BACKUP_SIGN_PUBKEY)
    if avalado is None:
        details["omitida"] = 1
        return JobResult(ok=True, details=details)
    manifiesto, datos = avalado
    reintentos = 0
    while True:
        try:
            resultado = await _bounded_attempt(ctx, manifiesto, datos)
        except _Retryable as fallo:
            details["sellado"] = int(fallo.sealed or bool(details["sellado"]))
            if reintentos >= len(RETRY_WAITS_S):
                logger.warning(
                    "backup_sign: agotó los reintentos", extra={"attempts": reintentos + 1}
                )
                return _failed(details, fallo.code, reintentos + 1)  # + el primer intento
            await sleep(RETRY_WAITS_S[reintentos])
            reintentos += 1
            details["reintentos"] = reintentos
            continue
        except CryptoError as error:
            logger.warning("backup_sign: intento fallido", extra={"error_code": error.code})
            return _failed(details, error.code, 1)
        break
    details["firmadas" if resultado.kind == "signed" else "nada_nuevo"] = 1
    return JobResult(ok=True, details=details)
