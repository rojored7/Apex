"""Carga del keyring de los comandos que cifran (S4B-D30, D62); extraída de `cli_base.py` en B1.

Solo la importa `cli_base` (`crypto_runtime` y `member_account_id`, S10-D72). Cada corrida abre
las DEK y las deja en el keyring del proceso; si no se creó ninguna llave nueva, la transacción
se deshace: las filas `unwrap` de `crypto_ops` son ruido de cada arranque y una segunda corrida
idempotente (`seed --demo`, `import-members`) no debe dejar rastro nuevo (US-111, criterio de
idempotencia).
"""

from __future__ import annotations

from typing import Any, Final
from uuid import UUID

import typer
from sqlalchemy import select

from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import oplog
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.envelope import Unwrapper
from app.core.crypto.errors import CryptoError, CryptoUnavailable
from app.core.crypto.models import CryptoKey
from app.core.crypto.provider import (
    ProviderResolver,
    configure_provider,
    current_provider,
    get_provider_named,
    make_resolver,
)

CUSTODY_UNAVAILABLE_MESSAGE: Final = (
    "crypto: las llaves no están disponibles para buscar cuentas de socios"
)
_RAZON = {
    "sealed": "OpenBao sellado: desellar OpenBao antes de continuar",
    "unreachable": "OpenBao inalcanzable: revise la red y OPENBAO_ADDR",
    "forbidden": "OpenBao rechazó el token del servicio",
    "not_loaded": "las llaves no están cargadas",
}


async def _open_active_rows(session: Any, resolver: ProviderResolver) -> None:
    """Abre cada fila `active` no `sign` (S4B-D62): una que no abre sale con 2, sin `INSERT`."""
    filas = await session.execute(
        select(
            CryptoKey.id,
            CryptoKey.purpose,
            CryptoKey.state,
            CryptoKey.provider,
            CryptoKey.wrap_algorithm,
            CryptoKey.wrap_key_id,
            CryptoKey.wrapped_material,
        ).where(CryptoKey.state == "active", CryptoKey.purpose != "sign")
    )
    abridor = Unwrapper(resolver)
    try:
        for fila in filas.all():
            if fila.purpose == "kem":  # la semilla abre y su id coincide; no se conserva
                semilla = await abridor.open_kem_seed(fila)
                semilla[:] = bytes(len(semilla))
            else:
                await abridor.open_row(fila, session=session)
    except CryptoUnavailable as error:
        typer.echo(f"crypto: {_RAZON[error.reason]}", err=True)
        raise typer.Exit(code=2) from None
    except CryptoError:
        typer.echo("crypto: unwrap_failed: una DEK activa no se abre con la KEK", err=True)
        raise typer.Exit(code=2) from None


async def load_keyring(
    session: Any,
    resolver: ProviderResolver,
    *,
    persist: bool = True,
    wrap_alg: str = "classic",
) -> None:
    """Bajo `SYSTEM_USER_ID`: abre cada DEK `active` existente (si una no se desenvuelve,
    `unwrap_failed`, salida 2 y ningún `INSERT`: S4B-D62) y luego `ensure_keys`; confirma solo
    si `ensure_keys` creó llaves (hay filas `wrap` pendientes) y `persist`, si no, deshace.
    `persist=False` (`import-members --dry-run`): las llaves faltantes viven solo en el keyring
    del proceso y no se escribe nada, ni en `crypto_keys` ni en `crypto_ops`. `wrap_alg` es
    `CRYPTO_WRAP_ALG` (S10-D51): solo cambia la envoltura de las DEK que `ensure_keys` deba crear;
    sin fila `kem` activa y con `ML-KEM-768` sale 2 con `kem_missing` y ningún `INSERT`."""
    proveedor = current_provider()
    with actor_scope(SYSTEM_USER_ID):
        async with session.begin():
            await _open_active_rows(session, resolver)
            try:
                await ensure_keys(session, proveedor, resolver, wrap_alg=wrap_alg)
            except CryptoError as error:
                if error.code != "kem_missing":
                    raise
                typer.echo(f"crypto: {error}", err=True)
                raise typer.Exit(code=2) from None
            creadas = any(fila.verb == "wrap" for fila in oplog.pending_rows())
            if not (persist and creadas):
                await session.rollback()  # nada que guardar: sin filas `unwrap`


async def load_crypto_on_demand(session: Any, settings: Settings) -> None:
    """Carga proveedor y keyring SOLO cuando un comando de cuentas busca a un socio por índice
    ciego (S10-D72): sin firma (`with_signing=False`) y sin escribir llaves (`persist=False`).
    Con la KEK o el custodio no disponibles sale con 2 y un texto fijo, sin rutas ni causas. La
    sesión no debe tener una transacción abierta (`load_keyring` abre la suya)."""
    try:
        creacion = get_provider_named(settings, settings.CRYPTO_PROVIDER, with_signing=False)
        configure_provider(creacion)
        resolver = make_resolver(settings, creation=creacion, with_signing=False)
    except CryptoError:
        typer.echo(CUSTODY_UNAVAILABLE_MESSAGE, err=True)
        raise typer.Exit(code=2) from None
    try:
        await load_keyring(session, resolver, persist=False)
    except typer.Exit:
        raise
    except Exception:  # proveedor sellado o inalcanzable: texto fijo, sin causa ni rutas
        typer.echo(CUSTODY_UNAVAILABLE_MESSAGE, err=True)
        raise typer.Exit(code=2) from None


async def member_account_id(session: Any, settings: Settings, email: str) -> UUID | None:
    """Id de la cuenta de socio de `email` por índice ciego, o `None`. Carga el keyring bajo
    demanda; con el custodio sellado sale con 2 y el mismo texto fijo."""
    from app.modules.auth.service import account_id_by_login_email

    await load_crypto_on_demand(session, settings)
    try:
        async with session.begin():
            return await account_id_by_login_email(session, email)
    except CryptoError:
        typer.echo(CUSTODY_UNAVAILABLE_MESSAGE, err=True)
        raise typer.Exit(code=2) from None
