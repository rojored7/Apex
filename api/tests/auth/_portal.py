"""Ayudas de las pruebas de la cuenta de portal (S10-A3, US-185)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.auth import service
from app.modules.auth.schemas import PortalAccountOut
from tests.factories.members import make_member

FRONT = "http://localhost"
CORREO = "socia.portal@correo.co"


async def socio_con_correo(
    session: AsyncSession, correo: str | None = CORREO, **cambios: Any
) -> UUID:
    """Un socio vivo con ese correo cifrado (o sin correo si `correo` es `None`)."""
    socio = await make_member(session, email=correo, phone=None, document=_documento(), **cambios)
    return socio.id


def _documento() -> str:
    from tests.factories.members import unique_document

    return unique_document()


async def crear_cuenta(
    session: AsyncSession, member_id: UUID, admin_id: UUID, *, settings: Any = None
) -> PortalAccountOut:
    with actor_scope(admin_id):
        return await service.create_portal_account(
            session, member_id, by=admin_id, front_base_url=FRONT, settings=settings
        )


async def fila_cuenta(session: AsyncSession, user_id: UUID) -> dict[str, Any]:
    fila = (
        (
            await session.execute(
                text(
                    "SELECT email, email_cipher, email_idx, password_hash, role, member_id, "
                    "tokens_valid_after FROM auth.users WHERE id = :id"
                ),
                {"id": user_id},
            )
        )
        .mappings()
        .one()
    )
    return dict(fila)
