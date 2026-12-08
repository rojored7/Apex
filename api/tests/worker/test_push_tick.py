"""Tic del envío push del worker (S10-D7; S10-D4, S10-D40). Rojo D7.

`PushTick(session_factory, gate, ...)` es lo que corre `CycleTasks.push_tick` cada 30 s:
- apagado no envía; respeta el intervalo (reloj monótono inyectado); un cambio de la puerta rige
  sin reiniciar;
- no escribe en `worker.job_runs` (sin `claim_run`);
- con el candado de pasada `pg_try_advisory_xact_lock(4_270_011, 0)` tomado sale sin enviar;
- tres pasadas seguidas con error dan UNA alerta `push_send_failing` por racha;
- `CycleTasks.push_tick` lanza la pasada blindada y `wait_running` (la parada) la espera.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import SYSTEM_USER_ID, current_actor
from app.modules.notifications.schemas import SendResult
from app.modules.settings.service import PushSchedule
from app.worker import runtime
from app.worker.push import PUSH_PASS_LOCK_KEY, PushTick
from app.worker.schedule import PUSH_TICK_S
from tests.core._cripto_apoyo import GrabadoraDeAlertas, alertas

__all__ = ["alertas"]

Fabrica = async_sessionmaker[AsyncSession]
VACIO = SendResult(enviados=0, fallidos=0, omitidos=0, pendientes=0)
TIENE_ALGO = SendResult(enviados=2, fallidos=0, omitidos=1, pendientes=0)


@dataclass
class Reloj:
    """Reloj monótono falso: `avanzar` lo mueve, `__call__` lo lee."""

    ahora: float = 1_000.0

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


@dataclass
class Puerta:
    """La puerta de `settings`: el test cambia `valor` como lo haría el operador por consola."""

    valor: PushSchedule = field(default_factory=lambda: PushSchedule(enabled=True, interval_s=300))
    lecturas: int = 0

    async def __call__(self) -> PushSchedule:
        self.lecturas += 1
        return self.valor


@dataclass
class Envio:
    """El `send_pending_push` falso: anota lo que vio y devuelve/lanza lo que se le diga."""

    resultado: SendResult | Exception = VACIO
    llamadas: list[tuple[date, UUID | None]] = field(default_factory=list)

    async def __call__(
        self, session_factory: Fabrica, today: date, *, settings: object | None = None
    ) -> SendResult:
        self.llamadas.append((today, current_actor.get()))
        if isinstance(self.resultado, Exception):
            raise self.resultado
        return self.resultado


def _tic(fabrica: Fabrica, puerta: Puerta, envio: Envio, reloj: Reloj, **extra: object) -> PushTick:
    return PushTick(fabrica, puerta, send=envio, monotonic=reloj, **extra)  # type: ignore[arg-type]


async def _filas_de_job_runs(fabrica: Fabrica) -> int:
    async with fabrica() as sesion:
        return int(await sesion.scalar(text("SELECT count(*) FROM worker.job_runs")) or 0)


# Apagado e intervalo ----------------------------------------------------------------------------


@pytest.mark.usefixtures("reloj_worker")
async def test_apagado_no_envia(session_factory: Fabrica) -> None:
    envio = Envio()
    tic = _tic(session_factory, Puerta(PushSchedule(False, 300)), envio, Reloj())

    assert await tic() == "disabled"
    assert envio.llamadas == []


@pytest.mark.usefixtures("reloj_worker")
async def test_el_primer_tic_envia_con_el_actor_del_sistema_y_el_hoy_de_bogota(
    session_factory: Fabrica,
) -> None:
    envio = Envio()
    tic = _tic(session_factory, Puerta(), envio, Reloj())

    assert await tic() == "sent"
    assert envio.llamadas == [(date(2026, 10, 21), SYSTEM_USER_ID)]


@pytest.mark.usefixtures("reloj_worker")
async def test_respeta_el_intervalo_entre_pasadas(session_factory: Fabrica) -> None:
    reloj, envio = Reloj(), Envio()
    tic = _tic(session_factory, Puerta(PushSchedule(True, 300)), envio, reloj)
    assert await tic() == "sent"

    for _ in range(9):  # 9 tics de 30 s = 270 s < 300 s
        reloj.avanzar(PUSH_TICK_S)
        assert await tic() == "waiting"
    assert len(envio.llamadas) == 1

    reloj.avanzar(PUSH_TICK_S)  # 300 s
    assert await tic() == "sent"
    assert len(envio.llamadas) == 2


@pytest.mark.usefixtures("reloj_worker")
async def test_un_cambio_de_intervalo_rige_sin_reiniciar(session_factory: Fabrica) -> None:
    reloj, envio, puerta = Reloj(), Envio(), Puerta(PushSchedule(True, 3_600))
    tic = _tic(session_factory, puerta, envio, reloj)
    await tic()
    reloj.avanzar(120)
    assert await tic() == "waiting"

    puerta.valor = PushSchedule(True, 60)  # el operador lo baja por consola; el MISMO tic

    assert await tic() == "sent"
    assert len(envio.llamadas) == 2


@pytest.mark.usefixtures("reloj_worker")
async def test_apagar_y_encender_envia_en_el_primer_tic_que_toque(session_factory: Fabrica) -> None:
    reloj, envio, puerta = Reloj(), Envio(), Puerta()
    await _tic(session_factory, puerta, envio, reloj)()
    puerta.valor = PushSchedule(False, 300)
    reloj.avanzar(1_000)
    tic = _tic(session_factory, puerta, envio, reloj)
    assert await tic() == "disabled"

    puerta.valor = PushSchedule(True, 300)
    assert await tic() == "sent"


# Sin job_runs ni reclamo ------------------------------------------------------------------------


@pytest.mark.usefixtures("reloj_worker")
async def test_no_escribe_en_job_runs(session_factory: Fabrica) -> None:
    reloj, envio = Reloj(), Envio(TIENE_ALGO)
    tic = _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)

    for _ in range(3):
        await tic()
        reloj.avanzar(60)

    assert len(envio.llamadas) == 3
    assert await _filas_de_job_runs(session_factory) == 0


# Candado de pasada ------------------------------------------------------------------------------


def test_la_clave_del_candado_es_4_270_011() -> None:
    assert PUSH_PASS_LOCK_KEY == 4_270_011


@pytest.mark.usefixtures("reloj_worker")
async def test_con_el_candado_de_pasada_tomado_sale_sin_enviar(session_factory: Fabrica) -> None:
    envio, reloj = Envio(), Reloj()
    tic = _tic(session_factory, Puerta(), envio, reloj)

    async with session_factory() as otro:  # otro proceso (otro worker o `tools notify`)
        assert await otro.scalar(select(func.pg_try_advisory_xact_lock(PUSH_PASS_LOCK_KEY, 0)))
        assert await tic() == "busy"
        assert envio.llamadas == []
        await otro.rollback()

    assert await tic() == "sent"  # soltado: la siguiente pasada sí envía
    assert len(envio.llamadas) == 1


@pytest.mark.usefixtures("reloj_worker")
async def test_el_candado_se_suelta_al_terminar_la_pasada(session_factory: Fabrica) -> None:
    reloj, envio = Reloj(), Envio()
    await _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)()

    async with session_factory() as otro:
        assert await otro.scalar(select(func.pg_try_advisory_xact_lock(PUSH_PASS_LOCK_KEY, 0)))
        await otro.rollback()


@pytest.mark.usefixtures("reloj_worker")
async def test_el_candado_se_suelta_aunque_el_envio_falle(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    envio = Envio(RuntimeError("boom"))
    await _tic(session_factory, Puerta(), envio, Reloj())()

    async with session_factory() as otro:
        assert await otro.scalar(select(func.pg_try_advisory_xact_lock(PUSH_PASS_LOCK_KEY, 0)))
        await otro.rollback()


# Fallos y alerta --------------------------------------------------------------------------------


@pytest.mark.usefixtures("reloj_worker")
async def test_tres_fallos_seguidos_dan_una_alerta_sin_datos(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    reloj = Reloj()
    envio = Envio(RuntimeError("endpoint https://push.example/secreto"))
    tic = _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)

    resultados = []
    for _ in range(5):
        resultados.append(await tic())
        reloj.avanzar(60)

    assert resultados == ["failed"] * 5
    assert alertas.codigos == ["push_send_failing"]  # una por racha, a la tercera
    assert alertas.enviadas[0][1] == {"error_type": "RuntimeError"}
    assert "secreto" not in repr(alertas.enviadas)


@pytest.mark.usefixtures("reloj_worker")
async def test_dos_fallos_no_alertan_y_un_exito_corta_la_racha(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    reloj = Reloj()
    envio = Envio(RuntimeError("x"))
    tic = _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)
    for _ in range(2):
        await tic()
        reloj.avanzar(60)
    envio.resultado = TIENE_ALGO
    assert await tic() == "sent"
    reloj.avanzar(60)
    envio.resultado = RuntimeError("x")
    for _ in range(2):
        await tic()
        reloj.avanzar(60)
    assert alertas.codigos == []  # 2 + éxito + 2: ninguna racha llegó a tres

    await tic()  # tercer fallo seguido de la segunda racha
    assert alertas.codigos == ["push_send_failing"]
    reloj.avanzar(60)
    envio.resultado = TIENE_ALGO
    await tic()
    reloj.avanzar(60)
    envio.resultado = RuntimeError("x")
    for _ in range(3):  # racha nueva: vuelve a alertar
        await tic()
        reloj.avanzar(60)
    assert alertas.codigos == ["push_send_failing", "push_send_failing"]


@pytest.mark.usefixtures("reloj_worker")
async def test_apagar_el_push_corta_la_racha_de_fallos(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    """PY-L1 (V7): dos fallos, apagado y encendido, un fallo: NO es una racha de tres."""
    reloj = Reloj()
    envio = Envio(RuntimeError("x"))
    puerta = Puerta(PushSchedule(True, 60))
    tic = _tic(session_factory, puerta, envio, reloj)
    for _ in range(2):
        assert await tic() == "failed"
        reloj.avanzar(60)
    puerta.valor = PushSchedule(False, 60)
    assert await tic() == "disabled"
    puerta.valor = PushSchedule(True, 60)
    reloj.avanzar(60)
    assert await tic() == "failed"
    assert alertas.codigos == []
    reloj.avanzar(60)
    await tic()
    reloj.avanzar(60)
    await tic()  # tres seguidos desde el reencendido: ahora si
    assert alertas.codigos == ["push_send_failing"]


@pytest.mark.usefixtures("reloj_worker")
async def test_un_envio_colgado_se_corta_por_el_tope_y_cuenta_como_fallo(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    async def colgado(sf: Fabrica, today: date, *, settings: object | None = None) -> SendResult:
        await asyncio.sleep(3_600)
        return VACIO

    tic = PushTick(
        session_factory,
        Puerta(),
        send=colgado,
        monotonic=Reloj(),
        timeout_s=0.05,  # type: ignore[arg-type]
    )

    assert await tic() == "failed"


@pytest.mark.usefixtures("reloj_worker")
async def test_sin_conexion_cuenta_como_fallo_de_la_pasada(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    reloj = Reloj()
    envio = Envio(SendResult(enviados=0, fallidos=0, omitidos=0, pendientes=1, sin_conexion=1))
    tic = _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)

    for _ in range(3):
        assert await tic() == "failed"
        reloj.avanzar(60)

    assert alertas.codigos == ["push_send_failing"]


@pytest.mark.usefixtures("reloj_worker")
async def test_un_aviso_fallido_o_sin_credenciales_no_es_un_fallo_de_la_pasada(
    session_factory: Fabrica, alertas: GrabadoraDeAlertas
) -> None:
    reloj = Reloj()
    envio = Envio(
        SendResult(enviados=0, fallidos=2, omitidos=0, pendientes=2, sin_credenciales=True)
    )
    tic = _tic(session_factory, Puerta(PushSchedule(True, 60)), envio, reloj)

    for _ in range(4):
        assert await tic() == "sent"
        reloj.avanzar(60)

    assert alertas.codigos == []


@pytest.mark.usefixtures("reloj_worker")
async def test_un_fallo_tambien_respeta_el_intervalo(session_factory: Fabrica) -> None:
    reloj, envio = Reloj(), Envio(RuntimeError("x"))
    tic = _tic(session_factory, Puerta(PushSchedule(True, 300)), envio, reloj)
    assert await tic() == "failed"
    reloj.avanzar(30)

    assert await tic() == "waiting"
    assert len(envio.llamadas) == 1


@pytest.mark.usefixtures("reloj_worker")
async def test_el_log_solo_lleva_conteos(
    session_factory: Fabrica, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.worker")
    tic = _tic(session_factory, Puerta(), Envio(TIENE_ALGO), Reloj())

    await tic()

    registros = [r for r in caplog.records if r.getMessage() == "push pass"]
    assert len(registros) == 1
    assert (registros[0].enviados, registros[0].omitidos) == (2, 1)  # type: ignore[attr-defined]


@pytest.mark.usefixtures("reloj_worker")
async def test_sin_nada_elegible_no_deja_linea_de_log(
    session_factory: Fabrica, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.worker")

    await _tic(session_factory, Puerta(), Envio(VACIO), Reloj())()

    assert [r for r in caplog.records if r.getMessage() == "push pass"] == []


# Integración con CycleTasks y el scheduler ------------------------------------------------------


@pytest.mark.usefixtures("reloj_worker")
async def test_la_parada_espera_la_pasada_en_curso(session_factory: Fabrica) -> None:
    entro, soltar = asyncio.Event(), asyncio.Event()

    async def lento(sf: Fabrica, today: date, *, settings: object | None = None) -> SendResult:
        entro.set()
        await soltar.wait()
        return TIENE_ALGO

    tic = PushTick(session_factory, Puerta(), send=lento, monotonic=Reloj())  # type: ignore[arg-type]
    ciclos = runtime.CycleTasks(session_factory, lambda: (), push=tic)

    lanzado = asyncio.create_task(ciclos.push_tick())
    await asyncio.wait_for(entro.wait(), 5)
    parada = asyncio.create_task(ciclos.wait_running())
    await asyncio.sleep(0.1)
    assert not parada.done()  # la parada espera la pasada

    soltar.set()
    await asyncio.wait_for(parada, 5)
    await asyncio.wait_for(lanzado, 5)


@pytest.mark.usefixtures("reloj_worker")
async def test_un_fallo_inesperado_del_tic_no_sube_al_scheduler(
    session_factory: Fabrica, caplog: pytest.LogCaptureFixture
) -> None:
    class Roto:
        async def __call__(self) -> str:
            raise ValueError("endpoint https://push.example/secreto")

    ciclos = runtime.CycleTasks(session_factory, lambda: (), push=Roto())  # type: ignore[arg-type]

    await ciclos.push_tick()  # no lanza

    assert "secreto" not in caplog.text


@pytest.mark.usefixtures("reloj_worker")
async def test_el_scheduler_programa_el_tic_cada_30_segundos_sin_solapes(
    session_factory: Fabrica,
) -> None:
    scheduler = runtime.build_scheduler(runtime.CycleTasks(session_factory, lambda: ()))

    trabajo = scheduler.get_job("push_tick")

    assert trabajo is not None
    assert trabajo.trigger.interval.total_seconds() == PUSH_TICK_S
    assert trabajo.max_instances == 1 and trabajo.coalesce is True
    assert {j.id for j in scheduler.get_jobs()} == {"daily_cycle", "heartbeat", "push_tick"}


@pytest.mark.usefixtures("reloj_worker")
async def test_el_arranque_exige_las_vapid_solo_con_el_push_encendido(
    session_factory: Fabrica, settings_prueba: object
) -> None:
    from app.core.config import ConfigError, Settings

    sin_llaves = settings_prueba.model_copy(  # type: ignore[attr-defined]
        update={"VAPID_PUBLIC_KEY": None, "VAPID_PRIVATE_KEY": None, "VAPID_SUBJECT": None}
    )
    assert isinstance(sin_llaves, Settings)

    await runtime.check_push_startup(sin_llaves, Puerta(PushSchedule(False, 300)))  # no lanza
    with pytest.raises(ConfigError):
        await runtime.check_push_startup(sin_llaves, Puerta(PushSchedule(True, 300)))
