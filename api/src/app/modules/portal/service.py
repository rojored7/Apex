"""Service del portal del socio (S10-B1; US-187, S10-D29, S10-D30).

Compone, en lectura, los services dueños (`members`, `memberships`, `payments`, `wods`, `results`)
y proyecta sus salidas en los esquemas propios del portal. Toda función recibe el `MemberSession`
de `OwnerDep`: el socio nunca llega por el cliente. Sin SQL, sin `core.audit`, sin `core.crypto`
y sin modelos (`tests/architecture/test_read_modules.py`).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.errors import UnauthorizedError
from app.core.pagination import Page, PageParams
from app.core.security import MemberSession
from app.modules.members import service as members_service
from app.modules.memberships import service as memberships_service
from app.modules.payments import service as payments_service
from app.modules.payments.schemas import PaymentMethodOut
from app.modules.portal import summary
from app.modules.portal.schemas import (
    PAYMENT_METHOD_STATUSES,
    MePaymentOut,
    MeSummaryOut,
    MeWodMovementOut,
    MeWodOut,
)
from app.modules.results import service as results_service
from app.modules.wods import service as wods_service


async def summary_for(session: AsyncSession, owner: MemberSession) -> MeSummaryOut:
    """El inicio del socio. Hasta ocho sentencias: nombre, política y membresías (con nombres de
    plan y, solo si hay una pendiente de pago, lo pagado), último pago, WOD de hoy, su marca y,
    solo si el plan está vencido o por vencer, los medios de pago."""
    hoy = current_clock().today_bogota()
    nombres = await members_service.names_for(session, [owner.member_id])
    nombre = nombres.get(owner.member_id)
    if nombre is None:  # carrera con la baja física: la sesión ya no es válida
        raise UnauthorizedError()
    planes = await memberships_service.current_and_future(session, owner.member_id, today=hoy)
    ultimo = await payments_service.last_for_member(session, owner.member_id)
    wod = await wods_service.today_title(session, hoy)
    marca = (
        await results_service.member_result_for_wod(session, owner.member_id, wod.wod_id)
        if wod is not None
        else None
    )
    estado = str(planes.current.status) if planes.current is not None else "none"
    medios: list[PaymentMethodOut] = (
        list((await payments_service.methods(session)).items)
        if estado in PAYMENT_METHOD_STATUSES
        else []
    )
    return summary.build(nombre.first_name, planes, ultimo, wod, marca, medios)


async def payments_page(
    session: AsyncSession, owner: MemberSession, year: int | None, page: PageParams
) -> Page[MePaymentOut]:
    """Los pagos del socio (anulados con `voided`, sin motivo), paginados; `year` es el año civil
    de Bogotá. El socio sale de la sesión, nunca del cliente."""
    propios = await payments_service.list_own(session, owner.member_id, year, page)
    return Page[MePaymentOut](
        items=[
            MePaymentOut(
                id=p.id,
                paid_at=p.paid_at,
                amount_cop=p.amount_cop,
                method=p.method,
                reference=p.reference,
                voided=p.voided,
                plan_name=p.plan_name,
            )
            for p in propios.items
        ],
        total=propios.total,
        limit=propios.limit,
        offset=propios.offset,
    )


async def receipt_pdf(session: AsyncSession, owner: MemberSession, payment_id: UUID) -> bytes:
    """El recibo PDF de un pago propio: ajeno, anulado o inexistente dan `PaymentNotFound` sin
    auditar; la descarga propia deja una fila `download` con el usuario socio."""
    return await payments_service.receipt_pdf_for_member(
        session, payment_id, owner.member_id, owner.user_id
    )


async def wod_today(session: AsyncSession, owner: MemberSession) -> MeWodOut | None:
    """El WOD de hoy (Bogotá) sin `result_count` ni ids de movimiento, o `None`. `owner` fija que
    solo un socio con sesión llega aquí; el WOD es el mismo para todos."""
    del owner  # el WOD de hoy es del gimnasio, no del socio
    wod = await wods_service.today_card(session, current_clock().today_bogota())
    if wod is None:
        return None
    return MeWodOut(
        id=wod.id,
        date=wod.date,
        title=wod.title,
        score_type=wod.score_type,
        time_cap_s=wod.time_cap_s,
        description=wod.description,
        benchmark_id=wod.benchmark_id,
        benchmark_name=wod.benchmark_name,
        movements=[
            MeWodMovementOut(
                movement_name=m.movement_name,
                position=m.position,
                reps=m.reps,
                load_rx_m_g=m.load_rx_m_g,
                load_rx_f_g=m.load_rx_f_g,
                notes=m.notes,
                is_primary=m.is_primary,
            )
            for m in wod.movements
        ],
    )
