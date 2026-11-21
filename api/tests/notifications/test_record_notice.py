"""Aviso de récord nuevo (US-195; S10-D8, S10-D42, S10-P18). # Rojo D8

`notifications.records.on_personal_record_set`: con una regla activa de récord crea UN aviso
`push` con `record_id` en la MISMA transacción del récord; nace `skipped` con su motivo; la
reposición no crea; el evento dos veces no duplica; invalidar el récord cierra el aviso
`pending`; un fallo del handler deja el récord y alerta; «base ocupada» sale como error de
ocupado. Nada de esto lleva el valor del récord en un evento.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.db import DatabaseBusy
from app.modules.athletes import service as athletes_service
from app.modules.athletes.events import PersonalRecordSet
from app.modules.notifications import records
from tests.athletes._apoyo import alta_record, cuerpo_rm
from tests.athletes._apoyo_derivar import AlertasCapturadas, alertas, escena_carga, records_de
from tests.athletes._apoyo_invalidar import anular_resultado, cargar, escena_serie, wod_en
from tests.factories.members import make_push_subscription
from tests.factories.notifications import make_rule, make_template
from tests.notifications._apoyo_avisos import ANTES, HOY, ajustar_canales, canales
from tests.results._apoyo import Escena

__all__ = ["alertas"]

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

CUERPO = "{nombre}, nuevo récord en {movimiento}: {marca}."


async def _regla(session: AsyncSession, cuerpo: str = CUERPO, **cambios: Any) -> None:
    plantilla = await make_template(
        session, name="Récord nuevo", subject="Récord nuevo", body=cuerpo
    )
    await make_rule(
        session,
        plantilla,
        name="Récord",
        trigger="personal_record_set",
        offset_days=0,
        channel="push",
        **cambios,
    )


async def _autorizar(session: AsyncSession, e: Escena) -> None:
    """El socio de la escena autoriza el uso de sus datos (sin ella no se activa ningún canal)."""
    await session.execute(
        text("UPDATE members.members SET data_consent_at = :t WHERE id = :i"),
        {"t": ANTES, "i": e.socio_id},
    )


async def _listo(
    session: AsyncSession, e: Escena, *, push_global: bool = True, suscripcion: bool = True
) -> None:
    """Regla activa, `channels.push` encendido y el socio con suscripción y preferencia."""
    await _regla(session)
    await ajustar_canales(session, push=push_global)
    await _autorizar(session, e)
    if suscripcion:
        await make_push_subscription(session, member_id=e.socio_id)
        await canales(session, e.socio, push=True)


async def _avisos(session: AsyncSession) -> list[dict[str, Any]]:
    filas = await session.execute(
        text(
            "SELECT * FROM notifications.notifications WHERE record_id IS NOT NULL "
            "ORDER BY created_at, id"
        )
    )
    return [dict(f) for f in filas.mappings()]


async def test_validar_un_record_deja_un_aviso_pending_con_el_texto(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _listo(session, e)

    await cargar(session, e, e.wod_id, 100_000)

    (record,) = await records_de(session, e.socio_id)
    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["channel"], aviso["record_id"]) == (
        "pending",
        "push",
        record["id"],
    )
    assert aviso["membership_id"] is None and aviso["member_id"] == e.socio_id
    assert aviso["target_date"] == HOY and aviso["skip_reason"] is None
    assert "100 kg" in aviso["rendered_body"] and "Mov uno" in aviso["rendered_body"]


async def test_el_aviso_y_el_record_van_en_la_misma_transaccion(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _listo(session, e)

    async with session.begin_nested() as sp:
        await cargar(session, e, e.wod_id, 100_000)
        assert len(await _avisos(session)) == 1
        await sp.rollback()

    assert await records_de(session, e.socio_id) == []
    assert await _avisos(session) == []


async def test_el_evento_dos_veces_no_duplica(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _listo(session, e)
    await cargar(session, e, e.wod_id, 100_000)
    (record,) = await records_de(session, e.socio_id)
    evento = PersonalRecordSet(
        record_id=record["id"],
        member_id=e.socio_id,
        kind="rm",
        movement_id=record["movement_id"],
        benchmark_id=None,
        source="derived",
        achieved_on=record["achieved_on"],
    )

    await records.on_personal_record_set(evento, session)
    await records.on_personal_record_set(evento, session)

    assert len(await _avisos(session)) == 1


async def test_sin_regla_activa_no_crea(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await ajustar_canales(session, push=True)
    await cargar(session, e, e.wod_id, 100_000)
    assert await _avisos(session) == []

    await _regla(session, is_active=False)
    await cargar(session, e, await wod_en(session, e, "2026-10-13", "B"), 120_000)
    assert await _avisos(session) == []


@pytest.mark.parametrize(
    ("ajuste", "motivo"),
    [
        ({"push_global": False}, "canal_no_configurado"),
        ({"suscripcion": False}, "sin_suscripcion"),
    ],
)
async def test_nace_skipped_con_su_motivo(
    session: AsyncSession, ajuste: dict[str, bool], motivo: str
) -> None:
    e = await escena_carga(session)
    await _listo(session, e, **ajuste)

    await cargar(session, e, e.wod_id, 100_000)

    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["skip_reason"]) == ("skipped", motivo)


async def test_sin_autorizacion_de_datos_nace_skipped(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _listo(session, e)
    await session.execute(
        text("UPDATE members.members SET data_consent_at = NULL WHERE id = :i"), {"i": e.socio_id}
    )

    await cargar(session, e, e.wod_id, 100_000)

    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["skip_reason"]) == ("skipped", "sin_consentimiento")


async def test_preferencia_apagada_con_suscripcion_nace_skipped(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _listo(session, e)
    await canales(session, e.socio, push=False)

    await cargar(session, e, e.wod_id, 100_000)

    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["skip_reason"]) == ("skipped", "canal_desactivado_socio")


async def test_una_plantilla_invalida_nace_skipped(session: AsyncSession) -> None:
    e = await escena_carga(session)
    await _regla(session, cuerpo="{nombre} {vence}")  # `vence` no vale para récords
    await ajustar_canales(session, push=True)
    await _autorizar(session, e)
    await make_push_subscription(session, member_id=e.socio_id)
    await canales(session, e.socio, push=True)

    await cargar(session, e, e.wod_id, 100_000)

    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["skip_reason"]) == ("skipped", "plantilla_invalida")


async def test_el_manual_avisa_la_reposicion_no_y_invalidar_cierra_el_aviso(
    session: AsyncSession,
) -> None:
    e = await escena_serie(session, "2026-10-12")
    await _listo(session, e)
    manual = await alta_record(
        session, e.coach, e.socio_id, cuerpo_rm(e.movimientos[0], value_g=100_000)
    )
    await cargar(session, e, e.wod_id, 60_000)
    (uno,) = await _avisos(session)
    assert (uno["status"], uno["record_id"]) == ("pending", manual.id)

    with actor_scope(e.coach):
        await athletes_service.invalidate_manual_record(
            session, e.socio_id, manual.id, by=e.coach, role="admin"
        )

    (cerrado,) = await _avisos(session)  # la reposición del 60 NO creó otro aviso
    assert (cerrado["status"], cerrado["skip_reason"]) == ("skipped", "record_invalidado")


async def test_anular_el_resultado_cierra_el_aviso_pending_y_no_toca_uno_sent(
    session: AsyncSession,
) -> None:
    e = await escena_serie(session, "2026-10-12")
    await _listo(session, e)
    r = await cargar(session, e, e.wod_id, 100_000)
    await anular_resultado(session, e.coach, r.id)
    (aviso,) = await _avisos(session)
    assert (aviso["status"], aviso["skip_reason"]) == ("skipped", "record_invalidado")

    r2 = await cargar(session, e, await wod_en(session, e, "2026-10-13", "B"), 110_000)
    await session.execute(
        text(
            "UPDATE notifications.notifications SET status = 'sent', sent_at = now(), "
            "skip_reason = NULL WHERE status = 'pending' AND record_id IS NOT NULL"
        )
    )
    await anular_resultado(session, e.coach, r2.id)
    assert sorted(a["status"] for a in await _avisos(session)) == ["sent", "skipped"]


async def test_un_fallo_del_handler_deja_el_record_y_la_validacion_y_alerta(
    session: AsyncSession, alertas: AlertasCapturadas, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = await escena_carga(session)
    await _listo(session, e)

    async def _roto(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("fallo forzado")

    monkeypatch.setattr(records.athletes_service, "record_notice", _roto)

    resultado = await cargar(session, e, e.wod_id, 100_000)

    assert [f["result_id"] for f in await records_de(session, e.socio_id)] == [resultado.id]
    assert await _avisos(session) == []
    assert alertas.de("notifications_record_skipped") == [{"error_type": "RuntimeError"}]


async def test_base_ocupada_sale_como_ocupado(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = await escena_carga(session)
    await _listo(session, e)

    async def _ocupada(*_a: Any, **_k: Any) -> Any:
        raise DatabaseBusy()

    monkeypatch.setattr(records.athletes_service, "record_notice", _ocupada)

    with pytest.raises(DatabaseBusy):
        await cargar(session, e, e.wod_id, 100_000)


def test_el_evento_no_lleva_el_valor() -> None:
    campos = {f.name for f in dataclasses.fields(PersonalRecordSet)}
    assert not campos & {"value", "value_g", "mark", "name"}
    assert "restored" in campos
