"""Esquemas de salida del portal del socio (S10-B1; S10-D29, S10-P6).

TODA salida del portal se define aquí por proyección explícita campo a campo desde las de los
módulos dueños: ningún esquema hereda de otro módulo ni lo reexporta, y ninguno lleva `member_id`,
`membership_id`, ids de usuario, quién registró, validó o anuló, ni motivos internos
(`tests/architecture/test_portal_schemas_clean.py`). El socio nunca se manda por el cliente.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.core.validators import EmailAddress, SafeText

MeStatus = Literal["none", "pending_payment", "active", "expiring", "expired", "frozen"]
"""Estado del socio en el inicio: el de su membresía vigente o `none` si no tiene."""
MePlanStatus = Literal["pending_payment", "active", "expiring", "expired", "frozen"]

PAYMENT_METHOD_STATUSES: Final = ("expired", "expiring")
"""Estados en los que el inicio trae los medios de pago (para renovar)."""


class MePlanOut(BaseModel):
    """Una membresía vista por su dueño. `paid_cop` solo viene en `pending_payment`."""

    plan_name: str
    status: MePlanStatus
    start_date: date
    end_date: date
    classes_remaining: int | None
    agreed_price_cop: int
    paid_cop: int | None


class MeLastPaymentOut(BaseModel):
    amount_cop: int
    method: str
    paid_at: datetime


class MePaymentOut(BaseModel):
    """Un pago propio en la lista de Pagos (S10-B2, US-188; S10-D13). `voided` marca «Anulado»:
    el motivo y quién registró o anuló nunca viajan, y un anulado no tiene recibo."""

    id: UUID
    paid_at: datetime
    amount_cop: int
    method: str
    reference: str | None
    voided: bool
    plan_name: str


class MePaymentMethodOut(BaseModel):
    code: str
    label: str
    hint: str


class MeWodBriefOut(BaseModel):
    """El WOD de hoy en el inicio: solo título y tipo de marca."""

    title: str
    score_type: str


class MeMarkOut(BaseModel):
    """La marca propia del socio en el WOD de hoy y su estado."""

    level: str
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
    status: str


class MeSummaryOut(BaseModel):
    first_name: str
    status: MeStatus
    membership: MePlanOut | None
    future_membership: MePlanOut | None
    balance_cop: int | None
    last_payment: MeLastPaymentOut | None
    payment_methods: list[MePaymentMethodOut]
    wod_today: MeWodBriefOut | None
    my_result: MeMarkOut | None


class MeWodMovementOut(BaseModel):
    movement_name: str
    position: int
    reps: str
    load_rx_m_g: int | None
    load_rx_f_g: int | None
    notes: str
    is_primary: bool


class MeWodOut(BaseModel):
    """El WOD de hoy completo, sin `result_count` ni ids de movimiento."""

    id: UUID
    date: date
    title: str
    score_type: str
    time_cap_s: int | None
    description: str
    benchmark_id: UUID | None
    benchmark_name: str | None
    movements: list[MeWodMovementOut]


# S10-B3 (US-191 CA1): progreso del socio. Proyección campo a campo de las lecturas de `athletes`
# sin quién registró, invalidación, id de resultado ni origen del intento.

MeRecordKind = Literal["rm", "benchmark"]
MeLevel = Literal["rx", "rx_plus", "scaled"]


class MeRecordOut(BaseModel):
    """Un récord propio vigente. `is_current`: el mejor de su movimiento o benchmark."""

    id: UUID
    kind: MeRecordKind
    movement_id: UUID | None
    movement_name: str | None
    benchmark_id: UUID | None
    benchmark_name: str | None
    score_type: str | None
    value_g: int | None
    level: MeLevel | None
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
    achieved_on: date
    source: Literal["manual", "derived"]
    wod_id: UUID | None
    is_current: bool


class MeRmOut(BaseModel):
    """El RM vigente de un movimiento (gramos)."""

    movement_id: UUID
    movement_name: str | None
    record_id: UUID
    value_g: int
    source: Literal["manual", "derived"]
    achieved_on: date


class MeScoreOut(BaseModel):
    level: MeLevel
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool


class MeBenchmarkRowOut(BaseModel):
    benchmark_id: UUID
    name: str
    score_type: str
    attempts: int
    best: MeScoreOut
    last_on: date


class MeAttemptOut(MeScoreOut):
    wod_id: UUID
    wod_date: date
    is_best: bool
    level_changed: bool


class MeBenchmarkSeriesOut(BaseModel):
    benchmark_id: UUID
    name: str
    score_type: str
    attempts: list[MeAttemptOut]
    truncated: bool


# Medidas del socio (S10-B4; US-191 CA2 a CA4; S10-D31) ------------------------------------


class MeMetricIn(BaseModel):
    """Alta de una medida propia: SOLO fecha, peso en gramos enteros y notas (S10-P11). Estatura,
    grasa corporal, `member_id` o cualquier otra clave dan 422; el rango y la fecha futura los
    valida `athletes.validate_metric`."""

    model_config = ConfigDict(extra="forbid")

    measured_on: date
    weight_g: int = Field(strict=True)
    notes: SafeText | None = None


class MeMetricOut(BaseModel):
    """Una medida en claro del propio socio. Excepción anotada de las listas sin campos sensibles
    (`test_list_rows_without_sensitive_fields`): la lectura deja una fila `reveal` por petición.
    `notes` puede ser texto que escribió el personal sobre él (L-6): es su dato."""

    measured_on: date
    weight_g: int | None
    height_cm: int | None
    body_fat_pct: int | None
    notes: str | None
    recorded_by_me: bool


class MeMetricCreatedOut(BaseModel):
    """Acuse del alta: no repite los valores."""

    measured_on: date
    has_weight: bool
    has_notes: bool
    recorded_by_me: bool


# Resultados del socio (S10-C1; US-189; S10-D32) --------------------------------------------

MeResultStatus = Literal["pending", "validated", "rejected"]
MeRejectReason = Literal["marca_incorrecta", "no_asistio", "duplicado", "otro"]


class MeResultRow(BaseModel):
    """Un resultado propio vigente o su último envío descartado. `pending` se muestra «Por validar»;
    `rejected` lleva el motivo de la lista cerrada (M-5). Sin quién lo registró, validó ni descartó,
    sin sesión ni origen."""

    id: UUID
    wod_id: UUID
    wod_title: str
    wod_date: date
    score_type: str
    level: MeLevel
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
    status: MeResultStatus
    reject_reason: MeRejectReason | None


class MeEmergencyContactIn(BaseModel):
    """Contacto de emergencia que escribe el socio (S10-D1, US-192)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: SafeText = Field(min_length=1, max_length=100)
    phone: SafeText = Field(min_length=1, max_length=30)
    relationship: SafeText | None = Field(default=None, max_length=50)


