"""Esquemas de membresías (S3-B1, US-084; D4, D16).

- `SellMembershipIn`: `plan_id`, `start_date` opcional (hoy si falta; con `renew` se descarta),
  `renew` (`StrictBool`; S3-B6 quita el validador provisional de B1 que respondía 422) y
  `first_payment` opcional, que desde B4 es `payments.schemas.PaymentIn` (D4: una sola fuente
  de validadores; el 422 de forma sale con `field="first_payment.<campo>"`).
  `extra="forbid"`: el cliente nunca fija `agreed_price_cop` (D16).
- `MembershipOut` y `SellMembershipOut` (`first_payment_id`: el pago registrado con la venta, o
  nulo).
- `FreezeIn` (S3-B2: `frozen_from` y `frozen_to`, `extra="forbid"`) y `FreezeOut` (`id`,
  `frozen_from`, `frozen_to`, `days`, `created_at`).
- `CancelMembershipIn(reason)` (S3-B6, US-090; D17, M-7; `extra="forbid"`): `reason` es
  `SafeText` (NFC, recortado, sin `Cc`/`Cf`, con algo visible) con un tope previo holgado de
  `CANCEL_REASON_INPUT_MAX` (2000) caracteres antes de normalizar (como S3-D83); el largo de 5 a
  500 tras recortar lo decide `rules.normalize_cancel_reason` en `cancel`, con el mismo 422
  `validation_error` en `reason`. La respuesta es `MembershipOut`.
- `RenewalPreviewOut(start_date, end_date, agreed_price_cop, current_end_date)` (S3-B6, US-088):
  lo que crearía la renovación; `current_end_date` es el fin de la vigente (con la extensión por
  congelación) o nulo si no hay.
- Contratos para otros módulos (dataclasses, nunca el ORM): `MembershipRef` (lo que `refs_for`
  devuelve por id de membresía). `PaymentTarget` (B1) se quitó en la revisión de Fase 4 del
  Sprint 3 (PL2): el gate de pagos es `payments.service.MembershipPayability` desde B4.
- PM5 de la revisión de Fase 4 del Sprint 3: `status` de `MembershipOut` y `MembershipRow` es el
  enum `MembershipStatus` (el OpenAPI lo publica con sus seis valores; antes era `string`).
- S3-B7 (US-091, US-092; D18, L-9, M-4): `MembershipListQuery` (filtros de `GET /memberships`:
  `status` texto separado por comas de hasta `STATUS_FILTER_MAX_LENGTH` (100) caracteres, que
  valida `rules.parse_status_filter`; `q`; `plan_id` y `member_id` como `UUID`; `ends_from` y
  `ends_to`; `extra="forbid"`), `MembershipRow` (fila de la lista con `paid_cop` y el estado
  EFECTIVO; sin congelaciones), `MembershipSummaryOut` (los cinco enteros de US-092) y
  `MemberMembership` (dataclass: el estado del socio y la membresía que lo decide, contrato de
  `status_for` para `members`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Final
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from app.core.pagination import MAX_SEARCH_LENGTH
from app.core.validators import check_visible_text
from app.modules.memberships.rules import CANCEL_REASON_MAX, MembershipStatus, ResolvedStatus
from app.modules.payments.schemas import PaymentIn


class SellMembershipIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    start_date: date | None = None
    renew: StrictBool = False
    first_payment: PaymentIn | None = None


CANCEL_REASON_INPUT_MAX: Final = 4 * CANCEL_REASON_MAX
"""Tope holgado de entrada del motivo de anulación (2000), antes de NFC y recorte (S3-D83)."""


class CancelMembershipIn(BaseModel):
    """Cuerpo de `POST /memberships/{membership_id}/cancel` (S3-B6)."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[
        str,
        StringConstraints(max_length=CANCEL_REASON_INPUT_MAX),
        AfterValidator(check_visible_text),
    ]


class RenewalPreviewOut(BaseModel):
    """Vista previa de la renovación (S3-B6): lo mismo que `sell(..., renew=True)` crearía."""

    start_date: date
    end_date: date
    agreed_price_cop: int
    current_end_date: date | None


class FreezeIn(BaseModel):
    """Cuerpo de `POST /memberships/{membership_id}/freeze` (S3-B2, D14). Sin `reason`: la tabla
    no tiene motivo (el modal del diseño lo pinta; el front lo omite con `// DESIGN-GAP:`). Las
    fechas invertidas no se rechazan aquí: las valida `rules.apply_freeze` después del estado
    (422 `validation_error` con `field="frozen_to"`)."""

    model_config = ConfigDict(extra="forbid")

    frozen_from: date
    frozen_to: date


