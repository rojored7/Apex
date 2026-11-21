"""`vapid-keys --out <archivo>` (S10-D6, US-194; S10-D38, M-7).

Genera un par VAPID (P-256) para el web push. La llave PRIVADA se escribe SOLO en `--out`, con
`O_EXCL` (nunca sobrescribe), `O_NOFOLLOW` y modo 600 (como `export-kek`): dos líneas
`VAPID_PRIVATE_KEY=...` y `VAPID_PUBLIC_KEY=...` listas para el `.env.ops` del worker y de `tools`.
La salida estándar lleva únicamente la pública (`VAPID_PUBLIC_KEY=...`, no es secreta: va también
al `.env` del api) y la ruta; la privada jamás se imprime ni se registra.

No toca la base ni el bus de cifrado, y no pide `--as`. Los agentes solo lo corren en pruebas y en
`apex-smoke` (el archivo se borra al cerrar). Salida 2 si `--out` ya existe, es un enlace
simbólico o su carpeta no existe.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Annotated, Final

import typer

from app.cli_base import reject
from app.core.crypto.vapid import generate_vapid_pair

COMMAND = "vapid-keys"
FILE_MODE: Final = 0o600


def _write_private(out: Path, contenido: str) -> None:
    """Crea `out` (nuevo, `O_EXCL`, sin seguir enlaces, 600) y lo borra si la escritura falla."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(out, flags, FILE_MODE)
    escrito = False
    try:
        with os.fdopen(descriptor, "wb") as archivo:
            archivo.write(contenido.encode("ascii"))
            archivo.flush()
            os.fsync(archivo.fileno())
        escrito = True
    finally:
        if not escrito:
            with contextlib.suppress(OSError):
                out.unlink()


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def vapid_keys_command(
        out: Annotated[Path, typer.Option("--out", help="Archivo nuevo para la llave privada")],
    ) -> None:
        """Genera un par VAPID: la privada al archivo `--out` (600), la pública a la salida."""
        if out.is_symlink():
            reject("--out no puede ser un enlace simbólico", COMMAND)
        par = generate_vapid_pair()
        try:
            _write_private(
                out,
                f"VAPID_PRIVATE_KEY={par.private}\nVAPID_PUBLIC_KEY={par.public}\n",
            )
        except FileExistsError:
            reject("--out ya existe: no se sobrescribe", COMMAND)
        except OSError:
            reject("no se pudo crear --out (¿existe la carpeta?)", COMMAND)
        typer.echo(f"{COMMAND}: llave privada escrita en {out}")
        typer.echo(f"VAPID_PUBLIC_KEY={par.public}")
