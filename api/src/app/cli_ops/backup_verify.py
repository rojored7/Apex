"""`verify-backup [--manifest]` (S10-G3, US-196; S10-D5, S10-D17, S10-D56; ADR-008).

Solo lectura: no necesita keyring ni custodio (verifica con la pública de la fila de `crypto_keys`)
y deja la fila `verify` de `crypto_ops`. Salidas: 0 si minisign, los digests de los archivos y la
firma del bus son válidos; 1 si algo no verifica; 2 sin `BACKUP_SIGN_PUBKEY` o con un `--manifest`
que no se llama `latest.json`; 3 si minisign y digests están bien y no hay firma del bus (esperado
tras restaurar el respaldo N: su firma quedó dentro del N+1). Nunca imprime firmas ni digests.
"""

from __future__ import annotations

from datetime import UTC
from pathlib import Path
from typing import Annotated, Final
from uuid import UUID

import typer
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli_base
from app.cli_base import RuntimeOptions, _run, cli_runtime, reject, runtime_options, unit_of_work
from app.cli_manifest import NOT_VETTED, backup_manifest_path, vetted_backup_manifest
from app.core.backup_sign import check_manifest, verifying_key
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID
from app.worker.jobs.backup_check import check_files

COMMAND: Final = "verify-backup"


def _say(texto: str, *, error: bool = False) -> None:
    typer.echo(f"{COMMAND}: {texto}", err=error)


def creator_label(user_id: UUID) -> str:
    """Quién creó la llave (SEC-L3): `sistema` para el técnico o el id del usuario. Nunca su correo
    (dato personal); el id basta para buscarlo en el panel."""
    return "sistema" if user_id == SYSTEM_USER_ID else str(user_id)


async def _key_line(session: AsyncSession, datos: bytes, name: str) -> str | None:
    llave = await verifying_key(session, datos, name=name)
    if llave is None:
        return None
    creada = llave.created_at.astimezone(UTC).isoformat(timespec="seconds")
    quien = creator_label(llave.created_by)
    return f"llave={llave.key_id} creada={creada} creador={quien}"


async def _verify(settings: Settings, options: RuntimeOptions, ruta: Path) -> int:
    if (avalado := vetted_backup_manifest(ruta, settings.BACKUP_SIGN_PUBKEY or "")) is None:
        _say(NOT_VETTED, error=True)
        return 1
    manifiesto, datos = avalado
    files_ok, sizes_ok = await check_files(ruta.parent, manifiesto)
    if not (files_ok and sizes_ok):
        _say(f"{manifiesto.name}: los archivos no coinciden con el manifiesto", error=True)
        return 1
    async with cli_runtime(settings, options) as session:
        with unit_of_work():
            async with session.begin():
                resultado = await check_manifest(session, datos, name=manifiesto.name)
                llave = (
                    await _key_line(session, datos, manifiesto.name)
                    if resultado == "valid"
                    else None
                )
    if resultado == "valid":
        _say(f"{manifiesto.name}: minisign, archivos y firma del bus válidos")
        if llave is not None:
            _say(f"firma del bus avalada por {llave}")
        return 0
    if resultado == "missing":
        _say(f"{manifiesto.name}: minisign y archivos bien; sin firma del bus", error=True)
        return 3
    _say(f"{manifiesto.name}: la firma del bus NO verifica", error=True)
    return 1


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def verify_backup_command(
        ctx: typer.Context,
        manifest: Annotated[Path | None, typer.Option("--manifest")] = None,
    ) -> None:
        """Verifica minisign, los digests de los archivos y la firma del bus de un respaldo."""
        settings, opciones = cli_base.get_settings(), runtime_options(ctx)
        if isinstance(ruta := backup_manifest_path(settings, manifest), str):
            reject(ruta, COMMAND)
        if codigo := _run(_verify(settings, opciones, ruta)):
            raise typer.Exit(code=codigo)
