"""Router del portal del socio (S10-B1; US-187, S10-D29). Plano (S2-D3).

Toda ruta depende de `OwnerDep` (`require_member`: solo rol `member` con socio vivo; admin y coach
403, sin sesión 401): el `member_id` sale del `Principal`, nunca del cliente, y ningún parámetro ni
cuerpo lo lleva. Todas con `Cache-Control: no-store`.
- `GET /me/summary`: el inicio (`MeSummaryOut`); cubeta `portal-read`.
- `GET /me/wod-today`: el WOD de hoy (`MeWodOut`) o `null`; cubeta `portal-read`.
- `GET /me/payments`: sus pagos paginados con `year` opcional (año civil de Bogotá); `portal-read`.
- `GET /me/records` (`kind`), `/me/rms`, `/me/benchmarks` y `/me/benchmarks/{benchmark_id}`
  (S10-B3, US-191 CA1): el progreso propio; `portal-read`; benchmark inexistente 404.
- `GET /me/payments/{payment_id}/receipt.pdf`: el recibo de un pago propio; `portal-receipt` y
  `portal-receipt-day`. Ajeno, anulado o inexistente: 404 `payment_not_found` sin auditar.
- `GET` y `POST /me/metrics` (S10-B4, US-191 CA2 a CA4): medidas propias en claro (tope 50;
  `portal-reveal*`) y alta de peso y notas (`portal-write*`).
- `GET` y `PATCH /me/channels` (S10-D3, US-193; `portal-read` y `portal-write*`): los canales
  propios y su cambio de a UNO (`{channel, active}`, cuerpo cerrado); 409 `consent_required` al
  activar correo o push sin autorización de datos. `GET /me/notifications` (`portal-read`): solo los
  avisos `sent`, paginados, sin estado ni motivos internos.
- `GET /me/push-public-key` (`portal-read`; 503 `push_unavailable`) y `POST` y `DELETE
  /me/push-subscription` (S10-D2, US-194; `portal-write*`): la suscripción push propia. 201 si es
  nueva y 200 si ya estaba igual; 409 `consent_required` o `push_endpoint_in_use`; 422 `field =
  endpoint`; la baja es lógica (404 si no es una viva suya). Ni el `endpoint` ni las llaves vuelven
  en una respuesta.
`GET /wods/today` NO se abre al socio.
"""

from __future__ import annotations

from collections.abc import Sequence
from ipaddress import IPv4Network, IPv6Network
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.db import SessionDep
from app.core.errors import responses_for
from app.core.http import NO_STORE, no_store
from app.core.pagination import Page, PageParams
from app.core.ratelimit import client_ip, enforce_user_limit
from app.core.security import OwnerDep
from app.modules.portal import service
from app.modules.portal.schemas import (
    MeBenchmarkRowOut,
    MeBenchmarkSeriesOut,
    MeChannelIn,
    MeChannelsOut,
    MeMetricCreatedOut,
    MeMetricIn,
    MeMetricOut,
    MeNotificationOut,
    MePaymentOut,
    MeProfileOut,
    MeProfilePatch,
    MePushPublicKeyOut,
    MePushSubscriptionIn,
    MePushSubscriptionOut,
    MePushUnsubscribeIn,
    MeRecordKind,
    MeRecordOut,
    MeResultRow,
    MeRmOut,
    MeSummaryOut,
    MeWodOut,
)
from app.modules.results.schemas import SubmitIn

router = APIRouter(
    tags=["portal"], dependencies=[Depends(no_store)], responses=responses_for(401, 403, 429)
)

MIN_YEAR = 2000
MAX_YEAR = 2100

Session = SessionDep


@router.get("/me/summary", response_model=MeSummaryOut)
async def my_summary(request: Request, owner: OwnerDep, session: Session) -> MeSummaryOut:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.summary_for(session, owner)


@router.get("/me/wod-today", response_model=MeWodOut | None)
async def my_wod_today(request: Request, owner: OwnerDep, session: Session) -> MeWodOut | None:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.wod_today(session, owner)


