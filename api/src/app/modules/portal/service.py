"""Service del portal del socio (S10-B1; US-187, S10-D29, S10-D30).

Compone, en lectura, los services dueños (`members`, `memberships`, `payments`, `wods`, `results`)
y proyecta sus salidas en los esquemas propios del portal. Toda función recibe el `MemberSession`
de `OwnerDep`: el socio nunca llega por el cliente. Sin SQL, sin `core.audit`, sin `core.crypto`
y sin modelos (`tests/architecture/test_read_modules.py`).
"""

from __future__ import annotations

from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import current_clock
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.core.pagination import Page, PageParams
from app.core.security import MemberSession
from app.modules.athletes import service as athletes_service
from app.modules.athletes.schemas import MetricIn
from app.modules.members import service as members_service
from app.modules.members.exceptions import ConsentRequired, PushConsentRequired
from app.modules.members.schemas import ChannelItem, ChannelsOut, OwnPatch, PushSubscriptionData
from app.modules.memberships import service as memberships_service
from app.modules.notifications import service as notifications_service
from app.modules.payments import service as payments_service
from app.modules.payments.schemas import PaymentMethodOut
from app.modules.portal import summary
from app.modules.portal.schemas import (
    PAYMENT_METHOD_STATUSES,
    MeAttemptOut,
    MeBenchmarkRowOut,
    MeBenchmarkSeriesOut,
    MeChannelIn,
    MeChannelOut,
    MeChannelsOut,
    MeEmergencyContactOut,
    MeMetricCreatedOut,
    MeMetricIn,
    MeMetricOut,
    MeNotificationOut,
    MePaymentOut,
    MeProfileOut,
    MeProfilePatch,
    MePushPublicKeyOut,
    MePushSubscriptionIn,
    MePushUnsubscribeIn,
    MeRecordKind,
    MeRecordOut,
    MeResultRow,
    MeResultStatus,
    MeRmOut,
    MeScoreOut,
    MeSummaryOut,
    MeWodMovementOut,
    MeWodOut,
)
from app.modules.results import service as results_service
from app.modules.results.schemas import SubmitIn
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


async def records_page(
    session: AsyncSession, owner: MemberSession, kind: MeRecordKind | None, page: PageParams
) -> Page[MeRecordOut]:
    """Los récords vigentes del socio (nunca invalidados), sin quién los registró."""
    propios = await athletes_service.list_records(
        session, owner.member_id, page, kind=kind, include_invalidated=False
    )
    return Page[MeRecordOut](
        items=[
            MeRecordOut(**r.model_dump(include=set(MeRecordOut.model_fields)))
            for r in propios.items
        ],
        total=propios.total,
        limit=propios.limit,
        offset=propios.offset,
    )


async def rms_page(session: AsyncSession, owner: MemberSession, page: PageParams) -> Page[MeRmOut]:
    """Un RM vigente por movimiento del socio."""
    propios = await athletes_service.list_rms(session, owner.member_id, page)
    return Page[MeRmOut](
        items=[MeRmOut(**r.model_dump(include=set(MeRmOut.model_fields))) for r in propios.items],
        total=propios.total,
        limit=propios.limit,
        offset=propios.offset,
    )


async def benchmarks_page(
    session: AsyncSession, owner: MemberSession, page: PageParams
) -> Page[MeBenchmarkRowOut]:
    """Los benchmarks con intentos vigentes y validados del socio."""
    propios = await athletes_service.list_benchmarks(session, owner.member_id, page)
    return Page[MeBenchmarkRowOut](
        items=[
            MeBenchmarkRowOut(
                benchmark_id=f.benchmark_id,
                name=f.name,
                score_type=f.score_type,
                attempts=f.attempts,
                best=MeScoreOut(**f.best.model_dump(include=set(MeScoreOut.model_fields))),
                last_on=f.last_on,
            )
            for f in propios.items
        ],
        total=propios.total,
        limit=propios.limit,
        offset=propios.offset,
    )


async def benchmark_series(
    session: AsyncSession, owner: MemberSession, benchmark_id: UUID
) -> MeBenchmarkSeriesOut:
    """La serie propia de un benchmark; inexistente: 404 `benchmark_not_found`."""
    serie = await athletes_service.benchmark_series(session, owner.member_id, benchmark_id)
    return MeBenchmarkSeriesOut(
        benchmark_id=serie.benchmark_id,
        name=serie.name,
        score_type=serie.score_type,
        attempts=[
            MeAttemptOut(**a.model_dump(include=set(MeAttemptOut.model_fields)))
            for a in serie.attempts
        ],
        truncated=serie.truncated,
    )


