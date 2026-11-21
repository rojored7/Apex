"""Mis datos del socio (S10-D1, US-192, Q24; M-2, M-3, M-9): archivo privado de `members`.

Solo lo importa `members`; los demás módulos llegan por la fachada `members/service.py`.

- `get_own(session, member_id, *, by, ip) -> OwnProfile`: los datos del socio. El documento sale
  ENMASCARADO en memoria (se descifra con el propósito `mask`, como la ficha, y nunca con `reveal`;
  M-3); teléfono, correo, contacto de emergencia y fecha de nacimiento van en claro, cada uno por la
  única puerta `detail._decrypt_fields` con propósito `reveal` (una fila `decrypt` por campo no
  nulo). Deja UNA fila `reveal` con `after = {fields, ip}` (sin valores) en la misma transacción.
  Un socio inexistente o dado de baja da `MemberNotFound`. Sin evento ni `commit()`.
- `update_own(session, member_id, data, *, by) -> None`: cambia solo `OWN_EDITABLE_FIELDS`. Segunda
  barrera de la lista blanca (la primera es el `extra="forbid"` del portal): comprueba
  `set(campos) <= OWN_EDITABLE_FIELDS` ANTES de tocar la base, arma el `MemberPatch` campo a campo
  (nunca con `model_dump`) y llama a `changes.apply_update` con `role="member"`, que recifra,
  reindexa, valida y no escribe sin cambio efectivo. No relee la ficha (M-9).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.modules.members.changes import apply_update
from app.modules.members.detail import (
    MASK_PURPOSE,
    MEMBERS_TABLE,
    REVEAL_PURPOSE,
    _decrypt_fields,
    _revelado,
)
from app.modules.members.exceptions import MemberFieldForbidden, MemberNotFound
from app.modules.members.models import Member
from app.modules.members.rules import MEMBER_ROLE, OWN_EDITABLE_FIELDS, mask
from app.modules.members.schemas import EmergencyContactOut, MemberPatch, OwnPatch, OwnProfile

logger = logging.getLogger("app.members")

# Los cuatro campos que el socio ve en claro, en el orden alfabético de la auditoría.
_CLAROS: Final[tuple[str, ...]] = ("birth_date", "email", "emergency_contact", "phone")


def _texto(claro: object) -> str | None:
    revelado = _revelado(claro)
    return revelado if isinstance(revelado, str) else None


def _contacto(claro: object) -> EmergencyContactOut | None:
    revelado = _revelado(claro)
    return revelado if isinstance(revelado, EmergencyContactOut) else None


async def get_own(session: AsyncSession, member_id: UUID, *, by: UUID, ip: str) -> OwnProfile:
    """Los datos propios (ver el docstring del módulo): documento enmascarado, el resto en claro."""
    socio = await session.scalar(select(Member).where(Member.id == member_id))
    if socio is None or socio.deleted_at is not None:
        raise MemberNotFound()
    documento = _decrypt_fields(socio, ["document"], MASK_PURPOSE).get("document")
    claros = _decrypt_fields(socio, _CLAROS, REVEAL_PURPOSE)
    await audit.record(
        session,
        action="reveal",
        table_name=MEMBERS_TABLE,
        record_id=socio.id,
        before=None,
        after={"fields": [c for c in _CLAROS if c in claros], "ip": ip},
        subject_member_id=socio.id,
    )
    logger.info(
        "members: datos propios revelados",
        extra={"user_id": str(by), "fields_count": len(claros)},
    )
    nacimiento = claros.get("birth_date")
    return OwnProfile(
        first_name=socio.first_name,
        last_name=socio.last_name,
        sex=socio.sex,
        document_type=socio.document_type,
        document=mask("document", documento, document_type=socio.document_type),
        birth_date=nacimiento if isinstance(nacimiento, date) else None,
        phone=_texto(claros.get("phone")),
        email=_texto(claros.get("email")),
        emergency_contact=_contacto(claros.get("emergency_contact")),
        member_since=socio.created_at,
        data_consent_at=socio.data_consent_at,
    )


async def update_own(session: AsyncSession, member_id: UUID, data: OwnPatch, *, by: UUID) -> None:
    """Cambia teléfono, correo o contacto de emergencia del propio socio (ver el docstring)."""
    campos = frozenset(data.model_fields_set)
    ajenos = sorted(campos - OWN_EDITABLE_FIELDS)
    if ajenos:
        raise MemberFieldForbidden(ajenos[0])
    valores: dict[str, Any] = {campo: getattr(data, campo) for campo in sorted(campos)}
    await apply_update(session, member_id, MemberPatch(**valores), role=MEMBER_ROLE)
    logger.info(
        "members: datos propios actualizados",
        extra={"user_id": str(by), "own_fields": sorted(campos)},
    )
