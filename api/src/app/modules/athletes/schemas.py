"""Esquemas HTTP de `athletes` (S9-A1, US-178; contrato del blueprint §3, rutas 1 y 2).

`MetricIn` (`extra="forbid"`): enteros estrictos (gramos, centímetros, porcentaje; S9-D3). Los
RANGOS (peso 20000..400000, estatura 50..250, grasa 1..75, notas 1..500) y la fecha (de 2000 a hoy
en Bogotá) los valida `rules.validate_metric` (una sola fuente, también para los servicios que
llaman sin HTTP) y salen como 422 con `field`. `MetricOut` nunca trae un valor: solo las marcas
`has_*` (la lista no descifra).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.validators import SafeText

WeightGrams = Annotated[int, Field(strict=True, description="Gramos, 20000 a 400000.")]
HeightCm = Annotated[int, Field(strict=True, description="Centímetros, 50 a 250.")]
BodyFatPct = Annotated[int, Field(strict=True, description="Porcentaje entero, 1 a 75.")]


class MetricIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    measured_on: date
    weight_g: WeightGrams | None = None
    height_cm: HeightCm | None = None
    body_fat_pct: BodyFatPct | None = None
    notes: SafeText | None = Field(default=None, description="Texto de 1 a 500 caracteres.")


class MetricOut(BaseModel):
    id: UUID
    measured_on: date
    has_weight: bool
    has_height: bool
    has_body_fat: bool
    has_notes: bool
    recorded_by: UUID
    recorded_by_name: str | None
    voided_at: datetime | None
    created_at: datetime


RevealField = Literal["weight_g", "height_cm", "body_fat_pct", "notes"]
"""Los cuatro campos cifrados de una medición: lo único que `reveal` acepta (S9-D15)."""


class MetricRevealIn(BaseModel):
    """`POST .../metrics/{metric_id}/reveal`: UN campo por petición; claves de más dan 422."""

    model_config = ConfigDict(extra="forbid")

    field: RevealField


class MetricRevealOut(BaseModel):
    """El valor en claro de UN campo (`int` para peso en gramos, estatura en cm y grasa en %;
    `str` para las notas; `None` si el campo está vacío). Viaja solo en esta respuesta, con
    `Cache-Control: no-store`; nunca se guarda ni se registra."""

    field: RevealField
    value: int | str | None


# S9-B1 (US-180; contrato del blueprint §3, rutas 4 y 5) --------------------------------------

RecordKind = Literal["rm", "benchmark"]
RecordLevel = Literal["rx", "rx_plus", "scaled"]
Whole = Annotated[int, Field(strict=True)]


class RecordIn(BaseModel):
    """`POST /athletes/{member_id}/records`: un récord manual. `extra="forbid"` (nada de `capped`,
    `source`, `result_id` ni `invalidated_*`). Los RANGOS y las combinaciones de campos por `kind`
    (RM: `movement_id` y `value_g`; benchmark: `benchmark_id` y `level`) los valida el service y
    salen como 422 con `field`."""

    model_config = ConfigDict(extra="forbid")

    kind: RecordKind
    achieved_on: date
    movement_id: UUID | None = None
    value_g: Whole | None = Field(default=None, description="Gramos, 1 a 1000000 (solo `rm`).")
    benchmark_id: UUID | None = None
    level: RecordLevel | None = None
    seconds: Whole | None = None
    rounds: Whole | None = None
    reps: Whole | None = None
    load_g: Whole | None = None


class RecordOut(BaseModel):
    """Un récord con los nombres del catálogo. `is_current`: el mejor no invalidado de su objetivo
    (movimiento o benchmark) del socio; se calcula por página con UNA consulta."""

    id: UUID
    kind: RecordKind
    movement_id: UUID | None
    movement_name: str | None
    benchmark_id: UUID | None
    benchmark_name: str | None
    score_type: str | None
    value_g: int | None
    level: RecordLevel | None
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
    achieved_on: date
    source: Literal["manual", "derived"]
    result_id: UUID | None
    result_source: Literal["desk", "kiosk"] | None = None
    wod_id: UUID | None
    is_current: bool
    invalidated_at: datetime | None
    invalidated_reason: Literal["superseded", "voided", "manual_error"] | None
    recorded_by: UUID
    recorded_by_name: str | None
    created_at: datetime


# S9-C1 (US-183; contrato del blueprint §3, rutas 8 y 9) --------------------------------------


class ScoreOut(BaseModel):
    """La marca de un intento o la mejor de un benchmark (los campos de `ResultMark`)."""

    level: RecordLevel
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool


class BenchmarkRowOut(BaseModel):
    """Un benchmark en el que el socio tiene al menos un intento vigente y validado."""

    benchmark_id: UUID
    name: str
    score_type: str
    attempts: int
    best: ScoreOut
    last_on: date


class AttemptOut(ScoreOut):
    """Un intento de la serie. `is_best`: exactamente uno por serie (el primero en fecha si hay
    empate, `results.score_key`). `level_changed`: el nivel difiere del intento anterior (el
    primero nunca). `source`: `kiosk` se rotula «Automático (tablet)» en el front (S9-D36, L-4)."""

    result_id: UUID
    wod_id: UUID
    wod_date: date
    source: Literal["desk", "kiosk"]
    is_best: bool
    level_changed: bool


class BenchmarkSeriesOut(BaseModel):
    """La serie de un benchmark: a lo sumo 200 intentos (los más recientes), por fecha
    ascendente; sin intentos, lista vacía. `truncated`: había más intentos que los devueltos;
    entonces `is_best` es el mejor de los intentos MOSTRADOS (S9-D63)."""

    benchmark_id: UUID
    name: str
    score_type: str
    attempts: list[AttemptOut]
    truncated: bool


# S9-C2 (US-184; contrato del blueprint §3, rutas 6 y 7) --------------------------------------


class RmOut(BaseModel):
    """El RM vigente de UN movimiento (kg, en gramos). `movement_name` es `None` solo si el
    movimiento ya no está en el catálogo."""

    movement_id: UUID
    movement_name: str | None
    record_id: UUID
    value_g: int
    source: Literal["manual", "derived"]
    achieved_on: date


class SummaryRecordOut(BaseModel):
    """Un récord VIGENTE reciente del resumen (US-184; pantalla «Récords recientes»): fecha,
    movimiento o benchmark con su nombre, la marca y el origen (`source`: `derived` se rotula
    «automático del WOD»; `wod_id` es el enlace «ver»). Sin quién lo registró ni datos de
    invalidación: el resumen no consulta usuarios ni resultados (M-1 de S9-C2, S9-D64)."""

    id: UUID
    kind: RecordKind
    movement_id: UUID | None
    movement_name: str | None
    benchmark_id: UUID | None
    benchmark_name: str | None
    score_type: str | None
    value_g: int | None
    level: RecordLevel | None
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
    achieved_on: date
    source: Literal["manual", "derived"]
    wod_id: UUID | None


class AthleteSummaryOut(BaseModel):
    """El resumen de la pestaña Atleta. Sin medidas, ni enmascaradas (S9-D16): solo la fecha de
    la última medición vigente y cuántas hay. `recent_records`: los tres récords vigentes más
    recientes. `truncated`: algún tope de lectura se alcanzó (récords vivos o marcas de
    benchmarks); entonces `benchmarks_with_attempts` puede quedar corto y los benchmarks no se
    ofrecen como recientes (no se puede asegurar cuál es el vigente); los RM salen de SQL y no
    dependen del tope."""

    last_metric_on: date | None
    metrics_count: int
    current_rms: int
    benchmarks_with_attempts: int
    recent_records: list[SummaryRecordOut]
    truncated: bool


# S10-B4 (US-191 CA2; S10-D31): las medidas en claro del propio socio -----------------------

MAX_REVEALED_PAGE = 50
"""Tope de la página de medidas en claro (S10-P11): acota las filas de `crypto_ops` y auditoría."""


class OwnMetric(BaseModel):
    """Una medición con sus cuatro valores en claro. Solo la produce `list_metrics_revealed`, que
    audita la lectura; `portal` la proyecta a `MeMetricOut` y descarta el id."""

    id: UUID
    measured_on: date
    weight_g: int | None
    height_cm: int | None
    body_fat_pct: int | None
    notes: str | None
    recorded_by: UUID


@dataclass(frozen=True, slots=True)
class RecordNotice:
    """Lo que `notifications` lee de un récord vivo para armar el texto del push (S10-D8,
    S10-D42): el nombre del movimiento o del benchmark y la marca, nunca datos del socio. No es un
    esquema HTTP: lo entrega `athletes.service.record_notice`."""

    member_id: UUID
    kind: Literal["rm", "benchmark"]
    name: str
    score_type: str | None
    value_g: int | None
    level: str | None
    seconds: int | None
    rounds: int | None
    reps: int | None
    load_g: int | None
    capped: bool
