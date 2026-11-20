"""`results.service.reject_result` (S10-C2, US-190; S10-D34, M-5). Base real.

El descarte apaga un `pending` vigente del portal SIN sucesor, con un motivo de lista cerrada.
El socio puede enviar otro. El motivo no viaja en eventos ni en logs.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.results import service
from app.modules.results.events import (
    WodResultRecorded,
    WodResultSuperseded,
    WodResultValidated,
    WodResultVoided,
)
from app.modules.results.exceptions import ResultNotFound, ResultNotRejectable
from app.modules.results.schemas import RejectIn
from tests.conftest import CapturarEventos
from tests.results._apoyo import Escena, escena, registrar
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")

MOTIVOS = ("marca_incorrecta", "no_asistio", "duplicado", "otro")


async def _descartar(
    session: AsyncSession, e: Escena, result_id: UUID, motivo: str = "duplicado"
) -> Any:
    with actor_scope(e.coach):
        return await service.reject_result(
            session, result_id, RejectIn.model_validate({"reason": motivo}), by=e.coach
        )


async def _fila(session: AsyncSession, result_id: UUID) -> dict[str, Any]:
    consulta = text("SELECT * FROM results.wod_results WHERE id = :i")
    return dict((await session.execute(consulta, {"i": result_id})).mappings().one())


@pytest.mark.parametrize("motivo", MOTIVOS)
async def test_cada_motivo_de_la_lista_descarta_el_envio(
    session: AsyncSession, motivo: str
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)

    salida = await _descartar(session, e, pendiente.id, motivo)

    assert (salida.status, salida.is_current) == ("pending", False)
    assert (salida.reject_reason, salida.rejected_by) == (motivo, e.coach)
    assert salida.rejected_at is not None
    fila = await _fila(session, pendiente.id)
    assert fila["reject_reason"] == motivo and fila["validated_by"] is None
    sucesores = await session.scalar(
        text("SELECT count(*) FROM results.wod_results WHERE supersedes_id = :i"),
        {"i": pendiente.id},
    )
    assert sucesores == 0


@pytest.mark.parametrize("texto", ["porque no me gusta", "", "Duplicado", "marca_incorrecta "])
def test_el_texto_libre_se_rechaza_en_el_esquema(texto: str) -> None:
    with pytest.raises(ValidationError):
        RejectIn.model_validate({"reason": texto})


def test_el_esquema_no_acepta_campos_extra() -> None:
    with pytest.raises(ValidationError):
        RejectIn.model_validate({"reason": "otro", "nota": "x"})


async def test_el_socio_puede_enviar_otro_tras_el_descarte(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    primero = await enviar_pendiente(session, e)
    await _descartar(session, e, primero.id)

    segundo = await enviar_pendiente(session, e, seconds=280)

    assert segundo.is_current and segundo.status == "pending" and segundo.id != primero.id


@pytest.mark.parametrize("origen", ["desk", "kiosk"])
async def test_un_resultado_que_no_es_del_portal_da_409(session: AsyncSession, origen: str) -> None:
    e = await escena(session)
    registrado = await registrar(session, e, source=origen)  # validated
    with pytest.raises(ResultNotRejectable) as info:
        await _descartar(session, e, registrado.id)
    assert info.value.status == 409


async def test_un_validado_del_portal_da_409(session: AsyncSession) -> None:
    from app.modules.results.schemas import ResultOut  # noqa: F401

    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    with actor_scope(e.coach):
        await service.validate_result(session, pendiente.id, by=e.coach)
    with pytest.raises(ResultNotRejectable):
        await _descartar(session, e, pendiente.id)


async def test_descartar_dos_veces_da_409(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    await _descartar(session, e, pendiente.id)
    with pytest.raises(ResultNotRejectable):
        await _descartar(session, e, pendiente.id, "otro")
    assert (await _fila(session, pendiente.id))["reject_reason"] == "duplicado"


async def test_un_resultado_inexistente_da_404(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    with pytest.raises(ResultNotFound):
        await _descartar(session, e, uuid4())


async def test_no_emite_eventos_de_resultado(
    session: AsyncSession, capturar_eventos: CapturarEventos
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    emitidos = capturar_eventos(
        WodResultRecorded, WodResultValidated, WodResultVoided, WodResultSuperseded
    )

    await _descartar(session, e, pendiente.id, "marca_incorrecta")

    assert emitidos == []


async def test_el_motivo_no_esta_en_los_logs(
    session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    with caplog.at_level(logging.DEBUG):
        await _descartar(session, e, pendiente.id, "marca_incorrecta")
    registros = " ".join(
        f"{r.getMessage()} {sorted(r.__dict__.items(), key=str)}" for r in caplog.records
    )
    assert "marca_incorrecta" not in registros


async def test_la_auditoria_deja_quien_y_el_motivo(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    await _descartar(session, e, pendiente.id, "no_asistio")
    filas = await session.execute(
        text(
            "SELECT action, after->>'reject_reason', after->>'rejected_by' FROM audit.audit_log "
            "WHERE table_name = 'results.wod_results' AND record_id = :i ORDER BY seq"
        ),
        {"i": pendiente.id},
    )
    ultima = [tuple(f) for f in filas.all()][-1]
    assert ultima == ("update", "no_asistio", str(e.coach))


async def test_un_coach_con_el_mismo_member_id_no_descarta_su_propio_envio(
    session: AsyncSession,
) -> None:
    from app.core.errors import DomainError

    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    with actor_scope(e.coach), pytest.raises(DomainError) as info:
        await service.reject_result(
            session,
            pendiente.id,
            RejectIn.model_validate({"reason": "otro"}),
            by=e.coach,
            by_member_id=e.socio_id,
        )
    assert (info.value.status, info.value.code) == (403, "forbidden")
    assert (await _fila(session, pendiente.id))["reject_reason"] is None
