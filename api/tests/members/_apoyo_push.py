"""Ayudas de las pruebas de suscripciones push (S10-D2). Las cadenas son sintéticas."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.members.schemas import PushSubscriptionData

TABLA = "members.push_subscriptions"
P256DH = "B" + "p" * 86
AUTH = "a" * 22
OTRAS = ("C" + "q" * 86, "b" * 22)


def endpoint(n: int | str = 0) -> str:
    return f"https://fcm.googleapis.com/fcm/send/suscripcion-{n}"


def datos(
    n: int | str = 0, *, llaves: tuple[str, str] = (P256DH, AUTH), agente: str | None = None
) -> PushSubscriptionData:
    return PushSubscriptionData(
        endpoint=endpoint(n), p256dh=llaves[0], auth=llaves[1], user_agent=agente
    )


async def filas(session: AsyncSession, member_id: UUID | None = None) -> list[dict[str, Any]]:
    consulta = f"SELECT * FROM {TABLA}"  # noqa: S608
    parametros: dict[str, Any] = {}
    if member_id is not None:
        consulta += " WHERE member_id = :m"
        parametros["m"] = member_id
    resultado = await session.execute(text(consulta + " ORDER BY created_at, id"), parametros)
    return [dict(f) for f in resultado.mappings().all()]


async def vivas(session: AsyncSession, member_id: UUID) -> list[dict[str, Any]]:
    return [f for f in await filas(session, member_id) if f["disabled_at"] is None]


async def auditoria(session: AsyncSession, member_id: UUID) -> list[dict[str, Any]]:
    consulta = text(
        "SELECT * FROM audit.audit_log WHERE table_name = :t AND subject_member_id = :m "
        "ORDER BY seq"
    )
    resultado = await session.execute(consulta, {"t": TABLA, "m": member_id})
    return [dict(f) for f in resultado.mappings()]
