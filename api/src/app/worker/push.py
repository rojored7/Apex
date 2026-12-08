"""Tic del envío push del worker (S10-D7; S10-D4, S10-D39, S10-D40).

`PushTick` es lo que `CycleTasks.push_tick` corre cada `PUSH_TICK_S` (30 s). Cada tic:

1. lee la puerta de `settings` (`push_send_gate`: caché de 30 s, así un cambio de intervalo por
   consola rige sin reiniciar, en menos de un minuto: caché más un tic); apagado: sale
   (`disabled`);
2. `should_send_push` sobre un reloj monótono en memoria decide si toca (`waiting` si no; el
   primer tic tras arrancar envía);
3. toma el candado de pasada `pg_try_advisory_xact_lock(PUSH_PASS_LOCK_KEY, 0)` en una
   transacción propia sin filas (el patrón de `_in_flight`): si otro proceso lo tiene, sale
   (`busy`) sin enviar;
4. corre `notifications.service.send_pending_push` con el actor del sistema, el "hoy" de Bogotá y
   un tope de `PUSH_PASS_TIMEOUT_S`.

SIN `claim_run` ni fila en `worker.job_runs`: el envío frecuente no reclama la fila diaria (el job
`notify` de las 07:00 sigue siendo el resumen). Tres exclusiones: este candado, el candado de aviso
en vuelo y el control optimista de `attempts` del motor de envío.

Una pasada falla si lanza, se pasa del tope o deja avisos `sin_conexion`; tres pasadas seguidas con
error dan UNA alerta `push_send_failing` por racha (solo el tipo del error). Un aviso `failed` por
sí solo, o `sin_credenciales`, no es un fallo de la pasada. Cada pasada con algo elegible deja una
línea de log con conteos; ningún log lleva endpoints, llaves ni cuerpos. El tic no carga el keyring
ni depende del sondeo del custodio (el push no descifra). Sin SQL propio: el candado usa Core.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Final, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import alert
from app.core.clock import current_clock
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.modules.notifications.schemas import SendResult
from app.modules.settings.service import PushSchedule, push_send_gate
from app.worker.schedule import should_send_push

logger = logging.getLogger("app.worker")

PUSH_PASS_LOCK_KEY: Final = 4_270_011
"""Primera de las DOS claves `int4` del candado de pasada (la segunda es 0); distinta de
`NOTIFY_LOCK_NS` (4_270_010), la del aviso en vuelo."""
PUSH_PASS_TIMEOUT_S: Final = 120.0
FAILURE_STREAK_ALERT: Final = 3
IDLE_MARGIN_S: Final = 30
ALERT_CODE: Final = "push_send_failing"

Fabrica = async_sessionmaker[AsyncSession]
Gate = Callable[[], Awaitable[PushSchedule]]


class SendPush(Protocol):
    async def __call__(
        self, session_factory: Fabrica, today: date, *, settings: Settings | None = None
    ) -> SendResult: ...


async def _default_send(
    session_factory: Fabrica, today: date, *, settings: Settings | None = None
) -> SendResult:
    from app.modules.notifications import service  # perezoso: el worker carga los services antes

    return await service.send_pending_push(session_factory, today, settings=settings)


class PushTick:
    """Un tic del envío push con su estado en memoria (último envío y racha de fallos)."""

    def __init__(
        self,
        session_factory: Fabrica,
        gate: Gate,
        *,
        settings: Settings | None = None,
        send: SendPush | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        timeout_s: float = PUSH_PASS_TIMEOUT_S,
    ) -> None:
        self._session_factory = session_factory
        self._gate = gate
        self._settings = settings
        self._send: SendPush = send if send is not None else _default_send
        self._monotonic = monotonic
        self._timeout_s = timeout_s
        self._last: float | None = None
        self._failures = 0
        self._warned_credentials = False

    async def __call__(self) -> str:
        """`disabled`, `waiting`, `busy`, `sent` (la pasada corrió) o `failed` (la pasada o su
        candado fallaron)."""
        try:
            horario = await self._gate()
            if not horario.enabled:
                self._failures = 0  # PY-L1: apagar corta la racha; la siguiente cuenta desde cero
                return "disabled"
            ahora = self._monotonic()
            if not should_send_push(ahora, self._last, horario.interval_s):
                return "waiting"
            async with self._pass_lock() as obtenido:
                if not obtenido:
                    return "busy"
                self._last = ahora  # un fallo también respeta el intervalo
                return await self._run_pass()
        except Exception as error:
            return self._failed(type(error).__name__)

    @asynccontextmanager
    async def _pass_lock(self) -> AsyncIterator[bool]:
        """Cede `True` si esta pasada obtuvo el candado. Transacción propia, sin filas; se suelta
        al terminar (o con la conexión)."""
        async with self._session_factory() as session:
            try:
                # El candado vive lo que dure la pasada: el rol del worker corta las
                # transacciones inactivas a los 60 s y lo soltaría a mitad del envío. Se alarga
                # al tope de la pasada más un margen (NO a 0): si el proceso se cuelga sin cerrar
                # la conexión, la base la corta y el candado no queda tomado para siempre.
                tope_s = int(self._timeout_s) + IDLE_MARGIN_S
                await session.execute(
                    select(
                        func.set_config("idle_in_transaction_session_timeout", f"{tope_s}s", True)
                    )
                )
                obtenido = bool(
                    await session.scalar(
                        select(func.pg_try_advisory_xact_lock(PUSH_PASS_LOCK_KEY, 0))
                    )
                )
                yield obtenido
            finally:
                try:
                    await session.rollback()
                except (SQLAlchemyError, OSError) as error:
                    logger.warning(
                        "push: no se pudo soltar el candado de pasada",
                        extra={"error_type": type(error).__name__},
                    )

    async def _run_pass(self) -> str:
        with actor_scope(SYSTEM_USER_ID):
            resultado = await asyncio.wait_for(
                self._send(
                    self._session_factory, current_clock().today_bogota(), settings=self._settings
                ),
                self._timeout_s,
            )
        if resultado.sin_conexion:
            return self._failed("sin_conexion")
        self._failures = 0
        self._log(resultado)
        return "sent"

    def _log(self, resultado: SendResult) -> None:
        if resultado.sin_credenciales and not self._warned_credentials:
            self._warned_credentials = True
            logger.warning("push: encendido sin las VAPID_*; los avisos esperan")
        if not (
            resultado.enviados or resultado.fallidos or resultado.omitidos or resultado.pendientes
        ):
            return
        logger.info(
            "push pass",
            extra={
                "enviados": resultado.enviados,
                "fallidos": resultado.fallidos,
                "omitidos": resultado.omitidos,
                "pendientes": resultado.pendientes,
            },
        )

    def _failed(self, error_type: str) -> str:
        self._failures += 1
        if self._failures in (1, FAILURE_STREAK_ALERT):  # sin spam si la base está caída
            logger.error("push pass failed", extra={"error_type": error_type})
        if self._failures == FAILURE_STREAK_ALERT:  # una vez por racha
            alert(ALERT_CODE, error_type=error_type)
        return "failed"


def build_push_tick(
    session_factory: Fabrica, settings: Settings | None = None, gate: Gate | None = None
) -> PushTick:
    """El tic de producción: la puerta de `settings` sobre `session_factory` (o `gate`)."""
    puerta = gate if gate is not None else push_send_gate(session_factory)
    return PushTick(session_factory, puerta, settings=settings)
