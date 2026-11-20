"""Apoyo de las pruebas de validar y descartar (S10-C2): el envío de un socio del portal."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.results import service
from app.modules.results.schemas import ResultOut, SubmitIn
from tests.factories.users import make_user
from tests.results._apoyo import Escena


async def enviar_pendiente(session: AsyncSession, e: Escena, **cambios: Any) -> ResultOut:
    """El envío del socio (`pending`, origen `portal`) sobre la escena."""
    usuario = await session.scalar(
        text("SELECT id FROM auth.users WHERE member_id = :m AND deleted_at IS NULL"),
        {"m": e.socio_id},
    )
    if usuario is None:
        usuario = (await make_user(session, role="member", member_id=e.socio_id)).id
    cuerpo: dict[str, Any] = {"wod_id": e.wod_id, "level": "rx", "seconds": 300}
    cuerpo.update(cambios)
    with actor_scope(usuario):
        return await service.submit_result(
            session, e.socio_id, SubmitIn.model_validate(cuerpo), by=usuario
        )
