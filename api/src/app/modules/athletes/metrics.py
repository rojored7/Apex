"""Medidas corporales (S9-A1, US-178; S9-D3, S9-D4, S9-D15, S9-D29, S9-D32).

- `add_metric`: valida, comprueba que el socio exista y tenga autorización de datos (409
  `consent_required` ANTES de codificar y cifrar: cero filas `encrypt`, H-1) y guarda un blob
  `athlete.metric` por columna con el claro de ancho fijo de `rules.encode_metric`.
- `list_metrics`: solo las marcas `has_*`; no descifra ni audita (funciona con el custodio sellado).
- `void_metric` (S9-A3): anulación terminal con candado de fila y la regla M-3 del coach.
- `list_metrics_revealed` (S10-B4, US-191): las medidas en claro del PROPIO socio. Llama a la misma
  puerta `_decrypt_metric_field` dentro de `bus.batch` (una fila `decrypt` con `count` por
  petición) y deja UNA fila `reveal` con `{count, fields, ip}`, también con 0 (sin cuarta puerta).
- `_decrypt_metric_field`: la ÚNICA llamada de `athletes` a `types.reveal` (tercera puerta, S9-D15,
  L-2): un solo campo de la tupla de cuatro, `purpose: Literal["reveal"]` y rechazo de la fila
  anulada dentro de la puerta; un blob que no decodifica lanza `MetricDecodeError` (opaco).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.clock import current_clock
from app.core.context import get_actor
from app.core.crypto import bus, types
from app.core.crypto.secret import Secret
from app.core.errors import ForbiddenError
from app.core.locks import lock_member
from app.core.pagination import Page, PageParams, paginate, to_page
from app.modules.athletes.exceptions import (
    ConsentRequired,
    MetricAlreadyVoided,
    MetricExistsForDay,
    MetricNotFound,
    MetricValidationError,
    MetricVoided,
)
from app.modules.athletes.models import BodyMetric
from app.modules.athletes.rules import (
    ADMIN_ROLE,
    METRIC_FIELDS,
    can_void,
    decode_metric,
    encode_metric,
    validate_metric,
)
from app.modules.athletes.schemas import (
    MAX_REVEALED_PAGE,
    MetricIn,
    MetricOut,
    MetricRevealOut,
    OwnMetric,
)
from app.modules.auth import service as auth_service
from app.modules.members import service as members_service

logger = logging.getLogger("app.athletes")

REVEAL_PURPOSE: Final = "reveal"
METRICS_TABLE: Final = "athletes.body_metrics"


def _seal(field: str, value: int | str | None) -> Secret | None:
    return None if value is None else Secret.from_plain(encode_metric(field, value))


def _to_out(metric: BodyMetric, names: dict[UUID, str]) -> MetricOut:
    return MetricOut(
        id=metric.id,
        measured_on=metric.measured_on,
        has_weight=metric.weight_g is not None,
        has_height=metric.height_cm is not None,
        has_body_fat=metric.body_fat_pct is not None,
        has_notes=metric.notes is not None,
        recorded_by=metric.recorded_by,
        recorded_by_name=names.get(metric.recorded_by),
        voided_at=metric.voided_at,
        created_at=metric.created_at,
    )


async def add_metric(
    session: AsyncSession, member_id: UUID, data: MetricIn, *, by: UUID, own: bool = False
) -> MetricOut:
    """Registra una medición. 422 sin repetir el valor; 404 `member_not_found` (inexistente o
    dado de baja, S9-D14); 409 `consent_required` sin autorización de datos (S9-D29). Toma el
    candado del socio ANTES de comprobar que existe (L-A: una baja simultánea no deja una medición
    en un socio dado de baja; orden único de candados de `core/locks.py`). Con `own=True` (el propio
    socio, S10-D31, M-9) una segunda medida vigente suya del mismo día da 409
    `metric_exists_for_day`, comprobada bajo el candado; la del coach no cuenta ni tiene tope."""
    validate_metric(
        measured_on=data.measured_on,
        weight_g=data.weight_g,
        height_cm=data.height_cm,
        body_fat_pct=data.body_fat_pct,
        notes=data.notes,
        today=current_clock().today_bogota(),
    )
    await lock_member(session, member_id)
    await members_service.ensure_exists(session, member_id)
    if member_id in await members_service.consent_missing_for(session, [member_id]):
        raise ConsentRequired()
    if own and await _has_own_for_day(session, member_id, data.measured_on, by):
        raise MetricExistsForDay()
    metric = BodyMetric(
        created_by=by,
        member_id=member_id,
        measured_on=data.measured_on,
        recorded_by=by,
        weight_g=_seal("weight_g", data.weight_g),
        height_cm=_seal("height_cm", data.height_cm),
        body_fat_pct=_seal("body_fat_pct", data.body_fat_pct),
        notes=_seal("notes", data.notes),
    )
    session.add(metric)
    await session.flush()
    names = await auth_service.user_names_for(session, [by])
    return _to_out(metric, names)


async def _has_own_for_day(
    session: AsyncSession, member_id: UUID, measured_on: date, by: UUID
) -> bool:
    consulta = select(
        exists().where(
            BodyMetric.member_id == member_id,
            BodyMetric.measured_on == measured_on,
            BodyMetric.recorded_by == by,
            BodyMetric.voided_at.is_(None),
        )
    )
    return bool(await session.scalar(consulta))


async def list_metrics(
    session: AsyncSession, member_id: UUID, page: PageParams, *, include_voided: bool = False
) -> Page[MetricOut]:
    """Mediciones del socio (también dado de baja), por fecha y alta descendentes."""
    await members_service.ensure_exists(session, member_id, include_deleted=True)
    consulta = select(BodyMetric).where(BodyMetric.member_id == member_id)
    if not include_voided:
        consulta = consulta.where(BodyMetric.voided_at.is_(None))
    filas, total = await paginate(
        session,
        consulta.order_by(BodyMetric.measured_on.desc(), BodyMetric.created_at.desc()),
        page,
    )
    names = await auth_service.user_names_for(session, list({f.recorded_by for f in filas}))
    return to_page([_to_out(f, names) for f in filas], total, page)


def _decrypt_metric_field(
    metric: BodyMetric, field: str, purpose: Literal["reveal"]
) -> int | str | None:
    """Única puerta de descifrado de las medidas. `ValueError` si el campo no es UNO de los
    cuatro o el propósito no es `reveal`; `MetricVoided` si la fila está anulada (sin descifrar);
    `MetricDecodeError` si el claro no decodifica (marca ajena, largo o dígitos); `TypeError` si
    `metric` no es una `BodyMetric` (L-D: se comprueba primero)."""
    if not isinstance(metric, BodyMetric):
        raise TypeError("la puerta solo descifra mediciones")
    if not isinstance(field, str) or field not in METRIC_FIELDS:
        raise ValueError("campo de medida inválido")
    if purpose != REVEAL_PURPOSE:
        raise ValueError("purpose de medida inválido")
    if metric.voided_at is not None:
        raise MetricVoided()
    claro = types.reveal(metric, field, purpose)
    if claro is None:
        return None
    if not isinstance(claro, str):
        raise ValueError("campo de medida inválido")
    return decode_metric(field, claro)


async def list_metrics_revealed(
    session: AsyncSession, member_id: UUID, page: PageParams, *, by: UUID, ip: str
) -> Page[OwnMetric]:
    """Las medidas vigentes del socio con sus valores en claro (S10-B4, US-191; S10-D31).

    Tope propio de `MAX_REVEALED_PAGE` (422 `limit`). Descifra campo a campo por la puerta
    `_decrypt_metric_field` dentro de `bus.batch`: UNA fila `decrypt` por petición con `count`.
    Deja UNA fila `reveal` (`record_id` = el socio, `after = {count, fields, ip}`, sin valores),
    también con una página vacía (`count = 0`). Si el custodio está sellado el descifrado sube
    `CryptoUnavailable` ANTES de auditar: no hay valor ni fila. Sin evento ni `commit()`."""
    if page.limit > MAX_REVEALED_PAGE:
        raise MetricValidationError(field="limit")
    await members_service.ensure_exists(session, member_id)
    filas, total = await paginate(
        session,
        select(BodyMetric)
        .where(BodyMetric.member_id == member_id, BodyMetric.voided_at.is_(None))
        .order_by(BodyMetric.measured_on.desc(), BodyMetric.created_at.desc()),
        page,
    )
    salida, vistos, descifrados = _reveal_rows(filas)
    await audit.record(
        session,
        action="reveal",
        table_name=METRICS_TABLE,
        record_id=member_id,
        before=None,
        after={
            "count": len(salida),
            "fields": [c for c in METRIC_FIELDS if c in vistos],
            "ip": ip,
        },
        subject_member_id=member_id,
    )
    logger.info(
        "athletes: medidas propias reveladas",
        extra={"user_id": str(by), "metrics_count": len(salida), "fields_count": descifrados},
    )
    return to_page(salida, total, page)


def _reveal_rows(filas: Sequence[BodyMetric]) -> tuple[list[OwnMetric], set[str], int]:
    """Descifra las filas por la puerta dentro de UN `bus.batch`; devuelve las medidas, los
    campos con valor vistos y cuántos campos se descifraron."""
    salida: list[OwnMetric] = []
    vistos: set[str] = set()
    descifrados = 0
    with bus.batch("decrypt", None):
        for fila in filas:
            claros: dict[str, int | str | None] = {}
            for campo in METRIC_FIELDS:
                if getattr(fila, campo) is None:
                    claros[campo] = None
                    continue
                claros[campo] = _decrypt_metric_field(fila, campo, REVEAL_PURPOSE)
                vistos.add(campo)
                descifrados += 1
            salida.append(_to_own(fila, claros))
    return salida, vistos, descifrados


def _to_own(metric: BodyMetric, claros: dict[str, int | str | None]) -> OwnMetric:
    peso, estatura, grasa, notas = (claros[c] for c in METRIC_FIELDS)
    return OwnMetric(
        id=metric.id,
        measured_on=metric.measured_on,
        weight_g=int(peso) if peso is not None else None,
        height_cm=int(estatura) if estatura is not None else None,
        body_fat_pct=int(grasa) if grasa is not None else None,
        notes=str(notas) if notas is not None else None,
        recorded_by=metric.recorded_by,
    )


async def reveal_metric(
    session: AsyncSession,
    member_id: UUID,
    metric_id: UUID,
    field: str,
    *,
    ip: str,
    role: str,
) -> MetricRevealOut:
    """El valor en claro de UN campo de una medición (US-179; S9-D15, S9-D34).

    `MemberNotFound` si el socio no existe; `MetricNotFound` (404) si la medición no existe o es de
    otro socio, sin delatar que existe; `ForbiddenError` (403) si el socio está dado de baja y quien
    llama no es admin (M-4), sin descifrar; `MetricVoided` (409) si está anulada. La fila se relee
    con `populate_existing` y `FOR SHARE` DENTRO de la transacción: una copia vieja de la sesión no
    engaña y una anulación concurrente espera a que este `reveal` confirme (o cae en 503 `busy`).
    Deja una fila `reveal` en la auditoría (`after = {"field", "ip"}`, nunca el valor) y, si el
    campo tiene valor, una `decrypt` de `crypto_ops`; un campo vacío da `None`, audita y no
    descifra. Un blob que no decodifica sube como `MetricDecodeError` (500 opaco, L-2). Sin evento
    y sin `commit()` propio: el valor solo sale si la auditoría quedó en la misma transacción."""
    await lock_member(session, member_id)  # L-1: orden único de candados; una baja no se cuela
    socio = await members_service.get_ref(session, member_id)
    metric = await session.scalar(
        select(BodyMetric)
        .where(BodyMetric.id == metric_id, BodyMetric.member_id == member_id)
        .with_for_update(read=True, of=BodyMetric)
        .execution_options(populate_existing=True)
    )
    if metric is None:
        raise MetricNotFound()
    if socio.is_deleted and role != ADMIN_ROLE:
        # L-2: el 403 no deja fila de auditoría; el aviso lleva usuario y medición (S9-D35: el
        # usuario va al log, no a la alerta), nunca campo, valor ni datos del socio.
        logger.warning(
            "athletes: reveal denegado de un socio dado de baja",
            extra={"user_id": str(get_actor()), "metric_id": str(metric.id)},
        )
        raise ForbiddenError()
    valor = _decrypt_metric_field(metric, field, REVEAL_PURPOSE)
    await audit.record(
        session,
        action="reveal",
        table_name=METRICS_TABLE,
        record_id=metric.id,
        before=None,
        after={"field": field, "ip": ip},
        subject_member_id=member_id,
    )
    return MetricRevealOut(field=field, value=valor)


async def void_metric(
    session: AsyncSession, member_id: UUID, metric_id: UUID, *, by: UUID, role: str
) -> MetricOut:
    """Anula una medición (US-178; S9-D13, S9-D33, L-3). Terminal: llena `voided_at` y
    `voided_by`, no borra ni descifra nada. `MemberNotFound` si el socio no existe o está dado de
    baja (S9-D14); `MetricNotFound` (404) si la medición no existe o es de otro socio;
    `ForbiddenError` (403) si el coach no la registró él o pasaron más de `SELF_UNDO_WINDOW_H`
    horas (M-3; el admin anula todo); `MetricAlreadyVoided` (409) si ya estaba anulada.
    Orden de candados (S9-D49, igual que `reveal_metric`): socio (`lock_member`), la fila de la
    medición `FOR UPDATE` releída con datos frescos y, al vaciar el `flush`, la cadena de la
    auditoría. Con el candado de fila, una segunda anulación concurrente espera, ve la fila ya
    anulada y recibe 409 (nunca el 500 del trigger, L-3). La auditoría deja una fila `update` por
    el listener de `__audited__` (blobs intactos, sin valores). Sin evento ni `commit()`."""
    await lock_member(session, member_id)
    await members_service.ensure_exists(session, member_id)
    metric = await session.scalar(
        select(BodyMetric)
        .where(BodyMetric.id == metric_id, BodyMetric.member_id == member_id)
        .with_for_update(of=BodyMetric)
        .execution_options(populate_existing=True)
    )
    if metric is None:
        raise MetricNotFound()
    if not can_void(
        role=role,
        caller=by,
        recorded_by=metric.recorded_by,
        created_at=metric.created_at,
        now=current_clock().now_utc(),
    ):
        # M-3: el 403 no deja fila de auditoría; el aviso lleva usuario y medición (S9-D35), sin
        # socio, campo ni valores.
        logger.warning(
            "athletes: anulación denegada",
            extra={"user_id": str(by), "metric_id": str(metric.id)},
        )
        raise ForbiddenError()
    if metric.voided_at is not None:
        raise MetricAlreadyVoided()
    # S9-D52 (L1): la hora de la anulación es la de la BASE (`clock_timestamp()`), nunca la del
    # reloj de la aplicación: uno atrasado dejaría `voided_at < created_at` (CHECK de la 0044).
    metric.voided_at = (await session.execute(select(func.clock_timestamp()))).scalar_one()
    metric.voided_by = by
    await session.flush()
    logger.info("athletes: medición anulada", extra={"metric_id": str(metric.id)})
    names = await auth_service.user_names_for(session, [metric.recorded_by])
    return _to_out(metric, names)
