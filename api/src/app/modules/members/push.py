"""Suscripciones web push del socio (S10-D2, US-194; S10-D36; M-6, L-2): privado de `members`.

Solo lo importa `members`; los demás módulos llegan por la fachada `members/service.py`.

- `add_push_subscription(session, member_id, data, *, by) -> bool`: `True` si creó una fila y
  `False` si ya había una viva idéntica (no escribe). Orden: forma (M-6) -> `lock_member` -> socio
  vivo con autorización de datos (409 `consent_required`) -> `endpoint` vivo existente:
  * mismas llaves: del mismo socio no escribe; de OTRO socio (el navegador cambió de dueño) se
    desactiva con `replaced` y se inserta la nueva;
  * llaves distintas del mismo socio: se desactiva la suya con `replaced` y se inserta;
  * llaves distintas de OTRO socio: 409 `push_endpoint_in_use` sin tocar la existente (L-2);
  luego el tope de `MAX_LIVE_PUSH_SUBSCRIPTIONS` vivas por socio (la más antigua pasa a
  `replaced`). La carrera por el mismo `endpoint` entre dos socios la decide el único parcial.
- `remove_push_subscription(session, member_id, endpoint, *, by)`: baja lógica (`member`); 404 si
  no es una viva suya (incluida una forma inválida: no se distingue).
- `push_targets_for(session, member_id)` y `disable_push_subscriptions(session, ids, reason)`:
  lo que usa el envío (el worker las corre con su rol: `SELECT` y `UPDATE` de la baja).
Nada de esto registra, emite ni devuelve en un error el `endpoint` ni las llaves (N-09: están en
claro en la tabla). Sin `commit()`: lo hace quien llama.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.db import violated_constraint
from app.core.locks import lock_member
from app.modules.members.exceptions import (
    MemberNotFound,
    PushConsentRequired,
    PushEndpointInUse,
    PushSubscriptionInvalid,
    PushSubscriptionNotFound,
)
from app.modules.members.models import PUSH_DISABLED_REASONS, Member, PushSubscription
from app.modules.members.rules import (
    MAX_LIVE_PUSH_SUBSCRIPTIONS,
    PUSH_AUTH_LENGTH,
    PUSH_P256DH_LENGTH,
    PUSH_USER_AGENT_MAX,
    valid_push_endpoint,
    valid_push_key,
)
from app.modules.members.schemas import PushSubscriptionData, PushTarget

LIVE_ENDPOINT_INDEX = "uq_push_subscriptions_endpoint_live"


def _validate(data: PushSubscriptionData) -> None:
    """422 con `field`; el mensaje nunca repite el valor."""
    if not valid_push_endpoint(data.endpoint):
        raise PushSubscriptionInvalid(field="endpoint")
    if not valid_push_key(data.p256dh, lo=PUSH_P256DH_LENGTH[0], hi=PUSH_P256DH_LENGTH[1]):
        raise PushSubscriptionInvalid(field="p256dh")
    if not valid_push_key(data.auth, lo=PUSH_AUTH_LENGTH[0], hi=PUSH_AUTH_LENGTH[1]):
        raise PushSubscriptionInvalid(field="auth")


def _user_agent(valor: str | None) -> str | None:
    """Recortado a `PUSH_USER_AGENT_MAX`, sin caracteres de control (un NUL rompe el `INSERT`)."""
    if not valor:
        return None
    limpio = "".join(c for c in valor if c.isprintable())[:PUSH_USER_AGENT_MAX].strip()
    return limpio or None


def _same_keys(fila: PushSubscription, data: PushSubscriptionData) -> bool:
    return secrets.compare_digest(
        fila.p256dh.encode(), data.p256dh.encode()
    ) and secrets.compare_digest(fila.auth.encode(), data.auth.encode())


def _disable(fila: PushSubscription, reason: str, now: datetime) -> None:
    fila.disabled_at = now
    fila.disabled_reason = reason


async def _live_of(session: AsyncSession, member_id: UUID) -> list[PushSubscription]:
    consulta = (
        select(PushSubscription)
        .where(PushSubscription.member_id == member_id, PushSubscription.disabled_at.is_(None))
        .order_by(PushSubscription.created_at, PushSubscription.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(consulta)).all())


async def _live_by_endpoint(session: AsyncSession, endpoint: str) -> PushSubscription | None:
    consulta = (
        select(PushSubscription)
        .where(PushSubscription.endpoint == endpoint, PushSubscription.disabled_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await session.scalars(consulta)).first()


async def _lock_members(session: AsyncSession, member_id: UUID, endpoint: str) -> None:
    """Candado del socio y, si el `endpoint` está vivo en OTRO socio, también el de ese socio, en
    orden de UUID (sin ciclos): el tope y la baja del otro socio no corren a la vez. La lectura
    previa no bloquea; la definitiva se repite ya con los candados puestos."""
    dueno = await session.scalar(
        select(PushSubscription.member_id).where(
            PushSubscription.endpoint == endpoint, PushSubscription.disabled_at.is_(None)
        )
    )
    candados = {member_id} if dueno is None else {member_id, dueno}
    for candado in sorted(candados, key=str):
        await lock_member(session, candado)


async def _ensure_consent(session: AsyncSession, member_id: UUID) -> None:
    """Socio vivo y con autorización de datos (Ley 1581): 404 o 409 `consent_required`."""
    socio = (
        await session.execute(
            select(Member.data_consent_at, Member.deleted_at).where(Member.id == member_id)
        )
    ).first()
    if socio is None or socio.deleted_at is not None:
        raise MemberNotFound()
    if socio.data_consent_at is None:
        raise PushConsentRequired()


async def _supersede_existing(
    session: AsyncSession, member_id: UUID, data: PushSubscriptionData, now: datetime
) -> bool:
    """Trata el `endpoint` vivo, si lo hay (L-2). `True` si ya estaba idéntico del mismo socio
    (no se escribe); `PushEndpointInUse` si es de otro socio con llaves distintas."""
    existente = await _live_by_endpoint(session, data.endpoint)
    if existente is None:
        return False
    mismo_socio = existente.member_id == member_id
    if _same_keys(existente, data) and mismo_socio:
        return True
    if not mismo_socio and not _same_keys(existente, data):
        raise PushEndpointInUse()
    _disable(existente, "replaced", now)
    await session.flush()  # el único parcial exige que la vieja deje de estar viva ANTES
    return False


async def _insert_new(
    session: AsyncSession, member_id: UUID, data: PushSubscriptionData, now: datetime, by: UUID
) -> None:
    """Hace sitio (tope de vivas: la más antigua pasa a `replaced`) e inserta en un savepoint; la
    carrera por el mismo `endpoint` con otro socio la decide el único parcial (409)."""
    vivas = [f for f in await _live_of(session, member_id) if f.disabled_at is None]
    for antigua in vivas[: max(0, len(vivas) - MAX_LIVE_PUSH_SUBSCRIPTIONS + 1)]:
        _disable(antigua, "replaced", now)
    await session.flush()
    nueva = PushSubscription(
        member_id=member_id,
        endpoint=data.endpoint,
        p256dh=data.p256dh,
        auth=data.auth,
        user_agent=_user_agent(data.user_agent),
        created_by=by,
    )
    try:
        async with session.begin_nested():
            session.add(nueva)
            await session.flush()
    except IntegrityError as error:
        if violated_constraint(error) == LIVE_ENDPOINT_INDEX:
            raise PushEndpointInUse() from None
        raise


async def add_push_subscription(
    session: AsyncSession, member_id: UUID, data: PushSubscriptionData, *, by: UUID
) -> bool:
    """Guarda la suscripción del socio (ver el docstring del módulo)."""
    _validate(data)
    await _lock_members(session, member_id, data.endpoint)
    await _ensure_consent(session, member_id)
    now = current_clock().now_utc()
    if await _supersede_existing(session, member_id, data, now):
        return False
    await _insert_new(session, member_id, data, now, by)
    return True


async def remove_push_subscription(
    session: AsyncSession, member_id: UUID, endpoint: str, *, by: UUID
) -> None:
    """Baja lógica de una suscripción viva del socio; 404 si no lo es."""
    if not valid_push_endpoint(endpoint):
        raise PushSubscriptionNotFound()
    await lock_member(session, member_id)
    consulta = (
        select(PushSubscription)
        .where(
            PushSubscription.member_id == member_id,
            PushSubscription.endpoint == endpoint,
            PushSubscription.disabled_at.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    fila = (await session.scalars(consulta)).first()
    if fila is None:
        raise PushSubscriptionNotFound()
    _disable(fila, "member", current_clock().now_utc())
    await session.flush()


async def push_targets_for(session: AsyncSession, member_id: UUID) -> list[PushTarget]:
    """Los destinos vivos del socio (a lo sumo `MAX_LIVE_PUSH_SUBSCRIPTIONS`), del más viejo al
    más nuevo. Para el envío; sin `repr` de secretos."""
    consulta = (
        select(
            PushSubscription.id,
            PushSubscription.endpoint,
            PushSubscription.p256dh,
            PushSubscription.auth,
        )
        .join(Member, Member.id == PushSubscription.member_id)
        .where(
            PushSubscription.member_id == member_id,
            PushSubscription.disabled_at.is_(None),
            Member.deleted_at.is_(None),
            Member.data_consent_at.is_not(None),  # Ley 1581: sin autorización no se envía
        )
        .order_by(PushSubscription.created_at, PushSubscription.id)
        .limit(MAX_LIVE_PUSH_SUBSCRIPTIONS)
    )
    return [
        PushTarget(f.id, f.endpoint, f.p256dh, f.auth) for f in (await session.execute(consulta))
    ]


async def disable_push_subscriptions(
    session: AsyncSession, ids: Iterable[UUID], reason: str
) -> int:
    """Da de baja las suscripciones vivas `ids` (p. ej. `gone` tras un 404 o 410 del servicio push);
    devuelve cuántas cambió. `reason` fuera de `member`, `gone` o `replaced` es un error de uso."""
    if reason not in PUSH_DISABLED_REASONS:
        raise ValueError("motivo de baja de suscripción desconocido")
    lista = list(dict.fromkeys(ids))
    if not lista:
        return 0
    consulta = (
        select(PushSubscription)
        .where(PushSubscription.id.in_(lista), PushSubscription.disabled_at.is_(None))
        .order_by(PushSubscription.created_at, PushSubscription.id)  # DB-L1: el orden de _live_of
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    filas = list((await session.scalars(consulta)).all())
    now = current_clock().now_utc()
    for fila in filas:
        _disable(fila, reason, now)
    await session.flush()
    return len(filas)
