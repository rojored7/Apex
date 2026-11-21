"""`should_send_push(now, last, interval_s)` y `PUSH_TICK_S` (S10-D7; S10-D40). Rojo D7.

Pura, con reloj monótono en segundos: el primer tic tras arrancar (`last is None`) envía; después
solo cuando pasó el intervalo entero. Valores calculados a mano.
"""

from __future__ import annotations

import pytest

from app.worker.schedule import PUSH_TICK_S, should_send_push


def test_el_tic_es_de_30_segundos() -> None:
    assert PUSH_TICK_S == 30


def test_el_primer_tic_tras_arrancar_envia_con_cualquier_intervalo() -> None:
    assert should_send_push(0.0, None, 3_600) is True


@pytest.mark.parametrize(
    ("now", "last", "intervalo", "esperado"),
    [
        (100.0, 100.0, 300, False),  # justo despues de enviar
        (399.9, 100.0, 300, False),  # faltan 0,1 s
        (400.0, 100.0, 300, True),  # exacto: toca
        (900.0, 100.0, 300, True),  # pasado de sobra
        (160.0, 100.0, 60, True),  # cota minima
        (159.0, 100.0, 60, False),
        (3_700.0, 100.0, 3_600, True),  # cota maxima
        (3_699.0, 100.0, 3_600, False),
    ],
)
def test_toca_solo_cuando_paso_el_intervalo_entero(
    now: float, last: float, intervalo: int, esperado: bool
) -> None:
    assert should_send_push(now, last, intervalo) is esperado


def test_un_intervalo_mas_corto_vale_en_el_siguiente_tic() -> None:
    # Con 300 s a los 130 s no toca; si el operador baja a 60 s, a los 130 s ya sí.
    assert should_send_push(230.0, 100.0, 300) is False
    assert should_send_push(230.0, 100.0, 60) is True