class FreezeOut(BaseModel):
    """Una congelación de la membresía (S3-B2, D14)."""

    id: UUID
    frozen_from: date
    frozen_to: date
    days: int
    created_at: datetime


class MembershipOut(BaseModel):
    id: UUID
    member_id: UUID
    member_name: str
    plan_id: UUID
    plan_name: str
    agreed_price_cop: int
    paid_cop: int
    start_date: date
    end_date: date
    classes_total: int | None
    classes_remaining: int | None
    status: MembershipStatus
    freezes: list[FreezeOut]
    cancel_reason: str | None
    cancelled_at: datetime | None
    created_at: datetime


class SellMembershipOut(MembershipOut):
    first_payment_id: UUID | None


@dataclass(frozen=True, slots=True)
class MembershipRef:
    """Nombre del socio, plan y fechas de una membresía (contrato de `refs_for`; D26)."""

    member_id: UUID
    member_first_name: str
    member_last_name: str
    plan_name: str
    start_date: date
    end_date: date


# Listas, resumen y estado del socio (S3-B7) ---------------------------------------------------

STATUS_FILTER_MAX_LENGTH: Final = 100
"""Tope del texto de `status` en `GET /memberships` (L-9)."""


class MembershipListQuery(BaseModel):
    """Filtros de `GET /memberships` (S3-B7, D18). Las reglas que dependen de "hoy" (rango de
    fechas, M-4) y el texto de `status` (`rules.parse_status_filter`) las aplica `queries.list`."""

    model_config = ConfigDict(extra="forbid")

    status: str | None = Field(default=None, max_length=STATUS_FILTER_MAX_LENGTH)
    q: str | None = Field(default=None, max_length=MAX_SEARCH_LENGTH)
    plan_id: UUID | None = None
    member_id: UUID | None = None
    ends_from: date | None = None
    ends_to: date | None = None


class MembershipRow(BaseModel):
    """Una fila de `GET /memberships` (S3-B7, D18): `status` es el estado EFECTIVO (D5)."""

    id: UUID
    member_id: UUID
    member_name: str
    plan_id: UUID
    plan_name: str
    agreed_price_cop: int
    paid_cop: int
    start_date: date
    end_date: date
    classes_total: int | None
    classes_remaining: int | None
    status: MembershipStatus


class MembershipSummaryOut(BaseModel):
    """`GET /memberships/summary` (US-092): socios no dados de baja por estado resuelto."""

    # Inmutable: la caché de proceso da la misma instancia a todos (LOW-2 de la revisión de B7).
    model_config = ConfigDict(frozen=True)

    active: int
    expiring: int
    expired: int
    frozen: int
    pending_payment: int


@dataclass(frozen=True, slots=True)
class MemberMembership:
    """Estado de membresía de un socio y la membresía que lo decide (contrato de `status_for`)."""

    status: ResolvedStatus
    plan_id: UUID
    plan_name: str
    end_date: date
    # S7-R2 (US-163, S7-D15): las clases que quedan de la membresía que decide; `None` si no es
    # una tiquetera. Aditivo y al final: los constructores existentes no lo pasan.
    classes_remaining: int | None = None


@dataclass(frozen=True, slots=True)
class NotificationCandidate:
    """Una membresía candidata a aviso (S5-B7, S5-D26; contrato de `notification_candidates`):
    solo ids, fechas y el nombre del plan. Ni el nombre del socio ni sus datos de contacto: los
    trae `notifications` por lote de `members.service`."""

    member_id: UUID
    membership_id: UUID
    end_date: date
    plan_name: str


@dataclass(frozen=True, slots=True)
class MemberPlan:
    """Una membresía del socio para el portal (S10-B1, US-187): solo lo que él ve, sin ids.
    `paid_cop` solo se calcula en `pending_payment` (la única que lo necesita para el saldo); en
    las demás es `None`."""

    plan_name: str
    status: MembershipStatus
    start_date: date
    end_date: date
    classes_remaining: int | None
    agreed_price_cop: int
    paid_cop: int | None


@dataclass(frozen=True, slots=True)
class MemberPlans:
    """Contrato de `current_and_future` (S10-B1): la membresía que decide el estado del socio
    (`current`: vigente, pendiente de pago o vencida) y la próxima (`future`: futura o renovación
    pendiente de pago). Cada una puede faltar."""

    current: MemberPlan | None
    future: MemberPlan | None
