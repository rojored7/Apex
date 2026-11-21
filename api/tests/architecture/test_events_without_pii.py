"""Ningún evento de dominio lleva datos personales ni texto libre (S3-D70, M-7; nace en S3-B6).

Los eventos viajan por el bus dentro de la transacción y los handlers pueden registrarlos; si un
evento llevara el motivo de una anulación, la referencia de un pago o un dato del socio, ese texto
podría terminar en un log o en una cola futura (Sprint 5). Regla, sobre todos los `DomainEvent`
definidos en `app` (los de cada `service.py` y su `events.py`, cargados con
`main.load_module_services()`):
- ningún campo se llama como un dato personal o un texto libre (`PROHIBIDOS`: `reason`,
  `reference`, `document`, `phone`, `email`, `name`, `first_name`, `last_name`, `note`, `notes`,
  `value`, `birth_date`, `emergency_contact`, `address`, `cancel_reason`, `void_reason`);
- excepción: un campo con un nombre prohibido cuyo tipo es un `Literal` cerrado (o `Literal | None`)
  es un código, no texto libre, y se acepta. Es el caso de `reason` en los eventos de `auth`
  (`LoginAttempted`, `SessionsRevoked`, `UserLocked`): códigos como `too_many_failures`;
- `MembershipCancelled` (S3-B6) lleva `reason_len` (el largo), nunca `reason`.
- S3-B10: `MemberUpdated(member_id, changed_fields)` lleva nombres de columna (`tuple[str, ...]`)
  y `MemberDeactivated(member_id)` solo el socio; el evento y el 409 `MemberIsDeactivated` no
  comparten nombre (L-7).
Controles con eventos falsos: un `reason: str` se detecta; `reason_len: int` y `reason:
Literal[...]` pasan.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

import pytest

from app.core.events import DomainEvent
from app.main import load_module_services
from app.modules.members import service as members_service
from app.modules.members.exceptions import MemberIsDeactivated
from app.modules.memberships.service import MembershipCancelled

PROHIBIDOS = frozenset(
    {
        "reason",
        "reference",
        "document",
        "phone",
        "email",
        "name",
        "first_name",
        "last_name",
        "note",
        "notes",
        "value",
        "birth_date",
        "emergency_contact",
        "address",
        "cancel_reason",
        "void_reason",
    }
)


def _es_codigo_cerrado(tipo: Any) -> bool:
    """Verdadero si `tipo` es un `Literal` o una unión de `Literal` con `None`."""
    if typing.get_origin(tipo) is Literal:
        return True
    if typing.get_origin(tipo) in (typing.Union, types.UnionType):
        return all(
            argumento is type(None) or typing.get_origin(argumento) is Literal
            for argumento in typing.get_args(tipo)
        )
    return False


def violaciones(evento: type[DomainEvent]) -> list[str]:
    """`Evento.campo` por cada campo con nombre prohibido que no es un código cerrado."""
    tipos = typing.get_type_hints(evento)
    return [
        f"{evento.__name__}.{campo.name}"
        for campo in dataclasses.fields(evento)
        if campo.name in PROHIBIDOS and not _es_codigo_cerrado(tipos[campo.name])
    ]


def _subclases(base: type[DomainEvent]) -> set[type[DomainEvent]]:
    hijas = set(base.__subclasses__())
    for hija in list(hijas):
        hijas |= _subclases(hija)
    return hijas


def eventos_de_la_app() -> list[type[DomainEvent]]:
    load_module_services()
    return sorted(
        (e for e in _subclases(DomainEvent) if e.__module__.startswith("app.")),
        key=lambda e: (e.__module__, e.__name__),
    )


def test_hay_eventos_de_todos_los_modulos_que_emiten() -> None:
    modulos = {e.__module__.split(".")[2] for e in eventos_de_la_app()}
    assert {"auth", "members", "plans", "memberships", "payments"} <= modulos, modulos


def test_ningun_evento_lleva_datos_personales_ni_texto_libre() -> None:
    encontrados = [v for e in eventos_de_la_app() for v in violaciones(e)]
    assert encontrados == [], encontrados


def test_membership_cancelled_lleva_el_largo_del_motivo_y_no_el_texto() -> None:
    campos = {campo.name for campo in dataclasses.fields(MembershipCancelled)}
    assert campos == {"occurred_at", "membership_id", "member_id", "reason_len"}
    assert typing.get_type_hints(MembershipCancelled)["reason_len"] is int
    assert violaciones(MembershipCancelled) == []


@pytest.mark.parametrize("nombre", ["MembershipExpiring", "MembershipExpired"])
def test_los_eventos_de_transicion_solo_llevan_ids_y_fechas(nombre: str) -> None:
    """S4A-B2 (S4A-D1, S4A-D48): `membership_id`, `member_id`, `end_date` y `on_date`."""
    from app.modules.memberships import service as memberships_service

    evento = getattr(memberships_service, nombre)
    campos = {campo.name for campo in dataclasses.fields(evento)}
    assert campos == {"occurred_at", "membership_id", "member_id", "end_date", "on_date"}
    tipos = typing.get_type_hints(evento)
    assert tipos["end_date"] is date and tipos["on_date"] is date
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()


# S3-B10 (S3-D70, L-7): los eventos de editar y dar de baja ---------------------------------------


def test_member_updated_lleva_nombres_de_campo_y_no_valores() -> None:
    """`changed_fields` son nombres de columna (una tupla de `str`), nunca los valores."""
    evento = members_service.MemberUpdated
    campos = {campo.name for campo in dataclasses.fields(evento)}
    assert campos == {"occurred_at", "member_id", "changed_fields"}
    assert typing.get_type_hints(evento)["changed_fields"] == tuple[str, ...]
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()


def test_member_deactivated_solo_lleva_el_socio() -> None:
    evento = members_service.MemberDeactivated
    assert {campo.name for campo in dataclasses.fields(evento)} == {"occurred_at", "member_id"}
    assert evento in eventos_de_la_app()


def test_member_reactivated_solo_lleva_el_socio() -> None:
    """Fase 4 del Sprint 3 (M1, PM1; S3-D89): el evento propio de la reactivación."""
    evento = members_service.MemberReactivated
    assert {campo.name for campo in dataclasses.fields(evento)} == {"occurred_at", "member_id"}
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()


def test_el_evento_de_la_baja_y_el_409_no_comparten_nombre() -> None:
    """L-7: un `except MemberDeactivated` mal importado no puede tragarse el 409."""
    assert members_service.MemberDeactivated.__name__ == "MemberDeactivated"
    assert MemberIsDeactivated.__name__ == "MemberIsDeactivated"
    assert not issubclass(members_service.MemberDeactivated, BaseException)
    assert (MemberIsDeactivated.status, MemberIsDeactivated.code) == (409, "member_deactivated")


# S4A-B7 (S4A-D22, D23, D24): los eventos de editar, desactivar y dar de baja un plan ----------


def test_plan_updated_lleva_nombres_de_campo_y_no_valores() -> None:
    """`changed_fields` son nombres de columna (`tuple[str, ...]`), nunca precios ni nombres."""
    from app.modules.plans import service as plans_service

    evento = plans_service.PlanUpdated
    campos = {campo.name for campo in dataclasses.fields(evento)}
    assert campos == {"occurred_at", "plan_id", "changed_fields"}
    assert typing.get_type_hints(evento)["changed_fields"] == tuple[str, ...]
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()
    assert evento.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "__slots__" in vars(evento)  # slots=True propio, no el heredado


def test_plan_deactivated_solo_lleva_el_plan() -> None:
    from app.modules.plans import service as plans_service

    evento = plans_service.PlanDeactivated
    assert {campo.name for campo in dataclasses.fields(evento)} == {"occurred_at", "plan_id"}
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()
    assert evento.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "__slots__" in vars(evento)  # slots=True propio, no el heredado


# Controles con eventos falsos ------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class _ConMotivo(DomainEvent):
    membership_id: int
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _ConLargo(DomainEvent):
    membership_id: int
    reason_len: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _ConCodigo(DomainEvent):
    reason: Literal["admin", "too_many_failures"] | None = None
    reference: str | None = None


def test_el_analizador_detecta_texto_libre_y_acepta_largos_y_codigos() -> None:
    assert violaciones(_ConMotivo) == ["_ConMotivo.reason"]
    assert violaciones(_ConLargo) == []
    assert violaciones(_ConCodigo) == ["_ConCodigo.reference"]
    assert _ConMotivo not in eventos_de_la_app()  # solo cuenta lo definido en `app`


def test_los_eventos_de_notifications_no_llevan_datos_personales_ni_texto_libre() -> None:
    """S5-B6 (preparado para B7): `notifications` aún no emite eventos; cuando B7 declare
    `NotificationQueued`, `NotificationSent`, `NotificationFailed` y `NotificationSkipped` en su
    `service.py`, esta prueba los recoge y exige que `skip_reason`, `last_error`, nombres y
    contactos no viajen como texto libre. No exige que existan."""
    propios = [
        e for e in eventos_de_la_app() if e.__module__.startswith("app.modules.notifications")
    ]
    assert [v for e in propios for v in violaciones(e)] == []


# S5-B7 (S5-D24, S5-D26, S3-D70): los cuatro eventos de avisos ---------------------------------

EVENTOS_DE_AVISOS: dict[str, set[str]] = {
    "NotificationQueued": {
        "occurred_at",
        "notification_id",
        "member_id",
        "rule_id",
        "channel",
        "target_date",
    },
    "NotificationSent": {"occurred_at", "notification_id", "member_id", "channel"},
    "NotificationFailed": {"occurred_at", "notification_id", "member_id", "channel"},
    "NotificationSkipped": {"occurred_at", "notification_id", "member_id", "channel"},
}


@pytest.mark.parametrize("nombre", sorted(EVENTOS_DE_AVISOS))
def test_los_eventos_de_avisos_solo_llevan_ids_canal_y_fecha(nombre: str) -> None:
    """Se exportan desde `notifications.service` y no llevan nombres, teléfonos, correos, motivos
    (`skip_reason`) ni errores (`last_error`): solo ids, el canal y, en `Queued`, la fecha."""
    from app.modules.notifications import service as notifications_service

    evento = getattr(notifications_service, nombre)
    assert {campo.name for campo in dataclasses.fields(evento)} == EVENTOS_DE_AVISOS[nombre]
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()
    assert evento.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "__slots__" in vars(evento)
    tipos = typing.get_type_hints(evento)
    assert _es_codigo_cerrado(tipos["channel"])
    if nombre == "NotificationQueued":
        assert tipos["target_date"] is date


def test_notification_skipped_no_lleva_el_motivo_ni_nada_de_texto_libre() -> None:
    from app.modules.notifications import service as notifications_service

    campos = {c.name for c in dataclasses.fields(notifications_service.NotificationSkipped)}
    assert not campos & {"reason", "skip_reason", "last_error", "error", "message", "body"}


def test_notifications_emite_exactamente_los_cuatro_eventos() -> None:
    propios = {
        e.__name__
        for e in eventos_de_la_app()
        if e.__module__.startswith("app.modules.notifications")
    }
    assert propios == set(EVENTOS_DE_AVISOS)


# S9-B1 (S9-D12): el evento de récord personal -----------------------------------------------


def test_personal_record_set_solo_lleva_ids_codigos_cerrados_y_fecha() -> None:
    """Sin `value`, nombres ni texto libre; `kind` y `source` son `Literal` cerrados."""
    from app.modules.athletes import service as athletes_service

    evento = athletes_service.PersonalRecordSet
    campos = {campo.name for campo in dataclasses.fields(evento)}
    assert campos == {
        "occurred_at",
        "record_id",
        "member_id",
        "kind",
        "movement_id",
        "benchmark_id",
        "source",
        "achieved_on",
        "restored",  # S10-D8: la reposición no avisa
    }
    tipos = typing.get_type_hints(evento)
    assert typing.get_origin(tipos["kind"]) is Literal
    assert typing.get_origin(tipos["source"]) is Literal
    assert tipos["achieved_on"] is date
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()
    assert evento.__dataclass_params__.frozen  # type: ignore[attr-defined]


# S9-B5 (S9-D7): el evento de una corrección ---------------------------------------------------


def test_wod_result_superseded_solo_lleva_ids() -> None:
    """Sin marcas, nombres ni motivo: `old_result_id`, `new_result_id`, `member_id` y `wod_id`; se
    exporta desde `results.service` y es de la app (el bus lo conoce)."""
    from app.modules.results import service as results_service

    evento = results_service.WodResultSuperseded
    campos = {campo.name for campo in dataclasses.fields(evento)}
    assert campos == {"occurred_at", "old_result_id", "new_result_id", "member_id", "wod_id"}
    assert violaciones(evento) == []
    assert evento in eventos_de_la_app()
    assert evento.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "__slots__" in vars(evento)
    tipos = typing.get_type_hints(evento)
    from uuid import UUID

    assert all(tipos[c] is UUID for c in campos - {"occurred_at"})


def test_los_eventos_de_record_solo_llevan_ids_fechas_y_codigos() -> None:
    """S10-D8 (S10-D42): ni el valor ni el nombre del movimiento viajan en el evento; `restored`
    es un booleano y `PersonalRecordInvalidated` solo lleva los dos ids."""
    from app.modules.athletes.events import PersonalRecordInvalidated, PersonalRecordSet

    assert {c.name for c in dataclasses.fields(PersonalRecordInvalidated)} == {
        "occurred_at",
        "record_id",
        "member_id",
    }
    assert typing.get_type_hints(PersonalRecordSet)["restored"] is bool
    assert violaciones(PersonalRecordSet) == [] and violaciones(PersonalRecordInvalidated) == []
