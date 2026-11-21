"""El job `notify` también genera y envía los avisos `push` (S10-D6; S10-D38, S10-D40). # Rojo D6

El canal de verdad (`WebPushChannel`) se sustituye por uno falso: nada sale a internet.
- genera el aviso `push` de una regla de vencimiento (se retira la guarda `GENERABLE_CHANNELS`) y
  lo envía en la misma corrida; `details` suma `push_*` (enteros) solo cuando el canal tuvo algo;
- un envío `push` fallido deja el job en error; sin credenciales VAPID el aviso espera;
- no necesita el custodio: con el keyring sellado el correo se omite (`sellado`) y el push sale;
- `run_send_only` también drena `push`; dos corridas no duplican.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.core.config import Settings
from app.core.crypto import recovery
from app.core.crypto.keyring import configure_keyring
from app.core.jobs import last_run
from app.modules.notifications import service as notifications_service
from app.worker import runner
from app.worker.jobs import JOBS, notify
from app.worker.runner import JobContext
from tests.core._cripto_apoyo import estado_de_recovery_limpio, proveedor_ctl  # noqa: F401
from tests.factories.fake_provider import ProveedorControlable, inyectar_proveedor
from tests.factories.plans import make_plan
from tests.members.conftest import bus_confirmado  # noqa: F401
from tests.notifications._apoyo_avisos import HOY, con_membresia
from tests.notifications._apoyo_envio import estado_de, todos
from tests.notifications._apoyo_push import (
    RECHAZADA,
    CanalPushFalso,
    aviso_push,
    habilitar_push,
    regla_push,
    socio_con_push,
)

Fabrica = async_sessionmaker[AsyncSession]
SPEC = next((s for s in JOBS if s.name == "notify"), None)

pytestmark = pytest.mark.usefixtures("bus_confirmado", "estado_de_recovery_limpio")


@pytest.fixture(autouse=True)
def _proveedor(monkeypatch: pytest.MonkeyPatch, proveedor_ctl: ProveedorControlable) -> None:  # noqa: F811
    inyectar_proveedor(monkeypatch, proveedor_ctl)


@pytest.fixture
def canal(monkeypatch: pytest.MonkeyPatch, settings_prueba: Settings) -> CanalPushFalso:
    falso = CanalPushFalso()
    monkeypatch.setattr(notify, "get_settings", lambda: settings_prueba)
    monkeypatch.setattr(notifications_service, "WebPushChannel", lambda _settings: falso)
    return falso


async def _correr(fabrica: Fabrica, reloj: FrozenClock) -> runner.JobOutcome:
    assert SPEC is not None
    return await runner.run_job(SPEC, clock=reloj, session_factory=fabrica)


async def _detalles(fabrica: Fabrica) -> dict[str, Any]:
    async with fabrica() as sesion:
        fila = await last_run(sesion, "notify")
    assert fila is not None
    return dict(fila.details)


async def _escenario(fabrica: Fabrica, *, suscripciones: int = 1) -> Any:
    """Push encendido, una regla `push` (vence en 3 días) y un socio con suscripción y membresía."""
    await habilitar_push(fabrica)
    await regla_push(fabrica, name="Vence en 3 días")
    miembro, subs = await socio_con_push(fabrica, suscripciones=suscripciones)
    async with fabrica() as sesion:
        plan = await make_plan(sesion)
        await con_membresia(sesion, miembro, plan, HOY + timedelta(days=3))
    return miembro, subs


async def test_genera_y_envia_el_aviso_push_del_dia(
    session_factory: Fabrica, reloj_worker: FrozenClock, canal: CanalPushFalso
) -> None:
    _, (sub,) = await _escenario(session_factory)

    salida = await _correr(session_factory, reloj_worker)

    (fila,) = await todos(session_factory)
    assert (salida.result, salida.error_type) == ("ok", None)
    assert (fila["status"], fila["attempts"], fila["channel"]) == ("sent", 1, "push")
    assert fila["membership_id"] is not None and fila["record_id"] is None
    assert [p.to for p in canal.enviados] == [sub.endpoint]
    detalles = await _detalles(session_factory)
    assert (detalles["push_enviados"], detalles["push_fallidos"], detalles["push_omitidos"]) == (
        1,
        0,
        0,
    )
    assert all(
        type(v) is int for k, v in detalles.items() if k not in {"attempts", "clock_override"}
    ), detalles


async def test_una_segunda_corrida_no_duplica_avisos_ni_envios(
    session_factory: Fabrica, reloj_worker: FrozenClock, canal: CanalPushFalso
) -> None:
    await _escenario(session_factory)
    await _correr(session_factory, reloj_worker)

    segunda = await _correr(session_factory, reloj_worker)

    assert segunda.result == "ok"
    assert len(canal.enviados) == 1 and len(await todos(session_factory)) == 1
    detalles = await _detalles(session_factory)
    assert (detalles["generados"], detalles.get("push_enviados", 0)) == (0, 0)


async def test_un_envio_push_fallido_deja_el_job_en_error_y_el_aviso_reintentable(
    session_factory: Fabrica, reloj_worker: FrozenClock, canal: CanalPushFalso
) -> None:
    _, (sub,) = await _escenario(session_factory)
    canal.por_endpoint[sub.endpoint] = RECHAZADA

    salida = await _correr(session_factory, reloj_worker)

    (fila,) = await todos(session_factory)
    assert salida.result == "error"
    assert (fila["status"], fila["last_error"], fila["attempts"]) == ("failed", "refused", 1)
    assert (await _detalles(session_factory))["push_fallidos"] == 1


async def test_sin_credenciales_vapid_el_aviso_espera_y_el_job_sigue_ok(
    session_factory: Fabrica,
    reloj_worker: FrozenClock,
    settings_prueba: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notify, "get_settings", lambda: settings_prueba)  # sin VAPID_*
    await _escenario(session_factory)

    salida = await _correr(session_factory, reloj_worker)

    (fila,) = await todos(session_factory)
    assert salida.result == "ok"
    assert (fila["status"], fila["attempts"]) == ("pending", 0)
    assert (await _detalles(session_factory))["push_sin_credenciales"] == 1


async def test_con_el_custodio_sellado_el_correo_se_omite_y_el_push_sale(
    session_factory: Fabrica,
    reloj_worker: FrozenClock,
    canal: CanalPushFalso,
    proveedor_ctl: ProveedorControlable,  # noqa: F811
) -> None:
    await _escenario(session_factory)
    proveedor_ctl.estado = "sealed"
    configure_keyring(None)
    recovery.reset()

    salida = await _correr(session_factory, reloj_worker)

    (fila,) = await todos(session_factory)
    assert salida.result == "ok"
    assert fila["status"] == "sent" and len(canal.enviados) == 1
    detalles = await _detalles(session_factory)
    assert detalles["sellado"] == 1 and detalles["push_enviados"] == 1


async def test_run_send_only_tambien_drena_push_sin_generar(
    session_factory: Fabrica, reloj_worker: FrozenClock, canal: CanalPushFalso
) -> None:
    miembro, _ = await socio_con_push(session_factory)
    await habilitar_push(session_factory)

    aviso = await aviso_push(session_factory, await regla_push(session_factory), miembro)
    ctx = JobContext(session_factory=session_factory, today=HOY, clock=reloj_worker)

    resultado = await notify.run_send_only(ctx)

    assert resultado.ok is True
    assert (await estado_de(session_factory, aviso.id))["status"] == "sent"
    assert "generados" not in resultado.details
    assert resultado.details["push_enviados"] == 1