class MeProfilePatch(BaseModel):
    """`PATCH /me` (S10-D1, US-192, Q24; M-2): SOLO `phone`, `email` y `emergency_contact`. Toda
    otra clave (`document`, nombres, `sex`, `birth_date`, `member_id`, `data_consent`...) da 422 con
    su `field`. `model_fields_set` distingue "no enviado" de `null` (borrar el dato)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone: SafeText | None = Field(default=None, max_length=30)
    email: EmailAddress | None = None
    emergency_contact: MeEmergencyContactIn | None = None


class MeEmergencyContactOut(BaseModel):
    name: str
    phone: str
    relationship: str | None = None


class MeProfileOut(BaseModel):
    """Los datos propios (S10-D1, US-192; M-3). `document` va ENMASCARADO en memoria; en claro solo
    teléfono, correo, contacto de emergencia y `birth_date`. Sin ids ni el correo de acceso (P5).
    Excepción anotada de las salidas sin campos sensibles: la lectura deja una fila `reveal`."""

    first_name: str
    last_name: str
    sex: str | None
    document_type: str
    document: str | None
    birth_date: date | None
    phone: str | None
    email: str | None
    emergency_contact: MeEmergencyContactOut | None
    member_since: datetime
    data_consent_at: datetime | None


# S10-D2 (US-194, S10-D36; M-6, L-2) -----------------------------------------------------------


class MePushKeysIn(BaseModel):
    """Llaves de la suscripción (`PushSubscription.toJSON().keys`)."""

    model_config = ConfigDict(extra="forbid")

    p256dh: str = Field(min_length=1, max_length=128, repr=False)
    auth: str = Field(min_length=1, max_length=64, repr=False)


class MePushSubscriptionIn(BaseModel):
    """`POST /me/push-subscription`: `{endpoint, keys}`. La forma y el anfitrión los decide el
    dominio (M-6, 422 `field = endpoint`); aquí solo un tope de tamaño. Sin `repr` de secretos."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(min_length=1, max_length=2048, repr=False)
    keys: MePushKeysIn


class MePushSubscriptionOut(BaseModel):
    """201 si se creó y 200 si ya existía igual. Nunca repite el `endpoint` ni las llaves."""

    created: bool


class MePushUnsubscribeIn(BaseModel):
    """`DELETE /me/push-subscription`: el `endpoint` a dar de baja."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(min_length=1, max_length=2048, repr=False)


class MePushPublicKeyOut(BaseModel):
    """La llave pública VAPID (no es secreta)."""

    public_key: str


# S10-D3 (US-193; S10-D37) ---------------------------------------------------------------------

MeChannelName = Literal["email", "whatsapp_link", "push"]
"""Canales que el socio elige. Telegram es solo del equipo (N-34): no está."""


class MeChannelIn(BaseModel):
    """`PATCH /me/channels`: un canal y si se activa. Cuerpo cerrado: sin `member_id`."""

    model_config = ConfigDict(extra="forbid")

    channel: MeChannelName
    active: StrictBool


class MeChannelOut(BaseModel):
    """Un canal: la preferencia con su valor por defecto (`active`) y si rige hoy (`effective`)."""

    channel: MeChannelName
    active: bool
    effective: bool


class MeChannelsOut(BaseModel):
    """`GET` y `PATCH /me/channels`. `push` solo aparece con una suscripción viva; sin
    autorización de datos (`has_consent` falso) ningún canal rige y el socio debe pedirla en el
    box (S10-D15)."""

    channels: list[MeChannelOut]
    has_consent: bool


class MeNotificationOut(BaseModel):
    """Un aviso recibido (solo `sent`). Sin estado, motivo, error, regla ni membresía."""

    id: UUID
    target_date: date
    channel: Literal["email", "whatsapp_link", "push"]
    sent_at: datetime | None
    body: str
