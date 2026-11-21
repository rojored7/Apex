"""Lista blanca de «Mis datos» (S10-D1, US-192, Q24; M-2). Pura, sin base.

`OWN_EDITABLE_FIELDS` es exactamente `phone`, `email` y `emergency_contact`; `data_consent`,
`document`, `document_type`, `birth_date`, nombres y `sex` no están. `OwnPatch` cubre esos tres
campos y es cerrado; `ensure_can_change` rechaza para `member` todo lo que no esté en la lista,
sin tocar lo de admin y coach.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.members.exceptions import MemberFieldForbidden
from app.modules.members.rules import OWN_EDITABLE_FIELDS, ensure_can_change
from app.modules.members.schemas import MemberPatch, OwnPatch

PROHIBIDOS = [
    "data_consent",
    "document",
    "document_type",
    "birth_date",
    "first_name",
    "last_name",
    "sex",
]


def test_la_lista_es_exactamente_tres_campos() -> None:
    assert frozenset({"phone", "email", "emergency_contact"}) == OWN_EDITABLE_FIELDS


@pytest.mark.parametrize("campo", PROHIBIDOS)
def test_ningun_campo_prohibido_esta_en_la_lista(campo: str) -> None:
    assert campo not in OWN_EDITABLE_FIELDS


def test_own_patch_cubre_exactamente_la_lista() -> None:
    assert frozenset(OwnPatch.model_fields) == OWN_EDITABLE_FIELDS


@pytest.mark.parametrize("campo", [*PROHIBIDOS, "member_id", "status"])
def test_own_patch_rechaza_cualquier_otra_clave(campo: str) -> None:
    with pytest.raises(ValidationError):
        OwnPatch.model_validate({campo: "x"})


@pytest.mark.parametrize("campo", PROHIBIDOS)
def test_ensure_can_change_rechaza_a_member_fuera_de_la_lista(campo: str) -> None:
    with pytest.raises(MemberFieldForbidden) as error:
        ensure_can_change(frozenset({"phone", campo}), "member")
    assert error.value.field == campo


def test_ensure_can_change_deja_pasar_a_member_los_tres_editables() -> None:
    ensure_can_change(frozenset(OWN_EDITABLE_FIELDS), "member")


def test_ensure_can_change_no_cambia_para_admin_ni_coach() -> None:
    ensure_can_change(frozenset(MemberPatch.model_fields), "admin")
    ensure_can_change(frozenset({"first_name", "sex", "birth_date", "data_consent"}), "coach")
    with pytest.raises(MemberFieldForbidden):
        ensure_can_change(frozenset({"document"}), "coach")
