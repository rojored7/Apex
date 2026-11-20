"""`results.rules.can_submit` (S10-C1, US-189 CA4, S10-D32, N-47): la ventana de envío del socio.

De 0 a 7 días atrás, inclusive; el futuro y los 8 días o más quedan fuera. Pura: sin sesión.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.modules.results.rules import can_submit

HOY = date(2026, 10, 21)


@pytest.mark.parametrize("dias,esperado", [(0, True), (1, True), (6, True), (7, True), (8, False)])
def test_la_ventana_va_de_hoy_a_siete_dias_atras(dias: int, esperado: bool) -> None:
    assert can_submit(HOY - timedelta(days=dias), HOY) is esperado


def test_un_wod_futuro_no_se_puede_enviar() -> None:
    assert can_submit(HOY + timedelta(days=1), HOY) is False


def test_cruza_el_fin_de_mes_y_de_ano() -> None:
    assert can_submit(date(2026, 12, 28), date(2027, 1, 4)) is True  # 7 días
    assert can_submit(date(2026, 12, 27), date(2027, 1, 4)) is False  # 8 días
    assert can_submit(date(2028, 2, 29), date(2028, 3, 7)) is True  # bisiesto, 7 días
