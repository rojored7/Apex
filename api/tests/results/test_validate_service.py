"""`results.service.validate_result` (S10-C2, US-190; S10-D32, L-7). Base real.

Un `pending` vigente pasa a `validated` con quien valida como `validated_by`; emite
`WodResultValidated` UNA vez (el handler de `athletes` deriva el RM con el validador como actor);
un fallo de `athletes` no revierte la validación; repetir da 409; un coach cuyo `member_id` es el
del resultado recibe 403. El bloque `apex_api` de abajo corre con los grants reales.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.errors import DomainError
from app.modules.athletes import derive
from app.modules.results import service
from app.modules.results.events import WodResultRecorded, WodResultValidated
from app.modules.results.exceptions import ResultNotFound, ResultNotPending
from tests.athletes._apoyo_derivar import escena_carga, records_de
from tests.conftest import CapturarEventos
from tests.results._apoyo import Escena, escena, registrar
from tests.results._apoyo_validar import enviar_pendiente

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def _validar(
    session: AsyncSession, e: Escena, result_id: UUID, *, member: UUID | None = None
) -> Any:
    with actor_scope(e.coach):
        return await service.validate_result(session, result_id, by=e.coach, by_member_id=member)


async def _fila(session: AsyncSession, result_id: UUID) -> dict[str, Any]:
    consulta = text("SELECT * FROM results.wod_results WHERE id = :i")
    return dict((await session.execute(consulta, {"i": result_id})).mappings().one())


async def test_validar_deja_el_resultado_validated_con_el_validador(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)

    salida = await _validar(session, e, pendiente.id)

    assert (salida.status, salida.is_current, salida.source) == ("validated", True, "portal")
    assert salida.validated_by == e.coach and salida.validated_at is not None
    fila = await _fila(session, pendiente.id)
    assert fila["status"] == "validated" and fila["validated_by"] == e.coach
    assert fila["recorded_by"] != e.coach  # quien lo envió sigue siendo el socio


async def test_emite_validated_una_sola_vez_y_nada_mas(
    session: AsyncSession, capturar_eventos: CapturarEventos
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    emitidos = capturar_eventos(WodResultValidated, WodResultRecorded)

    await _validar(session, e, pendiente.id)

    assert [type(x) for x in emitidos] == [WodResultValidated]
    assert emitidos[0].result_id == pendiente.id and emitidos[0].member_id == e.socio_id


async def test_validar_deriva_el_rm_con_el_validador_como_actor(session: AsyncSession) -> None:
    e = await escena_carga(session)
    pendiente = await enviar_pendiente(session, e, seconds=None, load_g=100_000)
    assert await records_de(session, e.socio_id) == []  # un pending no deriva

    await _validar(session, e, pendiente.id)

    (rm,) = await records_de(session, e.socio_id)
    assert (rm["kind"], rm["value_g"], rm["source"]) == ("rm", 100_000, "derived")
    assert rm["created_by"] == e.coach and rm["result_id"] == pendiente.id


async def test_un_fallo_forzado_en_athletes_no_revierte_la_validacion(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = await escena_carga(session)
    pendiente = await enviar_pendiente(session, e, seconds=None, load_g=100_000)

    def _fallo(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("fallo forzado dentro del savepoint")

    monkeypatch.setattr(
        derive, "_record_of", _fallo
    )  # S10-D8: la emisión ya va fuera del savepoint
    await _validar(session, e, pendiente.id)

    assert (await _fila(session, pendiente.id))["status"] == "validated"
    assert await records_de(session, e.socio_id) == []


async def test_repetir_la_validacion_da_409(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    await _validar(session, e, pendiente.id)
    with pytest.raises(ResultNotPending) as info:
        await _validar(session, e, pendiente.id)
    assert info.value.status == 409


async def test_un_resultado_ya_validado_da_409(session: AsyncSession) -> None:
    e = await escena(session)
    registrado = await registrar(session, e)  # nace validated
    with pytest.raises(ResultNotPending):
        await _validar(session, e, registrado.id)


async def test_un_pending_apagado_ya_no_es_vigente_y_da_409(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    await session.execute(
        text("UPDATE results.wod_results SET is_current = false WHERE id = :i"), {"i": pendiente.id}
    )
    with pytest.raises(ResultNotPending):
        await _validar(session, e, pendiente.id)


async def test_un_resultado_inexistente_da_404(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    with pytest.raises(ResultNotFound):
        await _validar(session, e, uuid4())


async def test_un_coach_con_el_mismo_member_id_recibe_403_y_nada_cambia(
    session: AsyncSession,
) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    with pytest.raises(DomainError) as info:
        await _validar(session, e, pendiente.id, member=e.socio_id)
    assert (info.value.status, info.value.code) == (403, "forbidden")
    assert (await _fila(session, pendiente.id))["status"] == "pending"


async def test_otro_member_id_no_estorba(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    salida = await _validar(session, e, pendiente.id, member=uuid4())
    assert salida.status == "validated"


async def test_la_auditoria_deja_el_update_de_status(session: AsyncSession) -> None:
    e = await escena(session, con_clase=False)
    pendiente = await enviar_pendiente(session, e)
    await _validar(session, e, pendiente.id)
    filas = await session.execute(
        text(
            "SELECT action, before->>'status', after->>'status' FROM audit.audit_log "
            "WHERE table_name = 'results.wod_results' AND record_id = :i ORDER BY seq"
        ),
        {"i": pendiente.id},
    )
    assert [tuple(f) for f in filas.all()][-1] == ("update", "pending", "validated")


# Como `apex_api` (P-ROL, S10-D32): los grants por columna importan -----------------------------
from tests.migrations.conftest import RolesDb, apex_roles  # noqa: E402,F401
from tests.migrations.test_api_role_paths import _como_api  # noqa: E402
from tests.migrations.test_db_grants import propietario  # noqa: E402


def test_validar_como_apex_api_escribe_validated_by_y_repetir_da_409(
    apex_roles: RolesDb,  # noqa: F811
) -> None:
    from app.core.context import SYSTEM_USER_ID
    from app.modules.results.schemas import SubmitIn
    from tests.conftest import LIMPIAR_WOD_RESULTS, LIMPIAR_WODS
    from tests.migrations._apoyo_notificaciones import consultar

    socio, wod_id = uuid4(), uuid4()
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "  # noqa: S608
        "document_idx, phone, phone_idx, email, email_idx) "
        f"VALUES ('{socio}', '{SYSTEM_USER_ID}', 'Ana', 'Api', 'apx1.doc', 'idx-{socio}', "
        f"'apx1.fono', 'pidx-{socio}', 'apx1.correo', 'eidx-{socio}')",
        "INSERT INTO wods.wods (id, created_by, date, title, score_type) "  # noqa: S608
        f"VALUES ('{wod_id}', '{SYSTEM_USER_ID}', '2026-10-21', "
        "'Fran', 'time')",
    )

    async def trabajo(sesion: AsyncSession) -> tuple[UUID, bool]:
        enviar = SubmitIn.model_validate({"wod_id": wod_id, "level": "rx", "seconds": 300})
        creado = await service.submit_result(sesion, socio, enviar, by=SYSTEM_USER_ID)
        await service.validate_result(sesion, creado.id, by=SYSTEM_USER_ID)
        try:
            await service.validate_result(sesion, creado.id, by=SYSTEM_USER_ID)
        except ResultNotPending:
            return creado.id, True
        return creado.id, False

    try:
        rid, repetido_409 = _como_api(apex_roles, trabajo)
        (fila,) = consultar(
            apex_roles.dsn(),
            "SELECT status, validated_by FROM results.wod_results WHERE id = $1",
            rid,
        )
        assert (fila["status"], fila["validated_by"], repetido_409) == (
            "validated",
            SYSTEM_USER_ID,
            True,
        )
    finally:
        propietario(apex_roles, LIMPIAR_WOD_RESULTS, LIMPIAR_WODS)
