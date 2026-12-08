"""`cbom [--format json|cyclonedx] [--out <archivo>] [--as <correo>]` (S10-Q1, US-197; S10-D57).

Exporta el CBOM (inventario criptográfico) con el mismo armado que `GET /crypto/cbom`
(`core/crypto/cbom_cyclonedx.render_cbom`): `json` (`apex-cbom/1`, por omisión) o `cyclonedx`
(CycloneDX 1.6). Sin material ni referencias de llaves (S6-D57). No necesita keyring ni proveedor.

- sin `--out`, el documento va a la salida estándar y NADA más (los mensajes salen por stderr);
- con `--out`, el archivo se crea con `O_EXCL` y modo 0600: nunca pisa uno existente. Se abre ANTES
  de leer nada, de modo que una ruta mala sale con 2 sin dejar rastro en la auditoría;
- deja una fila de auditoría `export` sobre `crypto.crypto_keys` con `{count, format}`, a nombre de
  `--as` (admin activo) o del usuario técnico; la fila se confirma antes de entregar el cuerpo;
- con `ENV=production` exige `--as` de un admin y rechaza `--db-timeouts off`.

Imprime solo el documento: ni ids de usuario ni correos. Uso: `docker compose --profile tools run
--rm tools cbom --format cyclonedx --as <correo> --out <archivo>`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import typer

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
from app.core.config import Settings

COMMAND = "cbom"
AUDIT_TABLE = "crypto.crypto_keys"
OUT_FAILED = "no se pudo crear el archivo de salida (¿ya existe o falta la carpeta?)"
Formato = Literal["json", "cyclonedx"]
OUT_MODE = 0o600
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # 0 donde no existe (Windows); O_EXCL ya rechaza enlaces
OUT_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW | getattr(os, "O_BINARY", 0)


async def _export(
    settings: Settings, options: RuntimeOptions, formato: Formato, actor_email: str | None
) -> bytes:
    from app.core import audit
    from app.core.clock import current_clock
    from app.core.crypto import inventory
    from app.core.crypto.cbom_cyclonedx import render_cbom

    async with cli_runtime(settings, options) as session:
        async with session.begin():
            actor = await resolve_admin_actor(session, actor_email, required=False)
        # El actor debe seguir fijado durante el commit: la auditoría se escribe en el flush.
        with unit_of_work(actor):
            async with session.begin():
                llaves = await inventory.all_keys(session)
                resumen = await inventory.summary(session)
                cbom = render_cbom(
                    formato,
                    llaves,
                    app_version=settings.APP_VERSION,
                    generated_at=current_clock().now_utc(),
                    serial=uuid4(),
                    provider=resumen.provider,
                    tls_declared=bool(settings.APEX_DOMAIN),
                )
                await audit.record(
                    session,
                    action="export",
                    table_name=AUDIT_TABLE,
                    record_id=None,
                    before=None,
                    after={"count": len(llaves), "format": cbom.audit_format},
                    user_id=actor,
                )
    return cbom.body


def _open_out(path: Path) -> int:
    try:
        return os.open(path, OUT_FLAGS, OUT_MODE)
    except OSError:
        reject(OUT_FAILED, COMMAND)


def _write_out(fd: int, path: Path, body: bytes) -> None:
    try:
        archivo = os.fdopen(fd, "wb")
    except OSError:
        os.close(fd)
        path.unlink(missing_ok=True)
        reject(OUT_FAILED, COMMAND)
    try:
        with archivo:
            archivo.write(body)
            archivo.flush()
            os.fsync(archivo.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        reject(OUT_FAILED, COMMAND)


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def cbom_command(
        ctx: typer.Context,
        formato: Annotated[
            Formato, typer.Option("--format", help="json (apex-cbom/1) o cyclonedx (1.6)")
        ] = "json",
        out: Annotated[
            Path | None, typer.Option("--out", help="Archivo nuevo (modo 0600, no pisa)")
        ] = None,
        actor: Annotated[str | None, typer.Option("--as")] = None,
    ) -> None:
        """Exporta el CBOM (inventario criptográfico, sin material de llaves)."""
        settings = cli_base.get_settings()
        opciones = runtime_options(ctx)
        if (rechazo := production_guard_error(settings, opciones, actor)) is not None:
            reject(rechazo, COMMAND)
        fd = _open_out(out) if out is not None else None
        try:
            cuerpo = _run(_export(settings, opciones, formato, actor))
        except BaseException:
            if fd is not None and out is not None:
                os.close(fd)
                out.unlink(missing_ok=True)
            raise
        if fd is not None and out is not None:
            _write_out(fd, out, cuerpo)
            return
        typer.echo(cuerpo.decode("utf-8"))
