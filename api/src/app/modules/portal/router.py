"""Router del portal del socio (S10-B1; US-187, S10-D29). Plano (S2-D3).

Toda ruta depende de `OwnerDep` (`require_member`: solo rol `member` con socio vivo; admin y coach
403, sin sesión 401): el `member_id` sale del `Principal`, nunca del cliente, y ningún parámetro ni
cuerpo lo lleva. Todas con `Cache-Control: no-store`.
- `GET /me/summary`: el inicio (`MeSummaryOut`); cubeta `portal-read`.
- `GET /me/wod-today`: el WOD de hoy (`MeWodOut`) o `null`; cubeta `portal-read`.
`GET /wods/today` NO se abre al socio.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.core.db import SessionDep
from app.core.errors import responses_for
from app.core.http import no_store
from app.core.ratelimit import enforce_user_limit
from app.core.security import OwnerDep
from app.modules.portal import service
from app.modules.portal.schemas import MeSummaryOut, MeWodOut

router = APIRouter(
    tags=["portal"], dependencies=[Depends(no_store)], responses=responses_for(401, 403, 429)
)

Session = SessionDep


@router.get("/me/summary", response_model=MeSummaryOut)
async def my_summary(request: Request, owner: OwnerDep, session: Session) -> MeSummaryOut:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.summary_for(session, owner)


@router.get("/me/wod-today", response_model=MeWodOut | None)
async def my_wod_today(request: Request, owner: OwnerDep, session: Session) -> MeWodOut | None:
    await enforce_user_limit(request, "portal-read", owner.user_id)
    return await service.wod_today(session, owner)
