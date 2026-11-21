"""Ayudas de las pruebas del canal push (S10-D6). Nada sale a internet: el canal de verdad se
sustituye por `CanalPushFalso` o se monta sobre un adaptador de `requests` en memoria."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any, Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto.vapid import generate_vapid_pair
from app.modules.members.models import Member, PushSubscription
from app.modules.notifications.channels.base import ChannelPayload, ChannelResult
from app.modules.notifications.models import Notification, NotificationRule
from app.modules.settings.service import update_section
from tests.factories.members import make_push_subscription
from tests.factories.notifications import SOON, make_notification, make_rule, make_template
from tests.notifications._apoyo_avisos import HOY, canales, socio

Fabrica = async_sessionmaker[AsyncSession]

OK: Final = ChannelResult(ok=True)
MUERTA: Final = ChannelResult(ok=False, error_code="invalid_recipient")
RECHAZADA: Final = ChannelResult(ok=False, error_code="refused")
CANALES_PUSH: Final[dict[str, Any]] = {
    "email": {"enabled": False, "sender_name": "APEX", "reply_to": None},
    "whatsapp": {"enabled": False, "country_code": "57"},
    "telegram": {"enabled": False},
    "push": {"enabled": True, "send_interval_s": 300},
}


@dataclass
class CanalPushFalso:
    """`NotificationChannel` de prueba. `por_endpoint` programa el resultado de cada destino
    (por omisión `OK`); `lanzar` es una excepción que `send` lanza siempre."""

    por_endpoint: dict[str, ChannelResult] = field(default_factory=dict)
    configured: bool = True
    lanzar: BaseException | None = None
    enviados: list[ChannelPayload] = field(default_factory=list)
    name: str = "push"

    async def send(self, payload: ChannelPayload) -> ChannelResult:
        self.enviados.append(payload)
        if self.lanzar is not None:
            raise self.lanzar
        return self.por_endpoint.get(payload.to, OK)


def par_de_llaves() -> tuple[str, str]:
    """`(p256dh, auth)` válidos para `pywebpush`: un punto P-256 real y 16 bytes aleatorios."""
    return generate_vapid_pair().public, secrets.token_urlsafe(16)


async def habilitar_push(fabrica: Fabrica, version: int = 0) -> None:
    async with fabrica() as sesion:
        with actor_scope(SYSTEM_USER_ID):
            await update_section(sesion, "channels", CANALES_PUSH, version, SYSTEM_USER_ID)
            await sesion.commit()


async def socio_con_push(
    fabrica: Fabrica, *, suscripciones: int = 1, preferencia: bool = True, **cambios: Any
) -> tuple[Member, list[PushSubscription]]:
    """Socio consentido con `suscripciones` vivas y la preferencia `push` activa."""
    consentido = cambios.pop("consentido", True)
    async with fabrica() as sesion:
        miembro = await socio(sesion, **cambios)
        subs = [
            await make_push_subscription(sesion, member_id=miembro.id) for _ in range(suscripciones)
        ]
        if suscripciones and preferencia:
            await canales(sesion, miembro, push=True)
        if not consentido:  # la autorización se revoca DESPUÉS de activar el canal
            await sesion.execute(
                text("UPDATE members.members SET data_consent_at = NULL WHERE id = :i"),
                {"i": miembro.id},
            )
            await sesion.commit()
        return miembro, subs


async def regla_push(fabrica: Fabrica, **cambios: Any) -> NotificationRule:
    async with fabrica() as sesion:
        plantilla = await make_template(sesion, name=SOON)
        return await make_rule(sesion, plantilla, **{"channel": "push", **cambios})


async def aviso_push(
    fabrica: Fabrica, regla: NotificationRule, miembro: Member, **cambios: Any
) -> Notification:
    valores: dict[str, Any] = {
        "member_id": miembro.id,
        "channel": "push",
        "target_date": HOY,
        "rendered_subject": "Tu membresía vence pronto",
        "rendered_body": "Hola Lucía, tu plan Mensual vence el 24 oct 2026 (en 3 días).",
        **cambios,
    }
    async with fabrica() as sesion:
        return await make_notification(sesion, regla, **valores)


async def suscripciones_de(fabrica: Fabrica, member_id: UUID) -> list[dict[str, Any]]:
    async with fabrica() as sesion:
        filas = await sesion.execute(
            text(
                "SELECT id, disabled_at, disabled_reason FROM members.push_subscriptions "
                "WHERE member_id = :m ORDER BY created_at, id"
            ),
            {"m": member_id},
        )
        return [dict(f) for f in filas.mappings()]
