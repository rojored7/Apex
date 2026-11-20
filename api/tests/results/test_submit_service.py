"""`results.service.submit_result` (S10-C1, US-189, S10-D32; M-5): el envío del socio.

El resultado nace `pending` con origen `portal`, sin validación, vigente y sin clase. Un vigente
previo da 409 `result_exists`; fuera de la ventana de 0 a 7 días o con el WOD en el futuro, 422
`field = "wod_id"`; la marca se valida con `validate_score`. Emite SOLO `WodResultRecorded` (ni
`Validated` ni `Superseded`), no deriva récords y no aparece en el leaderboard, la TV ni
`member_marks`. El cuerpo no lleva `member_id`, `session_id` ni `supersedes_id`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.pagination import PageParams
from app.modules.athletes.models import PersonalRecord
from app.modules.members.exceptions import MemberNotFound
from app.modules.results import service
from app.modules.results.events import (
    WodResultRecorded,
    WodResultSuperseded,
    WodResultValidated,
    WodResultVoided,
)
from app.modules.results.exceptions import (
    ResultExists,
    ResultValidationError,
    WodNotScored,
)
from app.modules.results.models import WodResult
from app.modules.results.schemas import ResultOut, SubmitIn
from app.modules.wods.exceptions import WodNotFound
from tests.conftest import CapturarEventos
from tests.factories.users import make_user
from tests.results._apoyo import Escena, escena, registrar

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def _enviar(
    session: AsyncSession, e: Escena, *, by: UUID | None = None, **cambios: Any
) -> ResultOut:
    usuario = by or (await make_user(session, role="member", member_id=e.socio_id)).id
    cuerpo: dict[str, Any] = {"wod_id": e.wod_id, "level": "rx", "seconds": 300}
    cuerpo.update(cambios)
    with actor_scope(usuario):
        return await service.submit_result(
            session, e.socio_id, SubmitIn.model_validate(cuerpo), by=usuario
        )


async def test_el_envio_nace_pending_con_origen_portal_y_sin_validacion(
    session: AsyncSession,
) -> None:
    e = await escena(session, con_clase=False)
    usuario = (await make_user(session, role="member", member_id=e.socio_id)).id

    salida = await _enviar(session, e, by=usuario)

    assert (salida.status, salida.source, salida.is_current) == ("pending", "portal", True)
    assert salida.validated_by is None and salida.validated_at is None
    assert salida.recorded_by == usuario and salida.member_id == e.socio_id
    assert salida.session_id is None and salida.supersedes_id is None
    assert (salida.voided_by, salida.void_reason) == (None, None)
    fila = await session.get(WodResult, salida.id)
    assert fila is not None and (fila.status, fila.source) == ("pending", "portal")
    assert fila.seconds == 300 and fila.wod_date.isoformat() == "2026-10-21"


async def test_con_un_vigente_responde_409_sea_del_portal_o_de_la_tablet(
    session: AsyncSession,
) -> None:
    del_portal = await escena(session, con_clase=False)
    primero = await _enviar(session, del_portal)
    with pytest.raises(ResultExists) as dos_veces:
        await _enviar(session, del_portal, by=primero.recorded_by, seconds=250)
    assert dos_veces.value.status == 409

    de_la_tablet = await escena(session, con_clase=False, fecha="2026-10-20")
    await registrar(session, de_la_tablet, seconds=280)
    with pytest.raises(ResultExists):
        await _enviar(session, de_la_tablet)


async def test_el_409_no_revela_el_id_del_vigente(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    previo = await _enviar(session, e)
    with pytest.raises(ResultExists) as error:
        await _enviar(session, e, by=previo.recorded_by, seconds=250)
    assert str(previo.id) not in repr(vars(error.value)) + str(error.value)


@pytest.mark.parametrize(
    "fecha,acepta",
    [
        ("2026-10-21", True),  # hoy
        ("2026-10-14", True),  # 7 días
        ("2026-10-13", False),  # 8 días
        ("2026-10-22", False),  # mañana
    ],
)
async def test_la_ventana_de_envio_es_de_cero_a_siete_dias(
    session: AsyncSession, fecha: str, acepta: bool
) -> None:
    e = await escena(session, con_clase=False, fecha=fecha)
    if acepta:
        assert (await _enviar(session, e)).status == "pending"
        return
    with pytest.raises(ResultValidationError) as error:
        await _enviar(session, e)
    assert (error.value.status, error.value.field) == (422, "wod_id")
    assert await session.scalar(select(func.count()).select_from(WodResult)) == 0


@pytest.mark.parametrize(
    "tipo,cuerpo,campo",
    [
        ("time", {"seconds": None}, "seconds"),
        ("time", {"seconds": 300, "reps": 5}, "reps"),
        ("rounds_reps", {"seconds": None, "rounds": 5}, "reps"),
        ("reps", {"seconds": None}, "reps"),
        ("load", {"seconds": None, "load_g": None}, "load_g"),
    ],
)
async def test_la_marca_se_valida_segun_el_tipo_del_wod(
    session: AsyncSession, tipo: str, cuerpo: dict[str, Any], campo: str
) -> None:
    e = await escena(session, con_clase=False, score_type=tipo, time_cap_s=None)
    with pytest.raises(ResultValidationError) as error:
        await _enviar(session, e, **cuerpo)
    assert error.value.field == campo


async def test_un_corte_por_time_cap_se_acepta(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False, time_cap_s=600)
    salida = await _enviar(session, e, seconds=None, capped=True, reps=40)
    assert (salida.capped, salida.seconds, salida.reps) == (True, 600, 40)


async def test_un_wod_sin_puntaje_no_admite_envios(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False, score_type="none", time_cap_s=None)
    with pytest.raises(WodNotScored):
        await _enviar(session, e, seconds=None)


async def test_un_wod_o_un_socio_inexistentes_dan_404(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    with pytest.raises(WodNotFound):
        await _enviar(session, e, wod_id=uuid4())
    fantasma = Escena(e.coach, e.socio, uuid4(), e.wod_id, e.movimientos, None)
    with pytest.raises(MemberNotFound):
        await _enviar(session, fantasma, by=uuid4())


def test_el_cuerpo_no_acepta_socio_clase_ni_correccion() -> None:
    base = {"wod_id": uuid4(), "level": "rx", "seconds": 300}
    SubmitIn.model_validate(base)
    for extra in ("member_id", "session_id", "supersedes_id", "status", "source", "recorded_by"):
        with pytest.raises(ValidationError):
            SubmitIn.model_validate({**base, extra: str(uuid4())})


async def test_emite_solo_wod_result_recorded(
    session: AsyncSession, capturar_eventos: CapturarEventos
) -> None:
    e = await escena(session, con_clase=False)
    recibidos = capturar_eventos(
        WodResultRecorded, WodResultValidated, WodResultSuperseded, WodResultVoided
    )

    salida = await _enviar(session, e)

    assert [type(ev) for ev in recibidos] == [WodResultRecorded]
    assert recibidos[0].result_id == salida.id and recibidos[0].member_id == e.socio_id


async def test_no_deriva_records(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False, score_type="load", time_cap_s=None)

    await _enviar(session, e, seconds=None, load_g=90_000)

    total = await session.scalar(
        select(func.count())
        .select_from(PersonalRecord)
        .where(PersonalRecord.member_id == e.socio_id)
    )
    assert total == 0


async def test_un_pending_no_aparece_en_leaderboard_tv_ni_marcas(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    enviado = await _enviar(session, e)

    tablero = await service.leaderboard(session, e.wod_id, PageParams(limit=50, offset=0))
    publico = await service.public_leaderboard(session, e.wod_id, 50)
    marcas = await service.member_marks(session, e.socio_id)
    propia = await service.member_result_for_wod(session, e.socio_id, e.wod_id)

    assert tablero.total == 0 and tablero.items == []
    assert publico == []
    assert marcas == []
    # El propio socio sí ve su envío, marcado como pendiente (US-187, S10-B1).
    assert propia is not None and propia.status == "pending"
    assert enviado.status == "pending"


async def test_el_envio_deja_su_fila_de_auditoria_con_el_socio_como_sujeto(
    session: AsyncSession,
) -> None:
    e = await escena(session, con_clase=False)
    salida = await _enviar(session, e)
    filas = (
        await session.execute(
            text(
                "SELECT action, subject_member_id FROM audit.audit_log "
                "WHERE table_name = 'results.wod_results' AND record_id = :r"
            ),
            {"r": salida.id},
        )
    ).all()
    assert [(f.action, f.subject_member_id) for f in filas] == [("insert", e.socio_id)]
