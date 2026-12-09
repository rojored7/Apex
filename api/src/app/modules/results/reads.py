"""Lecturas de `results` (S8-B4, US-171 a US-173). Privado del módulo.

- `leaderboard` (S8-D13, Q22, L-6): los resultados vigentes y validados del WOD (con `level` en
  SQL), los nombres en UNA llamada a `members.service.names_for` (nunca un campo cifrado), el
  filtro de sexo (`f|m` excluye `NULL` y `x`; sin filtro entran todos), el orden y las posiciones
  de `leaderboard.py` sobre el conjunto filtrado y, al final, la página. Con más de
  `LEADERBOARD_MAX_ROWS` filas vigentes responde 422 `leaderboard_too_large`: un ranking nunca
  se trunca.
- `wod_results` (US-172): todos los resultados del WOD (por defecto solo vigentes), con el nombre
  del socio y de quien registró (`auth.service.user_names_for`, una llamada).
- `member_results` (US-173): los resultados vigentes del socio, del WOD más reciente al más
  antiguo (`wod_date` copiado, sin JOIN), con el título del WOD (`wods.service.titles_for`).
Todas leen sin candados ni escrituras.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date as date_type
from typing import Any
from uuid import UUID

from sqlalchemy import and_, any_, bindparam, exists, or_, select, tuple_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.pagination import Page, PageParams, paginate, to_page
from app.modules.auth import service as auth_service
from app.modules.members import service as members_service
from app.modules.members.schemas import MemberName
from app.modules.results.exceptions import LeaderboardTooLarge
from app.modules.results.leaderboard import Mark, rank_rows
from app.modules.results.models import WodResult
from app.modules.results.schemas import (
    LeaderboardRow,
    MemberResultRow,
    MemberWodResult,
    PublicRow,
    ResultMark,
    ResultStatus,
    WodResultRow,
)
from app.modules.wods import service as wods_service
from app.modules.wods.exceptions import WodNotFound

LEADERBOARD_MAX_ROWS = 1_000
MEMBER_MARKS_MAX = 2_000  # S9-B5: tope de `member_marks` (las más recientes)


async def _score_type(session: AsyncSession, wod_id: UUID) -> str:
    titulos = await wods_service.titles_for(session, [wod_id])
    if wod_id not in titulos:
        raise WodNotFound()
    return titulos[wod_id].score_type


def _to_row(position: int, mark: Mark, last_initial: str, fila: WodResult) -> LeaderboardRow:
    return LeaderboardRow(
        position=position,
        result_id=fila.id,
        member_id=fila.member_id,
        first_name=mark.first_name,
        last_initial=last_initial,
        level=fila.level,
        seconds=fila.seconds,
        rounds=fila.rounds,
        reps=fila.reps,
        load_g=fila.load_g,
        capped=fila.capped,
    )


def _marks(
    filas: list[WodResult], nombres: dict[UUID, MemberName], sex: str | None
) -> tuple[dict[UUID, WodResult], list[Mark]]:
    """Las marcas con nombre del conjunto filtrado por sexo (Q22: `f|m` excluye `NULL` y `x`)."""
    por_resultado: dict[UUID, WodResult] = {}
    marcas: list[Mark] = []
    for fila in filas:
        nombre = nombres.get(fila.member_id)
        if nombre is None or (sex is not None and nombre.sex != sex):
            continue
        por_resultado[fila.id] = fila
        marcas.append(
            Mark(
                fila.id,
                fila.member_id,
                nombre.first_name,
                nombre.last_name,
                fila.level,
                fila.seconds,
                fila.rounds,
                fila.reps,
                fila.load_g,
                fila.capped,
            )
        )
    return por_resultado, marcas


async def leaderboard(
    session: AsyncSession,
    wod_id: UUID,
    page: PageParams,
    *,
    level: str | None = None,
    sex: str | None = None,
) -> Page[LeaderboardRow]:
    score_type = await _score_type(session, wod_id)
    if score_type == "none":
        return to_page([], 0, page)
    consulta = select(WodResult).where(
        WodResult.wod_id == wod_id,
        WodResult.is_current,
        WodResult.status == "validated",
    )
    if level is not None:
        consulta = consulta.where(WodResult.level == level)
    filas = list(
        await session.scalars(consulta.order_by(WodResult.id).limit(LEADERBOARD_MAX_ROWS + 1))
    )
    if len(filas) > LEADERBOARD_MAX_ROWS:
        raise LeaderboardTooLarge()
    nombres = await members_service.names_for(session, [f.member_id for f in filas])
    por_resultado, marcas = _marks(filas, nombres, sex)
    ordenadas = rank_rows(score_type, marcas)
    pagina = ordenadas[page.offset : page.offset + page.limit]
    items = [
        _to_row(r.position, r.mark, r.mark.last_name[:1].upper(), por_resultado[r.mark.result_id])
        for r in pagina
    ]
    return to_page(items, len(ordenadas), page)


async def public_leaderboard(session: AsyncSession, wod_id: UUID, limit: int) -> list[PublicRow]:
    """Ranking «Todos» de la TV (S8-C2, S8-D34, M-4). Excluye primero las bajas y a quien no tiene
    autorización de datos vigente (`board_names`) y calcula las posiciones después. Sin `member_id`
    ni sexo en la salida; un WOD sin marca (`none`) no tiene ranking."""
    score_type = await _score_type(session, wod_id)
    if score_type == "none":
        return []
    consulta = select(WodResult).where(
        WodResult.wod_id == wod_id,
        WodResult.is_current,
        WodResult.status == "validated",
    )
    filas = list(
        await session.scalars(consulta.order_by(WodResult.id).limit(LEADERBOARD_MAX_ROWS + 1))
    )
    if len(filas) > LEADERBOARD_MAX_ROWS:
        raise LeaderboardTooLarge()
    nombres = await members_service.board_names(session, [f.member_id for f in filas])
    por_resultado, marcas = _marks(filas, nombres, None)
    ordenadas = rank_rows(score_type, marcas)[: max(limit, 0)]
    return [
        PublicRow(
            position=r.position,
            first_name=r.mark.first_name,
            last_name=r.mark.last_name,
            level=por_resultado[r.mark.result_id].level,
            seconds=r.mark.seconds,
            rounds=r.mark.rounds,
            reps=r.mark.reps,
            load_g=r.mark.load_g,
            capped=r.mark.capped,
        )
        for r in ordenadas
    ]


async def wod_results(
    session: AsyncSession,
    wod_id: UUID,
    page: PageParams,
    *,
    include_superseded: bool = False,
    status: ResultStatus | None = None,
) -> Page[WodResultRow]:
    await _score_type(session, wod_id)
    consulta = select(WodResult).where(WodResult.wod_id == wod_id)
    if not include_superseded:
        consulta = consulta.where(WodResult.is_current)
    if status is not None:
        consulta = consulta.where(WodResult.status == status)
    filas, total = await paginate(
        session, consulta.order_by(WodResult.created_at.desc(), WodResult.id), page
    )
    nombres = await members_service.names_for(session, [f.member_id for f in filas])
    quienes = await auth_service.user_names_for(session, list({f.recorded_by for f in filas}))
    items = [
        WodResultRow(
            id=f.id,
            member_id=f.member_id,
            first_name=nombres[f.member_id].first_name if f.member_id in nombres else "",
            last_name=nombres[f.member_id].last_name if f.member_id in nombres else "",
            level=f.level,
            seconds=f.seconds,
            rounds=f.rounds,
            reps=f.reps,
            load_g=f.load_g,
            capped=f.capped,
            status=f.status,
            source=f.source,
            is_current=f.is_current,
            supersedes_id=f.supersedes_id,
            session_id=f.session_id,
            recorded_by=f.recorded_by,
            recorded_by_name=quienes.get(f.recorded_by),
            reject_reason=f.reject_reason,
            scaled_movement_ids=list(f.scaled_movement_ids),
            created_at=f.created_at,
        )
        for f in filas
    ]
    return to_page(items, total, page)


def _visible_rejected(member_id: UUID) -> Any:
    """El último descarte de un WOD sin resultado vigente del mismo socio (S10-C2, M-5): lo que el
    socio ve como `rejected`. Con un vigente nuevo, el descarte anterior ya no se muestra.

    Las subconsultas repiten `member_id` como constante (V6, S10-D119): dentro del `OR` el
    planificador las vuelve un «hashed SubPlan» y, sin la constante, recorría todos los resultados
    vigentes del gimnasio; con ella lee solo los del socio."""
    otro_vigente = aliased(WodResult)
    otro_descarte = aliased(WodResult)
    return and_(
        WodResult.rejected_at.is_not(None),
        ~exists().where(
            otro_vigente.wod_id == WodResult.wod_id,
            otro_vigente.member_id == WodResult.member_id,
            otro_vigente.member_id == member_id,
            otro_vigente.is_current,
        ),
        ~exists().where(
            otro_descarte.wod_id == WodResult.wod_id,
            otro_descarte.member_id == WodResult.member_id,
            otro_descarte.member_id == member_id,
            tuple_(otro_descarte.rejected_at, otro_descarte.id)
            > tuple_(WodResult.rejected_at, WodResult.id),
        ),
    )


async def member_results(
    session: AsyncSession,
    member_id: UUID,
    page: PageParams,
    *,
    benchmark: bool | None = None,
    include_rejected: bool = False,
) -> Page[MemberResultRow]:
    """Los resultados vigentes del socio; con `include_rejected` (solo el portal) suma su último
    envío descartado por WOD, con el motivo y sin quién lo descartó."""
    await members_service.ensure_exists(session, member_id, include_deleted=True)
    visibles = or_(WodResult.is_current, _visible_rejected(member_id)) if include_rejected else None
    consulta = select(WodResult).where(
        WodResult.member_id == member_id,
        WodResult.is_current if visibles is None else visibles,
    )
    if benchmark:
        consulta = consulta.where(WodResult.benchmark_id.is_not(None))
    filas, total = await paginate(
        session,
        consulta.order_by(WodResult.wod_date.desc(), WodResult.created_at.desc(), WodResult.id),
        page,
    )
    titulos = await wods_service.titles_for(session, list({f.wod_id for f in filas}))
    items = [
        MemberResultRow(
            id=f.id,
            wod_id=f.wod_id,
            wod_date=f.wod_date,
            wod_title=titulos[f.wod_id].title if f.wod_id in titulos else "",
            score_type=titulos[f.wod_id].score_type if f.wod_id in titulos else "",
            benchmark_id=f.benchmark_id,
            is_benchmark=f.benchmark_id is not None,
            level=f.level,
            seconds=f.seconds,
            rounds=f.rounds,
            reps=f.reps,
            load_g=f.load_g,
            capped=f.capped,
            status=f.status,
            source=f.source,
            session_id=f.session_id,
            reject_reason=f.reject_reason,
            created_at=f.created_at,
        )
        for f in filas
    ]
    return to_page(items, total, page)


_MARK_COLUMNS = (
    WodResult.id,
    WodResult.member_id,
    WodResult.wod_id,
    WodResult.wod_date,
    WodResult.benchmark_id,
    WodResult.level,
    WodResult.seconds,
    WodResult.rounds,
    WodResult.reps,
    WodResult.load_g,
    WodResult.capped,
    WodResult.status,
    WodResult.is_current,
    WodResult.supersedes_id,
    WodResult.validated_by,
    WodResult.source,
)


def _to_mark(fila: Any) -> ResultMark:
    return ResultMark(
        result_id=fila.id,
        member_id=fila.member_id,
        wod_id=fila.wod_id,
        wod_date=fila.wod_date,
        benchmark_id=fila.benchmark_id,
        level=fila.level,
        seconds=fila.seconds,
        rounds=fila.rounds,
        reps=fila.reps,
        load_g=fila.load_g,
        capped=fila.capped,
        status=fila.status,
        is_current=fila.is_current,
        supersedes_id=fila.supersedes_id,
        validated_by=fila.validated_by,
        source=fila.source,
    )


async def get_mark(session: AsyncSession, result_id: UUID) -> ResultMark | None:
    """La marca de un resultado por id (S9-B3, S9-D6): UNA consulta por la clave primaria, sin
    candados ni JOIN, como dato plano (no el ORM); `None` si no existe. NO filtra por socio:
    quien la llame responde del alcance (riesgo del portal v1.0, donde un socio ve lo suyo)."""
    fila = (
        await session.execute(select(*_MARK_COLUMNS).where(WodResult.id == result_id))
    ).one_or_none()
    if fila is None:
        return None
    return _to_mark(fila)


async def result_sources(session: AsyncSession, result_ids: Collection[UUID]) -> dict[UUID, str]:
    """El origen (`desk|kiosk`) de varios resultados, en UNA consulta por lote (S9-B3, L-4): lo que
    `athletes` muestra como «Automático (tablet)». Los ids que no existen faltan. NO filtra por
    socio: el llamador responde del alcance (riesgo del portal v1.0)."""
    if not result_ids:
        return {}
    filas = await session.execute(
        select(WodResult.id, WodResult.source).where(WodResult.id.in_(set(result_ids)))
    )
    return {f.id: f.source for f in filas}


async def member_marks(
    session: AsyncSession,
    member_id: UUID,
    *,
    benchmark_id: UUID | None = None,
    wod_ids: Collection[UUID] | None = None,
    only_benchmarks: bool = False,
    only_load: bool = False,
    limit: int = MEMBER_MARKS_MAX,
) -> list[ResultMark]:
    """Las marcas VIGENTES y VALIDADAS del socio como dato plano (S9-B5, S9-D11, S9-D30).

    Contrato (lo fija el Rojo; el Verde lo implementa con UNA consulta por
    `ix_wod_results_member_date`): filtros `benchmark_id`, `wod_ids` (colección vacía da `[]`;
    `None` no filtra), `only_benchmarks` (`benchmark_id IS NOT NULL`) y `only_load`
    (`load_g IS NOT NULL`); con `limit` devuelve las `limit` MÁS RECIENTES, pero en orden
    ascendente por `wod_date`, `created_at` e `id`. Sin candados ni escrituras;
    no filtra por socio activo (un socio dado de baja también se lee).
    """
    if wod_ids is not None and not wod_ids:
        return []
    consulta = select(*_MARK_COLUMNS).where(
        WodResult.member_id == member_id,
        WodResult.is_current,
        WodResult.status == "validated",
    )
    if benchmark_id is not None:
        consulta = consulta.where(WodResult.benchmark_id == benchmark_id)
    if only_benchmarks:
        consulta = consulta.where(WodResult.benchmark_id.is_not(None))
    if only_load:
        consulta = consulta.where(WodResult.load_g.is_not(None))
    if wod_ids is not None:
        # Un solo parámetro de arreglo (S9-B5, revisión): `IN` expandía uno por id.
        ids = bindparam("wod_ids", list(set(wod_ids)), type_=ARRAY(PG_UUID(as_uuid=True)))
        consulta = consulta.where(WodResult.wod_id == any_(ids))
    filas = await session.execute(
        consulta.order_by(
            WodResult.wod_date.desc(), WodResult.created_at.desc(), WodResult.id.desc()
        ).limit(max(1, min(limit, MEMBER_MARKS_MAX)))
    )
    return [_to_mark(f) for f in reversed(filas.all())]


async def member_ids_with_marks(
    session: AsyncSession, *, after: UUID | None, limit: int
) -> list[UUID]:
    """Los socios con al menos una marca vigente y validada, por id y de a `limit` (S9-D21).

    Paginación por llave (`after` es el último id del lote anterior). Sin candados ni escrituras;
    no filtra por socio activo. La usa `derive-records`."""
    consulta = (
        select(WodResult.member_id)
        .where(WodResult.is_current, WodResult.status == "validated")
        .distinct()
        .order_by(WodResult.member_id)
        .limit(max(1, limit))
    )
    if after is not None:
        consulta = consulta.where(WodResult.member_id > after)
    return list((await session.scalars(consulta)).all())


async def member_marks_after(
    session: AsyncSession, member_id: UUID, *, after: tuple[date_type, UUID] | None, limit: int
) -> list[ResultMark]:
    """Una PÁGINA de las marcas vigentes y validadas del socio, en orden ascendente por
    `(wod_date, id)` y por llave (S9-D62 B): `after` es `(wod_date, result_id)` de la última marca
    de la página anterior. Sin tope total: quien la usa recorre todas. Sin candados."""
    consulta = select(*_MARK_COLUMNS).where(
        WodResult.member_id == member_id,
        WodResult.is_current,
        WodResult.status == "validated",
    )
    if after is not None:
        consulta = consulta.where(tuple_(WodResult.wod_date, WodResult.id) > tuple_(*after))
    filas = await session.execute(
        consulta.order_by(WodResult.wod_date, WodResult.id).limit(max(1, limit))
    )
    return [_to_mark(f) for f in filas.all()]


async def member_result_for_wod(
    session: AsyncSession, member_id: UUID, wod_id: UUID
) -> MemberWodResult | None:
    """S10-B1 (US-187, S10-D29): la marca VIGENTE del socio en el WOD, o `None`. Una sentencia,
    solo siete columnas, sin título ni nombres. No comprueba que el socio exista (lo hizo el
    portal con `OwnerDep`). Lectura: sin candados ni escrituras."""
    fila = (
        await session.execute(
            select(
                WodResult.level,
                WodResult.seconds,
                WodResult.rounds,
                WodResult.reps,
                WodResult.load_g,
                WodResult.capped,
                WodResult.status,
            )
            .where(
                WodResult.member_id == member_id,
                WodResult.wod_id == wod_id,
                WodResult.is_current,
            )
            .order_by(WodResult.created_at.desc(), WodResult.id)
            .limit(1)
        )
    ).first()
    if fila is None:
        return None
    return MemberWodResult(
        level=fila.level,
        seconds=fila.seconds,
        rounds=fila.rounds,
        reps=fila.reps,
        load_g=fila.load_g,
        capped=fila.capped,
        status=fila.status,
    )
