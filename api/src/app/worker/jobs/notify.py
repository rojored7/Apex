"""Job diario `notify`: genera y envía los avisos del día (S5-B8, US-124 a US-126; S5-D35, S5-D86).

`run(ctx)`: tres fases en un `JobResult` de enteros:
1. `generate`: `notifications.service.generate_today(session, ctx.today)` (confirma por lote);
2. `send`: `notifications.service.send_pending(session_factory, ctx.today, settings=...)`, SOLO si
   `recovery.try_load(..., create_missing=False, classes=_classes())` deja el keyring
   cargado; si no (custodio sellado o inalcanzable), omite la fase, `details["sellado"] = 1` y
   el job queda `ok` (`recovery` ya emitió `crypto_sealed` al cambiar el estado, sin repetirlo).
   `forbidden` y `unwrap_failed` no se tragan: el job falla (M-4);
3. `push` (S10-D6): `notifications.service.send_pending_push` drena los avisos `push` del día; no
   descifra nada, así que corre también con el custodio sellado (`details` suma `push_enviados`,
   `push_fallidos`, `push_omitidos` y `push_pendientes` solo si el canal tuvo algo, y
   `push_sin_credenciales` = 1 si está encendido sin las `VAPID_*`);
4. `summary`: `alert("notify_summary", ...)` solo con enteros (los conteos del correo).
`ok = fallidos == 0 and sin_conexion == 0`, sumando también los del push (los omitidos no son
error; los avisos sin conexión sí, S9-D47: el runner alerta `job_failed`).
`run_send_only(ctx)`: solo las fases de envío y resumen (CLI `notify --send-only`). Solo importa
`service` de `notifications` (sin SQL ni privados).
"""

from __future__ import annotations

import logging
from typing import Final

from app.core.alerts import alert
from app.core.config import Settings, get_settings
from app.core.crypto import recovery
from app.modules.notifications import service as notifications_service
from app.worker.registry import get_registry
from app.worker.runner import JobContext, JobResult

NAME: Final = "notify"
SEALED_ALERT: Final = "crypto_sealed"
SEALED_KEY: Final = "sellado"

logger = logging.getLogger("app.worker")


def _classes() -> frozenset[str]:
    """Las clases que abre el job: las de su `JobSpec` (S6-D42, O11)."""
    return next(s.crypto_classes for s in get_registry() if s.name == NAME)


__all__ = ["NAME", "get_settings", "notifications_service", "recovery", "run", "run_send_only"]


async def _generate(ctx: JobContext) -> dict[str, int]:
    async with ctx.session_factory() as session:
        resultado = await notifications_service.generate_today(session, ctx.today)
        await session.commit()
    return {
        "generados": resultado.generados,
        "ya_renovaron": resultado.ya_renovaron,
        "sin_consentimiento": resultado.sin_consentimiento,
        "sin_reglas": int(resultado.sin_reglas),
    }


async def _push(ctx: JobContext, settings: Settings) -> tuple[dict[str, int], int, int]:
    """Fase `push`: `(details, fallidos, sin_conexion)`; vacío si el canal no tuvo nada."""
    enviado = await notifications_service.send_pending_push(
        ctx.session_factory, ctx.today, settings=settings
    )
    cuentas = {
        "push_enviados": enviado.enviados,
        "push_fallidos": enviado.fallidos,
        "push_omitidos": enviado.omitidos,
        "push_pendientes": enviado.pendientes,
    }
    if not (any(cuentas.values()) or enviado.sin_credenciales or enviado.sin_conexion):
        return {}, 0, 0
    if enviado.sin_credenciales:
        cuentas["push_sin_credenciales"] = 1  # D6: el aviso espera; el panel lo muestra
    if enviado.sin_conexion:
        cuentas["push_sin_conexion"] = enviado.sin_conexion
    return cuentas, enviado.fallidos, enviado.sin_conexion


async def _run(ctx: JobContext, *, generate: bool) -> JobResult:
    details: dict[str, int]
    details = {}
    if generate:
        details.update(await _generate(ctx))
    settings = get_settings()
    estado = await recovery.try_load(
        ctx.session_factory, settings, create_missing=False, classes=_classes()
    )
    fallidos = 0
    sin_conexion = 0
    if estado == "ok":
        enviado = await notifications_service.send_pending(
            ctx.session_factory, ctx.today, settings=settings
        )
        fallidos = enviado.fallidos
        sin_conexion = enviado.sin_conexion
        if enviado.sin_credenciales:
            alert("mail_unconfigured")  # S5-D231: una vez por corrida, sin datos
        details.update(
            enviados=enviado.enviados,
            fallidos=enviado.fallidos,
            omitidos=enviado.omitidos,
            pendientes=enviado.pendientes,
        )
        if sin_conexion:  # como `sellado`: solo aparece cuando hubo (S9-D47)
            details["sin_conexion"] = sin_conexion
    else:
        logger.warning(
            "notify: %s, se omite el envío", SEALED_ALERT, extra={"crypto_state": estado}
        )
        details.update(enviados=0, fallidos=0, omitidos=0)
        details[SEALED_KEY] = 1
    push_details, push_fallidos, push_sin_conexion = await _push(ctx, settings)
    details.update(push_details)
    alert(
        "notify_summary",
        generados=details.get("generados", 0),
        pendientes=details.get("pendientes", 0),
        enviados=details["enviados"],
        fallidos=details["fallidos"],
        omitidos=details["omitidos"],
    )
    ok = fallidos + push_fallidos == 0 and sin_conexion + push_sin_conexion == 0
    return JobResult(ok=ok, details=details)


async def run(ctx: JobContext) -> JobResult:
    return await _run(ctx, generate=True)


async def run_send_only(ctx: JobContext) -> JobResult:
    return await _run(ctx, generate=False)