@router.get("/me/payments", response_model=Page[MePaymentOut], responses=responses_for(422))
async def my_payments(
    request: Request,
    owner: OwnerDep,
    session: Session,
    page: Annotated[PageParams, Depends()],
    year: Annotated[int | None, Query(ge=MIN_YEAR, le=MAX_YEAR)] = None,
) -> Page[MePaymentOut]:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.payments_page(session, owner, year, page)


@router.get(
    "/me/payments/{payment_id}/receipt.pdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
        **responses_for(404, 422),
    },
)
async def my_payment_receipt(
    request: Request, payment_id: UUID, owner: OwnerDep, session: Session
) -> Response:
    await enforce_user_limit(request, "portal-receipt", owner.user_id)
    await enforce_user_limit(request, "portal-receipt-day", owner.user_id)
    pdf = await service.receipt_pdf(session, owner, payment_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=recibo-{payment_id.hex[:8]}.pdf",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": NO_STORE,
        },
    )


@router.get("/me/records", response_model=Page[MeRecordOut], responses=responses_for(422))
async def my_records(
    request: Request,
    owner: OwnerDep,
    session: Session,
    page: Annotated[PageParams, Depends()],
    kind: MeRecordKind | None = None,
) -> Page[MeRecordOut]:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.records_page(session, owner, kind, page)


@router.get("/me/rms", response_model=Page[MeRmOut], responses=responses_for(422))
async def my_rms(
    request: Request, owner: OwnerDep, session: Session, page: Annotated[PageParams, Depends()]
) -> Page[MeRmOut]:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.rms_page(session, owner, page)


@router.get("/me/benchmarks", response_model=Page[MeBenchmarkRowOut], responses=responses_for(422))
async def my_benchmarks(
    request: Request, owner: OwnerDep, session: Session, page: Annotated[PageParams, Depends()]
) -> Page[MeBenchmarkRowOut]:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.benchmarks_page(session, owner, page)


@router.get(
    "/me/benchmarks/{benchmark_id}",
    response_model=MeBenchmarkSeriesOut,
    responses=responses_for(404, 422),
)
async def my_benchmark_series(
    request: Request, benchmark_id: UUID, owner: OwnerDep, session: Session
) -> MeBenchmarkSeriesOut:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.benchmark_series(session, owner, benchmark_id)


@router.get("/me/metrics", response_model=Page[MeMetricOut], responses=responses_for(422))
async def my_metrics(
    request: Request,
    owner: OwnerDep,
    session: Session,
    page: Annotated[PageParams, Depends()],
) -> Page[MeMetricOut]:
    """Medidas propias en claro (US-191 CA2): tope de 50 por página (el service responde 422
    `limit` con más); las dos cubetas de reveal se consumen ANTES de descifrar."""
    await enforce_user_limit(request, "portal-reveal", owner.user_id)
    await enforce_user_limit(request, "portal-reveal-day", owner.user_id)
    redes: Sequence[IPv4Network | IPv6Network] = getattr(request.app.state, "trusted_proxies", ())
    return await service.metrics_page(session, owner, page, client_ip(request, redes))


@router.post(
    "/me/metrics",
    status_code=201,
    response_model=MeMetricCreatedOut,
    responses=responses_for(409, 422),
)
async def add_my_metric(
    request: Request, body: MeMetricIn, owner: OwnerDep, session: Session
) -> MeMetricCreatedOut:
    """Alta de una medida propia (US-191 CA3 y CA4): solo `measured_on`, `weight_g` y `notes`."""
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    return await service.add_metric(session, owner, body)


@router.get("/me/results", response_model=Page[MeResultRow], responses=responses_for(422))
async def my_results(
    request: Request,
    owner: OwnerDep,
    session: Session,
    page: Annotated[PageParams, Depends()],
    benchmark: bool | None = None,
) -> Page[MeResultRow]:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.results_page(session, owner, benchmark, page)


@router.post(
    "/me/results",
    status_code=201,
    response_model=MeResultRow,
    responses=responses_for(404, 409, 422),
)
async def submit_my_result(
    request: Request, body: SubmitIn, owner: OwnerDep, session: Session
) -> MeResultRow:
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    return await service.submit_result(session, owner, body)


