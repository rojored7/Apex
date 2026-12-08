"""Contratos de estado del portal (V7: PY-L5 y CR-L3, S10-D106). Puros: sin base.

- `summary.status_of` valida el estado de la membresía contra el `Literal` `MeStatus` (antes un
  `type: ignore`): los cinco estados con membresía pasan uno por uno y uno desconocido se rechaza
  con un error explícito, no con un fallo de validación de pydantic más abajo.
- `service._visible_status` fija el mapa de estados de un resultado visible al socio: solo
  `pending` (con o sin motivo de descarte) y `validated`; todo otro estado se rechaza.
"""

from __future__ import annotations

from datetime import date
from typing import get_args

import pytest

from app.modules.memberships.schemas import MemberPlan, MemberPlans
from app.modules.portal import service, summary
from app.modules.portal.schemas import MeStatus
from app.modules.results.schemas import ResultStatus


def _plan(estado: str) -> MemberPlan:
    return MemberPlan(
        plan_name="Mensual",
        status=estado,  # type: ignore[arg-type]
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 31),
        classes_remaining=None,
        agreed_price_cop=120_000,
        paid_cop=None,
    )


@pytest.mark.parametrize("estado", [e for e in get_args(MeStatus) if e != "none"])
def test_cada_estado_de_membresia_conocido_pasa_tal_cual(estado: str) -> None:
    assert summary.status_of(MemberPlans(_plan(estado), None)) == estado


def test_sin_membresia_vigente_es_none_aunque_haya_futura() -> None:
    assert summary.status_of(MemberPlans(None, _plan("active"))) == "none"


@pytest.mark.parametrize("estado", ["cancelled", "future", "", "ACTIVE"])
def test_un_estado_de_membresia_desconocido_se_rechaza_explicitamente(estado: str) -> None:
    with pytest.raises(ValueError, match="estado de membresía no visible"):
        summary.status_of(MemberPlans(_plan(estado), None))


@pytest.mark.parametrize(
    ("estado", "motivo", "esperado"),
    [
        ("pending", None, "pending"),
        ("pending", "no_asistio", "rejected"),
        ("pending", "otro", "rejected"),
        ("validated", None, "validated"),
        ("validated", "otro", "validated"),
    ],
)
def test_el_mapa_de_estados_visibles_del_resultado(
    estado: str, motivo: str | None, esperado: str
) -> None:
    assert service._visible_status(estado, motivo) == esperado


def test_todo_estado_de_resultado_fuera_del_mapa_se_rechaza() -> None:
    visibles = {"pending", "validated"}
    for estado in set(get_args(ResultStatus)) - visibles:
        with pytest.raises(ValueError, match="no visible para el socio"):
            service._visible_status(estado, None)
    with pytest.raises(ValueError, match="no visible para el socio"):
        service._visible_status("rejected", None)
