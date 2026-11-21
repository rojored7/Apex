"""`sign-backup [--manifest] [--as]` (S10-G3, US-196; S10-D5, S10-D56; ADR-008).

Firma por el bus el manifiesto que minisign avaló, con la misma función que el job
(`core.backup_sign.sign_manifest`). `--manifest` es la ruta de un `latest.json` (su `.minisig` al
lado); por omisión `BACKUP_DIR/latest.json`. Exige `BACKUP_SIGN_PUBKEY`. Salidas: 0 firmó o sin
novedades; 1 minisign no avala el manifiesto o la firma falló; 2 custodio sellado o uso (con
`ENV=production` exige `--as`). La salida lleva solo el nombre del juego: nunca firmas ni digests.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Final

import typer

from app import cli_base
from app.cli_base import (
    RuntimeOptions,
    _run,
    crypto_runtime,
    production_guard_error,
    reject,
    resolve_admin_actor,
    runtime_options,
    unit_of_work,
)
from app.cli_manifest import NOT_VETTED, backup_manifest_path, vetted_backup_manifest
from app.core.audit_sign import limit_statement_time
from app.core.backup_sign import check_manifest, sign_manifest
from app.core.config import Settings
from app.core.crypto.errors import CryptoError, CryptoUnavailable

COMMAND: Final = "sign-backup"
SIGN_TIMEOUT_S: Final = 30
SEALED: Final = "el custodio de llaves no responde: desellar OpenBao y reintentar"


def _say(texto: str, *, error: bool = False) -> None:
    typer.echo(f"{COMMAND}: {texto}", err=error)


async def _sign(settings: Settings, options: RuntimeOptions, email: str | None, ruta: Path) -> int:
    if (avalado := vetted_backup_manifest(ruta, settings.BACKUP_SIGN_PUBKEY or "")) is None:
        _say(NOT_VETTED, error=True)
        return 1
    manifiesto, datos = avalado
    vigente = "valid"
    async with crypto_runtime(settings, options) as session:
        async with session.begin():
            actor = await resolve_admin_actor(session, email, required=False)
        try:
            with unit_of_work(actor):
                async with session.begin():
                    await limit_statement_time(session, SIGN_TIMEOUT_S)
                    resultado = await asyncio.wait_for(
                        sign_manifest(
                            session,
                            name=manifiesto.name,
                            created_at=manifiesto.created_at,
                            manifest_bytes=datos,
                            by=actor,
                        ),
                        SIGN_TIMEOUT_S,
                    )
                    # `nothing_new` también sale si la fila guardada NO verifica y la llave activa
                    # es la misma: eso no es «sin novedades» (revisión de seguridad de G3).
                    if resultado.kind == "nothing_new":
                        vigente = await check_manifest(session, datos, name=manifiesto.name)
        except CryptoUnavailable:
            _say(SEALED, error=True)
            return 2
        except CryptoError as error:
            _say(f"no se pudo firmar el manifiesto ({error.code})", error=True)
            return 1
        except Exception as error:  # el proveedor falló: solo el tipo, nunca su texto
            _say(f"no se pudo firmar el manifiesto ({type(error).__name__})", error=True)
            return 1
    if resultado.kind == "nothing_new" and vigente != "valid":
        _say(
            f"{manifiesto.name}: la firma guardada NO verifica y no se puede reemplazar", error=True
        )
        return 1
    _say(f"{manifiesto.name}: " + ("firmado" if resultado.kind == "signed" else "sin novedades"))
    return 0


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def sign_backup_command(
        ctx: typer.Context,
        manifest: Annotated[Path | None, typer.Option("--manifest")] = None,
        actor: Annotated[str | None, typer.Option("--as")] = None,
    ) -> None:
        """Firma por el bus el manifiesto que minisign avaló (no los archivos)."""
        settings, opciones = cli_base.get_settings(), runtime_options(ctx)
        if (rechazo := production_guard_error(settings, opciones, actor)) is not None:
            reject(rechazo, COMMAND)
        if isinstance(ruta := backup_manifest_path(settings, manifest), str):
            reject(ruta, COMMAND)
        if codigo := _run(_sign(settings, opciones, actor, ruta)):
            raise typer.Exit(code=codigo)
