"""DTO del router de llaves (S6-D13, S6-B1).

Nunca llevan `wrapped_material` ni la referencia interna de las filas `sign`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.crypto.state import CryptoState
from app.core.pagination import Page

OpVerb = Literal[
    "encrypt", "decrypt", "index", "sign", "verify", "wrap", "unwrap", "rotate", "export"
]
JobKind = Literal["rotate", "reencrypt", "migrate_provider", "rewrap", "rewrap_dek"]


class CryptoKeyOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    purpose: Literal["encrypt", "index", "sign", "kem"]
    data_class: str
    algorithm: str
    version: int
    state: Literal["active", "decrypt_only", "retired"]
    provider: Literal["local", "openbao"]
    wrap_algorithm: Literal["A256GCMKW", "transit-aes256-gcm96", "ML-KEM-768", "reference"]
    created_at: datetime
    rotated_at: datetime | None
    age_days: int
    records_count: int | None


class ProviderSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    names: list[str]
    state: CryptoState


class KeysSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_count: int
    operations_today: int
    running_jobs: int
    provider: ProviderSummary


class KeysPage(Page[CryptoKeyOut]):
    """`Page` de llaves más el bloque `summary` (S6-D13)."""

    summary: KeysSummary


class KeysFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    purpose: Literal["encrypt", "index", "sign", "kem"] | None = None
    state: Literal["active", "decrypt_only", "retired"] | None = None
    provider: Literal["local", "openbao"] | None = None
    data_class: str | None = None
    q: str | None = None


class CryptoOpOut(BaseModel):
    """Una fila de la bitácora (S6-D16, S6-B2). Nunca lleva material, referencias ni detalle de
    error del proveedor."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    at: datetime
    user_id: UUID
    verb: OpVerb
    data_class: str | None
    key_id: UUID | None
    key_version: int | None
    record_id: UUID | None
    purpose: str | None
    result: Literal["ok", "error"]
    batch_id: UUID | None
    count: int


class CryptoJobOut(BaseModel):
    """Un trabajo de rotación o recifrado con su avance (S6-D16, S6-B2). Sin el texto `error`."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    kind: JobKind
    data_class: str | None
    status: Literal["pending", "running", "done", "failed"]
    total: int
    done: int
    percent: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RotateIn(BaseModel):
    """Cuerpo de `POST /crypto/keys/{id}/rotate` (S6-R1, US-145): `confirm` es exactamente
    `ROTAR` y `reason` de 1 a 200 caracteres sin correos ni números largos, la misma regla que el
    CLI (S6-D122; `inventory.validate_rotation_request`)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=200)
    confirm: str = Field(max_length=20)


class RotationStartedOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    new_key_id: UUID
    previous_key_id: UUID


class OpsFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: datetime | None = None
    end: datetime | None = None
    verb: OpVerb | None = None
    data_class: str | None = None
    key_id: UUID | None = None
    user_id: UUID | None = None
    result: Literal["ok", "error"] | None = None
    batch_id: UUID | None = None
    q: str | None = None


class JobsFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["pending", "running", "done", "failed"] | None = None
    kind: JobKind | None = None
    data_class: str | None = None
    q: str | None = None