@router.get("/me", response_model=MeProfileOut)
async def my_profile(request: Request, owner: OwnerDep, session: Session) -> MeProfileOut:
    """Mis datos (US-192; M-3): documento enmascarado, el resto en claro; las dos cubetas de reveal
    se consumen ANTES de descifrar."""
    await enforce_user_limit(request, "portal-reveal", owner.user_id)
    await enforce_user_limit(request, "portal-reveal-day", owner.user_id)
    redes: Sequence[IPv4Network | IPv6Network] = getattr(request.app.state, "trusted_proxies", ())
    return await service.profile(session, owner, client_ip(request, redes))


@router.patch("/me", status_code=204, response_class=Response, responses=responses_for(409, 422))
async def update_my_profile(
    request: Request, body: MeProfilePatch, owner: OwnerDep, session: Session
) -> Response:
    """Corrige teléfono, correo o contacto de emergencia (US-192, M-2); 204 sin releer (M-9)."""
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    await service.update_profile(session, owner, body)
    return Response(status_code=204)


@router.get("/me/push-public-key", response_model=MePushPublicKeyOut)
async def my_push_public_key(request: Request, owner: OwnerDep) -> MePushPublicKeyOut:
    """La llave pública VAPID para suscribirse (US-194); 503 `push_unavailable` sin configurar."""
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return service.push_public_key(request.app.state.settings)


@router.post(
    "/me/push-subscription",
    status_code=201,
    response_model=MePushSubscriptionOut,
    responses=responses_for(409, 422),
)
async def subscribe_push(
    request: Request,
    response: Response,
    body: MePushSubscriptionIn,
    owner: OwnerDep,
    session: Session,
) -> MePushSubscriptionOut:
    """Guarda la suscripción push del socio (US-194; M-6, L-2): 201 si es nueva, 200 si ya existía
    igual; 409 `consent_required` o `push_endpoint_in_use`; 422 `field = endpoint`."""
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    agente = request.headers.get("user-agent")
    creada = await service.push_subscribe(session, owner, body, agente)
    if not creada:
        response.status_code = 200
    return MePushSubscriptionOut(created=creada)


@router.delete(
    "/me/push-subscription",
    status_code=204,
    response_class=Response,
    responses=responses_for(404, 422),
)
async def unsubscribe_push(
    request: Request, body: MePushUnsubscribeIn, owner: OwnerDep, session: Session
) -> Response:
    """Baja lógica de una suscripción propia (US-194 CA3); 404 si no es una viva suya."""
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    await service.push_unsubscribe(session, owner, body)
    return Response(status_code=204)


@router.get("/me/channels", response_model=MeChannelsOut)
async def my_channels(request: Request, owner: OwnerDep, session: Session) -> MeChannelsOut:
    """Los canales de aviso del socio (US-193 CA3): correo, WhatsApp y, con una suscripción
    viva, push; cada uno con su valor y si rige hoy."""
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.my_channels(session, owner)


@router.patch("/me/channels", response_model=MeChannelsOut, responses=responses_for(409, 422))
async def set_my_channel(
    request: Request, body: MeChannelIn, owner: OwnerDep, session: Session
) -> MeChannelsOut:
    """Activa o desactiva UN canal propio (US-193 CA4). 409 `consent_required` al activar correo o
    push sin autorización de datos; canal fuera de la lista o campo de más, 422."""
    await enforce_user_limit(request, "portal-write", owner.user_id)
    await enforce_user_limit(request, "portal-write-day", owner.user_id)
    return await service.set_my_channel(session, owner, body)


@router.get(
    "/me/notifications", response_model=Page[MeNotificationOut], responses=responses_for(422)
)
async def my_notifications(
    request: Request,
    owner: OwnerDep,
    session: Session,
    page: Annotated[PageParams, Depends()],
) -> Page[MeNotificationOut]:
    """Los avisos recibidos (`sent`) del socio, del más reciente al más antiguo (US-193 CA1)."""
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.my_notifications(session, owner, page)
