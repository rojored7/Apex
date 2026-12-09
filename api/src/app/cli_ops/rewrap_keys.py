"""`rewrap-keys --to <ML-KEM-768|classic> --as <correo>` (S10-R1, S10-D3, S10-D54): solo la
envoltura de las DEK, solo en bases de prueba. Salida 0 listo, 1 falló o interrumpido, 2 rechazo."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Final
from uuid import UUID

import typer
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli_base
from app.cli_base import (
    RuntimeOptions,
    _run,
    cli_runtime,
    production_guard_error,
    reject,
    resolve_admin_actor,
    runtime_options,
    unit_of_work,
)
from app.cli_manifest import (
    CustodyRejected,
    audit_keys_update,
    confirmation_error,
    custody_errors,
    exit_after_failure,
    rewrap_custody,
)
from app.core import db
from app.core.clock import current_clock
from app.core.config import Settings
from app.core.crypto import provider as provider_mod
from app.core.crypto import rewrap, rotation
from app.core.crypto.errors import CryptoError
from app.core.crypto.migration import MigrationResult, SessionFactory
from app.core.crypto.provider import ProviderResolver

COMMAND: Final = "rewrap-keys"
INTERRUPTED_TEXT: Final = "interrumpido (--max-keys o saltadas); repita el comando"


@dataclass(frozen=True)
class Pedido:
    target: str
    actor: str | None
    confirm: str | None
    manifest: Path
    dry_run: bool
    status: bool
    max_keys: int | None
    real_db: bool


async def _exigir(session: AsyncSession, settings: Settings, p: Pedido) -> None:
    try:
        await rewrap_custody(session, settings, p.manifest, now=current_clock().now_utc())
    except CustodyRejected as error:
        reject(str(error), COMMAND)
    if (rechazo := confirmation_error("REENVOLVER", yes=False, given=p.confirm)) is not None:
        reject(rechazo, COMMAND)


async def _escribir(
    session: AsyncSession,
    fabrica: SessionFactory,
    resolver: ProviderResolver,
    p: Pedido,
    a: UUID,
    nombre: str | None,
) -> MigrationResult:
    with unit_of_work(a):
        try:
            r = await rewrap.rewrap_keys(
                fabrica, target=p.target, resolver=resolver, actor=a, max_keys=p.max_keys
            )
        except Exception:  # un fallo inesperado tras N llaves también deja su auditoría
            aborto = rewrap.audit_detail(p.target, nombre, p.real_db)
            await audit_keys_update(session, a, None, aborto)
            raise
        detalle = rewrap.audit_detail(p.target, nombre, p.real_db, r)
        await audit_keys_update(session, a, r.job_id, detalle)
    return r


async def _flow(settings: Settings, opciones: RuntimeOptions, p: Pedido) -> None:
    async with cli_runtime(settings, opciones) as session:
        async with session.begin():
            nombre = await rewrap.current_database(session)
        if (rechazo := rewrap.database_error(nombre, allow_real=p.real_db)) is not None:
            reject(rechazo, COMMAND)  # la guarda corre ANTES de cargar llaves (S10-D3)
        async with session.begin():
            actor = await resolve_admin_actor(session, p.actor, required=True)
        if p.status:
            for linea in await rewrap.status_lines(session):
                typer.echo(f"{COMMAND}: {linea}")
            return
        fabrica, resolver = db.get_sessionmaker(), provider_mod.make_resolver(settings)
        try:
            previa = await rewrap.rewrap_keys(
                fabrica, target=p.target, resolver=resolver, actor=actor, dry_run=True
            )
        except CryptoError as error:
            reject(rewrap.error_text(error.code), COMMAND)
        if previa.total == 0:
            typer.echo(f"{COMMAND}: nada que re-envolver")
            return
        typer.echo(f"{COMMAND}: total={previa.total}")
        if p.dry_run:
            typer.echo(f"{COMMAND}: dry-run: no se escribió nada")
            return
        with unit_of_work(actor):  # la firma del bus deja `verify` en crypto_ops (S10-D113)
            await _exigir(session, settings, p)
        with custody_errors(COMMAND):
            async with rotation.kek_lock(fabrica):
                resultado = await _escribir(session, fabrica, resolver, p, actor, nombre)
        typer.echo(f"{COMMAND}: hecho={resultado.done}/{resultado.total}")
        if resultado.failed_key_id is not None:
            exit_after_failure(COMMAND, resultado)
        if resultado.error == rewrap.INTERRUPTED or resultado.skipped:
            typer.echo(f"{COMMAND}: {INTERRUPTED_TEXT}", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"{COMMAND}: re-envoltura completa")


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def rewrap_keys_command(
        ctx: typer.Context,
        to: Annotated[str, typer.Option("--to")],
        actor: Annotated[str | None, typer.Option("--as")] = None,
        confirm: Annotated[str | None, typer.Option("--confirm")] = None,
        manifest: Annotated[Path, typer.Option("--manifest")] = Path("/data/backups/latest.json"),
        dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
        status: Annotated[bool, typer.Option("--status")] = False,
        max_keys: Annotated[int | None, typer.Option("--max-keys", min=1)] = None,
        real_database: Annotated[bool, typer.Option("--i-know-real-database")] = False,
    ) -> None:
        """Re-envuelve las DEK a ML-KEM-768 o a la clásica (solo bases de prueba)."""
        settings, opciones = cli_base.get_settings(), runtime_options(ctx)
        if to not in rewrap.TARGETS:
            reject("--to debe ser ML-KEM-768 o classic", COMMAND)
        if (rechazo := production_guard_error(settings, opciones, actor)) is not None:
            reject(rechazo, COMMAND)
        pedido = Pedido(to, actor, confirm, manifest, dry_run, status, max_keys, real_database)
        _run(_flow(settings, opciones, pedido))
