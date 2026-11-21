"""`push-interval [--set <segundos>] [--as <correo>]` (S10-D7, US-194; S10-D4, S10-D39).

El intervalo del envío push frecuente del worker se guarda en `settings.channels.push` y SOLO lo
cambia este comando (el panel enciende o apaga el canal, pero conserva el intervalo):

- sin opciones muestra el valor vigente y si el canal está encendido; no escribe;
- `--set <segundos>` lo cambia (60 a 3.600; fuera de cota sale con 2 y dice el rango) con
  `settings.service.set_push_interval`: auditado a nombre de `--as` (admin activo) o del usuario
  técnico, sube la `version` de la sección. El worker lo lee en un máximo de 30 s, sin reiniciar.

Con `ENV=production`, `--set` exige `--as` de un admin y rechaza `--db-timeouts off`; mostrar no
pide `--as`. Imprime solo el valor y el estado, nunca ids ni correos. Uso:
`docker compose --profile tools run --rm tools push-interval --set 120 --as <correo>`.
"""

from __future__ import annotations

from typing import Annotated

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

COMMAND = "push-interval"
RANGE_MIN = 60
RANGE_MAX = 3_600


def _line(enabled: bool, seconds: int) -> str:
    return f"{COMMAND}: {seconds} s (push {'encendido' if enabled else 'apagado'})"


async def _show(settings: Settings, options: RuntimeOptions) -> str:
    from app.modules.settings import service

    async with cli_runtime(settings, options) as session:
        async with session.begin():
            horario = await service.push_schedule(session)
    return _line(horario.enabled, horario.interval_s)


async def _set(
    settings: Settings, options: RuntimeOptions, seconds: int, actor_email: str | None
) -> str:
    from app.modules.settings import service

    async with cli_runtime(settings, options) as session:
        async with session.begin():
            actor = await resolve_admin_actor(session, actor_email, required=False)
        # El actor debe seguir fijado durante el commit: la auditoría se escribe en el flush.
        with unit_of_work(actor):
            async with session.begin():
                await service.set_push_interval(session, seconds, by=actor)
                horario = await service.push_schedule(session)
    return _line(horario.enabled, horario.interval_s)


def register(app: typer.Typer) -> None:
    @app.command(COMMAND)
    def push_interval_command(
        ctx: typer.Context,
        set_seconds: Annotated[
            int | None,
            typer.Option("--set", help=f"Segundos entre envíos ({RANGE_MIN} a {RANGE_MAX})"),
        ] = None,
        actor: Annotated[str | None, typer.Option("--as")] = None,
    ) -> None:
        """Muestra o cambia cada cuántos segundos el worker envía los avisos push."""
        settings = cli_base.get_settings()
        opciones = runtime_options(ctx)
        if set_seconds is None:
            typer.echo(_run(_show(settings, opciones)))
            return
        if (rechazo := production_guard_error(settings, opciones, actor)) is not None:
            reject(rechazo, COMMAND)
        if not RANGE_MIN <= set_seconds <= RANGE_MAX:
            reject(f"--set debe estar entre {RANGE_MIN} y {RANGE_MAX} segundos", COMMAND)
        typer.echo(_run(_set(settings, opciones, set_seconds, actor)))
