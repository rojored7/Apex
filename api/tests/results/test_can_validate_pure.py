"""`can_validate` y `can_reject` (S10-C2, US-190, S10-D34): reglas puras sin base."""

from __future__ import annotations

import pytest

from app.modules.results.rules import REJECT_REASONS, can_reject, can_validate


@pytest.mark.parametrize(
    "estado,vigente,esperado",
    [
        ("pending", True, True),
        ("pending", False, False),
        ("validated", True, False),
        ("validated", False, False),
        ("voided", False, False),
    ],
)
def test_solo_un_pending_vigente_se_valida(estado: str, vigente: bool, esperado: bool) -> None:
    assert can_validate(status=estado, is_current=vigente) is esperado


@pytest.mark.parametrize(
    "estado,vigente,origen,esperado",
    [
        ("pending", True, "portal", True),
        ("pending", True, "desk", False),
        ("pending", True, "kiosk", False),
        ("pending", False, "portal", False),
        ("validated", True, "portal", False),
        ("voided", False, "portal", False),
    ],
)
def test_solo_un_pending_vigente_del_portal_se_descarta(
    estado: str, vigente: bool, origen: str, esperado: bool
) -> None:
    assert can_reject(status=estado, is_current=vigente, source=origen) is esperado


def test_la_lista_cerrada_de_motivos() -> None:
    assert REJECT_REASONS == ("marca_incorrecta", "no_asistio", "duplicado", "otro")
