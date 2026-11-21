"""Router de llaves (EP-18; S6-D12, S6-D44, S6-D52, S6-B1).

Rutas (todas admin): `GET /crypto/keys`, `/crypto/ops` y `/crypto/jobs` (`staff-read`; S6-B2,
US-144), `GET /crypto/cbom` (descarga, S6-B3, US-146) y `POST /crypto/keys/{id}/rotate`
(rotación en segundo plano, S6-R1). El resumen (`summary`) viaja dentro de `/crypto/keys`.
`main.py` lo registra bajo `/api/v1` y cablea la puerta de auditoría con
`set_audit_writer`; el router nunca importa `core.audit` ni `app.modules`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.core import db
from app.core.clock import current_clock
from app.core.crypto import cbom_cyclonedx, inventory, rotate_job
from app.core.crypto.models import DATA_CLASS_PATTERN
from app.core.crypto.schemas import (
    CryptoJobOut,
    CryptoOpOut,
    JobKind,
    JobsFilters,
    KeysFilters,
    KeysPage,
    OpsFilters,
    OpVerb,
    RotateIn,
    RotationStartedOut,
)
from app.core.db import DatabaseBusy, SessionDep
from app.core.errors import ConflictError, responses_for
from app.core.http import file_download, no_store
from app.core.pagination import Page, PageParams, SearchQuery
from app.core.ratelimit import enforce_user_limit
from app.core.security import AdminDep

AuditWriter = Callable[..., Awaitable[Any]]

router = APIRouter(
    tags=["crypto"], dependencies=[Depends(no_store)], responses=responses_for(401, 403)
)

_audit_writer: AuditWriter | None = None


def set_audit_writer(fn: AuditWriter | None) -> None:
    """Puerta de auditoría que cablea `main.py` (S6-D52); `None` la quita (pruebas)."""
    global _audit_writer
    _audit_writer = fn


def audit_writer_registered() -> bool:
    return _audit_writer is not None


@router.get("/crypto/keys", response_model=KeysPage, responses=responses_for(422, 429))
async def list_crypto_keys(
    request: Request,
    principal: AdminDep,
    session: SessionDep,
    page: Annotated[PageParams, Depends()],
    q: SearchQuery = None,
    purpose: Literal["encrypt", "index", "sign"] | None = None,
    state: Literal["active", "decrypt_only", "retired"] | None = None,
    provider: Literal["local", "openbao"] | None = None,
    data_class: Annotated[str | None, Query(pattern=DATA_CLASS_PATTERN, max_length=100)] = None,
) -> KeysPage:
    await enforce_user_limit(request, "staff-read", principal.user_id)
    filtros = KeysFilters(
        purpose=purpose, state=state, provider=provider, data_class=data_class, q=q
    )
    pagina = await inventory.list_keys(session, filtros, page)
    return KeysPage(
        items=pagina.items,
        total=pagina.total,
        limit=pagina.limit,
        offset=pagina.offset,
        summary=await inventory.summary(session),
    )


@router.get("/crypto/ops", response_model=Page[CryptoOpOut], responses=responses_for(422, 429))
async def list_crypto_ops(
    request: Request,
    principal: AdminDep,
    session: SessionDep,
    page: Annotated[PageParams, Depends()],
    q: SearchQuery = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    verb: OpVerb | None = None,
    data_class: Annotated[str | None, Query(pattern=DATA_CLASS_PATTERN, max_length=100)] = None,
    key_id: UUID | None = None,
    user_id: UUID | None = None,
    result: Literal["ok", "error"] | None = None,
    batch_id: UUID | None = None,
) -> Page[CryptoOpOut]:
    await enforce_user_limit(request, "staff-read", principal.user_id)
    filtros = OpsFilters(
        start=from_,
        end=to,
        verb=verb,
        data_class=data_class,
        key_id=key_id,
        user_id=user_id,
        result=result,
        batch_id=batch_id,
        q=q,
    )
    return await inventory.list_ops(session, filtros, page)


@router.get("/crypto/jobs", response_model=Page[CryptoJobOut], responses=responses_for(422, 429))
async def list_crypto_jobs(
    request: Request,
    principal: AdminDep,
    session: SessionDep,
    page: Annotated[PageParams, Depends()],
    q: SearchQuery = None,
    status: Literal["pending", "running", "done", "failed"] | None = None,
    kind: JobKind | None = None,
    data_class: Annotated[str | None, Query(pattern=DATA_CLASS_PATTERN, max_length=100)] = None,
) -> Page[CryptoJobOut]:
    await enforce_user_limit(request, "staff-read", principal.user_id)
    filtros = JobsFilters(status=status, kind=kind, data_class=data_class, q=q)
    return await inventory.list_jobs(session, filtros, page)


@router.get(
    "/crypto/cbom",
    responses=responses_for(422, 429)
    | {
        200: {
            "content": {"application/json": {}, "application/vnd.cyclonedx+json": {}},
            "description": "CBOM `apex-cbom/1` (json) o CycloneDX 1.6 (cyclonedx)",
        }
    },
)
async def export_cbom(
    request: Request,
    principal: AdminDep,
    session: SessionDep,
    formato: Annotated[cbom_cyclonedx.CbomFormat, Query(alias="format")] = "json",
) -> Response:
    """CBOM como descarga: `apex-cbom/1` (por omisión, S6-B3, US-146) o CycloneDX 1.6
    (`?format=cyclonedx`, S10-Q1, US-197). Audita `export` por la puerta registrada (S6-D52) en la
    misma transacción y ANTES del cuerpo; sin puerta, 503 `busy`. Los dos formatos comparten la
    cubeta `cbom-export` y no llevan material ni referencias de llaves (S6-D57)."""
    await enforce_user_limit(request, "cbom-export", principal.user_id)
    escritor = _audit_writer
    if escritor is None:
        raise DatabaseBusy()
    settings = request.app.state.settings
    reloj = current_clock()
    llaves = await inventory.all_keys(session)
    resumen = await inventory.summary(session)
    cbom = cbom_cyclonedx.render_cbom(
        formato,
        llaves,
        app_version=settings.APP_VERSION,
        generated_at=reloj.now_utc(),
        serial=uuid4(),
        provider=resumen.provider,
        tls_declared=bool(settings.APEX_DOMAIN),
    )
    await escritor(
        session,
        action="export",
        table_name="crypto.crypto_keys",
        record_id=None,
        before=None,
        after={"count": len(llaves), "format": cbom.audit_format},
        user_id=principal.user_id,
    )
    return file_download(
        cbom.body,
        filename=f"apex-cbom-{reloj.today_bogota().isoformat()}.{cbom.extension}",
        media_type=cbom.media_type,
    )


@router.post(
    "/crypto/keys/{key_id}/rotate",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RotationStartedOut,
    responses=responses_for(404, 409, 422, 429),
)
async def rotate_crypto_key(
    request: Request, key_id: UUID, body: RotateIn, principal: AdminDep, session: SessionDep
) -> RotationStartedOut:
    """Rota la llave `key_id` desde la pantalla (S6-R1, US-145; S6-D121).

    En UNA transacción: el job `running`, la anterior a `decrypt_only`, la nueva `active` y la fila
    `update` de auditoría (sin material). Se confirma con `commit` explícito ANTES de lanzar la
    tarea (el commit de `get_session` llega después de retornar y la tarea no debe adelantarse).
    Un rotador por proceso (`ROTATION_SLOTS`): si ya hay uno, 409 `rotation_running`."""
    await enforce_user_limit(request, "keys-rotate", principal.user_id)
    await enforce_user_limit(request, "keys-rotate-hour", principal.user_id)
    motivo = inventory.validate_rotation_request(body.reason, body.confirm)
    escritor = _audit_writer
    if escritor is None:
        raise DatabaseBusy()
    if not rotate_job.try_claim_slot():
        raise ConflictError("rotation_running", "Ya hay una rotación en curso en este proceso.")
    try:
        inicio = await inventory.start_from_screen(
            session, key_id, reason=motivo, by=principal.user_id
        )
        if inicio.resumed:  # la llave no cambia: el rastro es el evento y el job (sin material)
            registro, despues = inicio.new_key_id, {"event": "resume", "job_id": str(inicio.job_id)}
        else:
            registro = inicio.previous_key_id
            despues = {"reason": motivo, "data_class": inicio.data_class, "state": "decrypt_only"}
        await escritor(
            session,
            action="update",
            table_name="crypto.crypto_keys",
            record_id=registro,
            before=None,
            after=despues,
            user_id=principal.user_id,
        )
        await session.commit()
    except BaseException:
        rotate_job.release_slot()
        raise
    rotate_job.track(request.app.state, rotate_job.launch(db.get_sessionmaker(), inicio.job_id))
    return RotationStartedOut(
        job_id=inicio.job_id, new_key_id=inicio.new_key_id, previous_key_id=inicio.previous_key_id
    )