async def metrics_page(
    session: AsyncSession, owner: MemberSession, page: PageParams, ip: str
) -> Page[MeMetricOut]:
    """Las medidas vigentes del socio EN CLARO (U1 de S10-D31): una fila `decrypt` y una `reveal`
    por petición, también con una página vacía. Se descarta el id y se proyecta `recorded_by_me`."""
    propias = await athletes_service.list_metrics_revealed(
        session, owner.member_id, page, by=owner.user_id, ip=ip
    )
    return Page[MeMetricOut](
        items=[
            MeMetricOut(
                measured_on=m.measured_on,
                weight_g=m.weight_g,
                height_cm=m.height_cm,
                body_fat_pct=m.body_fat_pct,
                notes=m.notes,
                recorded_by_me=m.recorded_by == owner.user_id,
            )
            for m in propias.items
        ],
        total=propias.total,
        limit=propias.limit,
        offset=propias.offset,
    )


async def add_metric(
    session: AsyncSession, owner: MemberSession, data: MeMetricIn
) -> MeMetricCreatedOut:
    """Alta de una medida PROPIA: solo peso y notas; 409 `consent_required` sin autorización y
    409 `metric_exists_for_day` con una propia vigente ese día (el coach no cuenta)."""
    creada = await athletes_service.add_metric(
        session,
        owner.member_id,
        MetricIn(measured_on=data.measured_on, weight_g=data.weight_g, notes=data.notes),
        by=owner.user_id,
        own=True,
    )
    return MeMetricCreatedOut(
        measured_on=creada.measured_on,
        has_weight=creada.has_weight,
        has_notes=creada.has_notes,
        recorded_by_me=True,
    )


async def results_page(
    session: AsyncSession, owner: MemberSession, benchmark: bool | None, page: PageParams
) -> Page[MeResultRow]:
    """Los resultados VIGENTES del socio (el suyo en cada WOD), con su estado: `pending` se ve
    «Por validar». Sin quién lo registró ni validó, sin clase ni origen."""
    propios = await results_service.list_member_results(
        session, owner.member_id, page, benchmark=benchmark, include_rejected=True
    )
    return Page[MeResultRow](
        items=[
            MeResultRow(
                id=r.id,
                wod_id=r.wod_id,
                wod_title=r.wod_title,
                wod_date=r.wod_date,
                score_type=r.score_type,
                level=r.level,
                seconds=r.seconds,
                rounds=r.rounds,
                reps=r.reps,
                load_g=r.load_g,
                capped=r.capped,
                status=_visible_status(r.status, r.reject_reason),
                reject_reason=r.reject_reason,
            )
            for r in propios.items
        ],
        total=propios.total,
        limit=propios.limit,
        offset=propios.offset,
    )


def _visible_status(status: str, reject_reason: str | None) -> MeResultStatus:
    """Un resultado visible es `pending`, `validated` o un envío descartado (`pending` con motivo,
    que se muestra `rejected`); el anulado no es vigente. Otro estado nuevo debe tratarse a
    propósito, no mostrarse como validado."""
    if status == "pending":
        return "rejected" if reject_reason is not None else "pending"
    if status == "validated":
        return "validated"
    raise ValueError(f"estado de resultado no visible para el socio: {status}")


async def submit_result(session: AsyncSession, owner: MemberSession, data: SubmitIn) -> MeResultRow:
    """El socio envía su marca: nace `pending` (409 con un vigente, 422 fuera de ventana). El socio
    sale de la sesión; el usuario socio queda como quien lo registró."""
    creado = await results_service.submit_result(session, owner.member_id, data, by=owner.user_id)
    titulos = await wods_service.titles_for(session, [creado.wod_id])
    titulo = titulos.get(creado.wod_id)
    return MeResultRow(
        id=creado.id,
        wod_id=creado.wod_id,
        wod_title=titulo.title if titulo is not None else "",
        wod_date=creado.wod_date,
        score_type=titulo.score_type if titulo is not None else "",
        level=creado.level,
        seconds=creado.seconds,
        rounds=creado.rounds,
        reps=creado.reps,
        load_g=creado.load_g,
        capped=creado.capped,
        status=_visible_status(creado.status, None),
        reject_reason=None,
    )


async def profile(session: AsyncSession, owner: MemberSession, ip: str) -> MeProfileOut:
    """Mis datos (US-192; M-3): el documento enmascarado, el resto en claro; una fila `reveal`."""
    propio = await members_service.get_own(session, owner.member_id, by=owner.user_id, ip=ip)
    contacto = propio.emergency_contact
    return MeProfileOut(
        first_name=propio.first_name,
        last_name=propio.last_name,
        sex=propio.sex,
        document_type=propio.document_type,
        document=propio.document,
        birth_date=propio.birth_date,
        phone=propio.phone,
        email=propio.email,
        emergency_contact=(
            None
            if contacto is None
            else MeEmergencyContactOut(
                name=contacto.name, phone=contacto.phone, relationship=contacto.relationship
            )
        ),
        member_since=propio.member_since,
        data_consent_at=propio.data_consent_at,
    )


