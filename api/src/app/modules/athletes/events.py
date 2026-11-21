"""Eventos de `athletes` (S9-D12, S10-D42). Sin valores ni texto libre (S3-D70).

A1 no emitía ninguno.

`PersonalRecordSet` (S9-B1): un récord nuevo quedó VIGENTE (US-180 CA7). Lleva ids, el tipo, el
origen y la fecha civil; nunca el valor ni el nombre (quien lo consuma, EP-25 US-195, lee el récord
por id con `athletes.service.record_notice`). Desde S10-D8 lo emite FUERA del savepoint del récord
y `restored` distingue la reposición (el mejor anterior que vuelve tras anular o corregir): quien
avisa al socio la ignora. Se exporta desde `athletes/service.py`.

`PersonalRecordInvalidated` (S10-D8): un récord vivo se invalidó (corrección, anulación o error
manual); solo los dos ids. `notifications` cierra con él el aviso `pending` de ese récord.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from app.core.events import DomainEvent


@dataclass(frozen=True, slots=True, kw_only=True)
class PersonalRecordSet(DomainEvent):
    record_id: UUID
    member_id: UUID
    kind: Literal["rm", "benchmark"]
    movement_id: UUID | None
    benchmark_id: UUID | None
    source: Literal["manual", "derived"]
    achieved_on: date
    restored: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class PersonalRecordInvalidated(DomainEvent):
    record_id: UUID
    member_id: UUID
