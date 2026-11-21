"""`generate_today` ante el disparador de récord y el canal `push` (S10-D5; S10-D41). # Rojo D5

- Una regla activa de `personal_record_set` no genera avisos de vencimiento ni rompe la corrida:
  solo las reglas de vencimiento recorren las membresías.
- `settings.channels.push.enabled` entra en los canales habilitados (`_enabled_channels`).
- [DECISIÓN DE DISEÑO] Hasta `0052` (D6) el CHECK de `notifications.channel` no admite `push`: una
  regla de vencimiento con canal `push` no genera filas (ni rompe la corrida). D6 retira la guarda.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID
from app.modules.notifications import generate, service
from tests.factories.notifications import make_rule, make_template
from tests.factories.plans import make_plan
from tests.notifications._apoyo import en_peticion
from tests.notifications._apoyo_avisos import (
    HOY,
    ajustar_canales,
    avisos,
    canales,
    con_membresia,
    regla_aislada,
    socio,
)

pytestmark = pytest.mark.usefixtures("listo")


async def _generar(session: AsyncSession) -> object:
    return await en_peticion(session, SYSTEM_USER_ID, lambda: service.generate_today(session, HOY))


async def _regla_de_record(session: AsyncSession) -> None:
    plantilla = await make_template(
        session, name="Récord nuevo", body="¡{nombre}! Récord en {movimiento}: {marca}"
    )
    await make_rule(
        session,
        plantilla,
        name="Récord nuevo",
        trigger="personal_record_set",
        offset_days=0,
        channel="push",
    )


async def test_una_regla_de_record_activa_no_genera_avisos_ni_rompe_la_corrida(
    session: AsyncSession,
) -> None:
    await ajustar_canales(session, email=True, whatsapp=True, push=True)
    await _regla_de_record(session)
    plan = await make_plan(session, name="Mensual")
    lucia = await socio(session)
    await con_membresia(session, lucia, plan, HOY)  # vence hoy: la regla de record no la mira

    resultado = await _generar(session)

    assert resultado.sin_reglas is True  # type: ignore[attr-defined]
    assert await avisos(session) == []


async def test_la_regla_de_record_no_quita_a_las_de_vencimiento(session: AsyncSession) -> None:
    await ajustar_canales(session, whatsapp=True, push=True)
    await _regla_de_record(session)
    await regla_aislada(session, "membership_expiring", 0)
    plan = await make_plan(session, name="Mensual")
    lucia = await socio(session)
    await con_membresia(session, lucia, plan, HOY)

    resultado = await _generar(session)

    assert resultado.generados == 1  # type: ignore[attr-defined]
    [fila] = await avisos(session)
    assert (fila["channel"], fila["status"]) == ("whatsapp_link", "pending")


@pytest.mark.parametrize(
    ("push_encendido", "con_suscripcion", "estado", "motivo"),
    [
        (False, True, "skipped", "canal_no_configurado"),
        (True, False, "skipped", "canal_desactivado_socio"),
        (True, True, "pending", None),
    ],
    ids=["canal_apagado", "socio_sin_suscripcion", "listo"],
)
async def test_una_regla_de_vencimiento_con_canal_push_genera_su_fila_desde_0052(
    session: AsyncSession,
    push_encendido: bool,
    con_suscripcion: bool,
    estado: str,
    motivo: str | None,
) -> None:
    """S10-D6: la guarda de D5 cayó. La fila nace `push` y su estado sale del canal y del socio."""
    from tests.factories.members import make_push_subscription

    await ajustar_canales(session, whatsapp=True, push=push_encendido)
    await regla_aislada(session, "membership_expiring", 0, channel="push")
    plan = await make_plan(session, name="Mensual")
    lucia = await socio(session)
    await con_membresia(session, lucia, plan, HOY)
    if con_suscripcion:
        await make_push_subscription(session, member_id=lucia.id)
        await canales(session, lucia, push=True)

    await _generar(session)

    [fila] = await avisos(session)
    assert (fila["channel"], fila["status"], fila["skip_reason"]) == ("push", estado, motivo)
    assert fila["membership_id"] is not None and fila["record_id"] is None


@pytest.mark.parametrize("push_encendido", [False, True])
async def test_enabled_channels_incluye_push_segun_la_configuracion(
    session: AsyncSession, push_encendido: bool
) -> None:
    await ajustar_canales(session, email=True, push=push_encendido)
    habilitados = await generate._enabled_channels(session)
    assert habilitados == {"email": True, "whatsapp_link": False, "push": push_encendido}


async def test_sin_fila_de_channels_push_esta_apagado(session: AsyncSession) -> None:
    habilitados = await generate._enabled_channels(session)
    assert habilitados["push"] is False


def test_la_guarda_de_canales_cae_cuando_el_check_de_avisos_admite_push() -> None:
    """D6 (0052) amplía el CHECK de `notifications.channel`; al hacerlo debe retirar la guarda
    `GENERABLE_CHANNELS` (revisión de base de datos de S10-D5, MEDIUM)."""
    from app.modules.notifications.models import Notification

    cheques = [
        str(c.sqltext)
        for c in Notification.__table__.constraints
        if getattr(c, "name", None) and str(c.name).endswith("channel")
    ]
    assert cheques, "el CHECK de canal de los avisos debe existir"
    if any("push" in c for c in cheques):
        assert "push" in generate.GENERABLE_CHANNELS