async def update_profile(session: AsyncSession, owner: MemberSession, data: MeProfilePatch) -> None:
    """Corrige teléfono, correo o contacto (US-192, M-2): arma el `OwnPatch` campo a campo con lo
    que el cliente envió; el socio sale de la sesión. Sin respuesta ni relectura (M-9)."""
    enviados: dict[str, object] = {}
    for campo in sorted(data.model_fields_set):
        valor = getattr(data, campo)
        enviados[campo] = (
            valor.model_dump(exclude_none=True) if campo == "emergency_contact" and valor else valor
        )
    await members_service.update_own(
        session, owner.member_id, OwnPatch.model_validate(enviados), by=owner.user_id
    )


async def push_subscribe(
    session: AsyncSession, owner: MemberSession, data: MePushSubscriptionIn, user_agent: str | None
) -> bool:
    """Guarda la suscripción push del socio (US-194; M-6, L-2). `True` si se creó, `False` si ya
    estaba igual. El socio sale de la sesión; la forma y el anfitrión los decide `members`."""
    return await members_service.add_push_subscription(
        session,
        owner.member_id,
        PushSubscriptionData(
            endpoint=data.endpoint,
            p256dh=data.keys.p256dh,
            auth=data.keys.auth,
            user_agent=user_agent,
        ),
        by=owner.user_id,
    )


async def push_unsubscribe(
    session: AsyncSession, owner: MemberSession, data: MePushUnsubscribeIn
) -> None:
    """Baja lógica de una suscripción propia; 404 si no es una viva suya."""
    await members_service.remove_push_subscription(
        session, owner.member_id, data.endpoint, by=owner.user_id
    )


def push_public_key(settings: Settings) -> MePushPublicKeyOut:
    """La llave pública VAPID; 503 `push_unavailable` si no está configurada."""
    return MePushPublicKeyOut(public_key=notifications_service.vapid_public_key(settings))


# S10-D3 (US-193; S10-D37) ---------------------------------------------------------------------

CHANNEL_ORDER: Final = ("email", "push", "whatsapp_link")
"""Orden de la lista (alfabético, estable). `push` solo con una suscripción viva."""
CHANNEL_DEFAULTS: Final = {"email": False, "push": False, "whatsapp_link": True}
"""Valor de un canal sin fila: WhatsApp rige por defecto; correo y push son opt-in."""


def _channels_out(salida: ChannelsOut) -> MeChannelsOut:
    """Proyecta `ChannelsOut` (del staff) en la vista del socio: el valor de cada canal con su
    defecto y si rige hoy; sin `member_id`."""
    explicitos = {c.channel: c.active for c in salida.channels}
    return MeChannelsOut(
        channels=[
            MeChannelOut(
                channel=canal,
                active=explicitos.get(canal, CHANNEL_DEFAULTS[canal]),
                effective=canal in salida.effective,
            )
            for canal in CHANNEL_ORDER
            if canal != "push" or salida.has_push
        ],
        has_consent=salida.has_consent,
    )


async def my_channels(session: AsyncSession, owner: MemberSession) -> MeChannelsOut:
    """`GET /me/channels`: los canales del socio de la sesión."""
    return _channels_out(await members_service.get_channels(session, owner.member_id))


async def set_my_channel(
    session: AsyncSession, owner: MemberSession, data: MeChannelIn
) -> MeChannelsOut:
    """`PATCH /me/channels`: activa o desactiva UN canal del socio de la sesión. 409
    `consent_required` si activa correo o push sin autorización de datos (S10-D37)."""
    try:
        salida = await members_service.set_channels(
            session,
            owner.member_id,
            [ChannelItem(channel=data.channel, active=data.active)],
            owner.user_id,
        )
    except ConsentRequired:
        # Mismo 409 `consent_required`, con el texto para el socio (S10-D15), no el del staff.
        raise PushConsentRequired from None
    return _channels_out(salida)


async def my_notifications(
    session: AsyncSession, owner: MemberSession, page: PageParams
) -> Page[MeNotificationOut]:
    """`GET /me/notifications`: solo los `sent`, proyectados sin estado, motivo ni error."""
    pagina = await notifications_service.list_sent_for_member(session, owner.member_id, page)
    return Page(
        items=[
            MeNotificationOut(
                id=n.id,
                target_date=n.target_date,
                channel=n.channel,
                sent_at=n.sent_at,
                body=n.rendered_body,
            )
            for n in pagina.items
        ],
        total=pagina.total,
        limit=pagina.limit,
        offset=pagina.offset,
    )
