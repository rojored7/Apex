"""`should_send_push(now, last, interval_s)` y `PUSH_TICK_S` (S10-D7; S10-D40). Rojo D7.

Pura, con reloj monótono en segundos: el primer tic tras arrancar (`last is None`) envía; después
cuando pasó el intervalo menos medio tic (V7, PY-M1, S10-D106): la variación del planificador
(`now - last = intervalo - 0,05`) ya no estira el intervalo real un tic entero. Valores a mano.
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
        (384.9, 100.0, 300, False),  # faltan 15,1 s: mas de medio tic
        (385.0, 100.0, 300, True),  # exacto: intervalo - 15 s (medio tic)
        (399.95, 100.0, 300, True),  # PY-M1: 0,05 s de jitter bajo el intervalo
        (400.0, 100.0, 300, True),  # exacto: toca
        (900.0, 100.0, 300, True),  # pasado de sobra
        (160.0, 100.0, 60, True),  # cota minima
        (145.0, 100.0, 60, True),  # 60 - 15
        (144.9, 100.0, 60, False),
        (3_700.0, 100.0, 3_600, True),  # cota maxima
        (3_685.0, 100.0, 3_600, True),
        (3_684.9, 100.0, 3_600, False),
    ],
)
def test_toca_cuando_pasa_el_intervalo_menos_medio_tic(
    now: float, last: float, intervalo: int, esperado: bool
) -> None:
    assert should_send_push(now, last, intervalo) is esperado


def test_la_tolerancia_es_medio_tic_y_no_rompe_el_ritmo_de_un_tic_por_intervalo_corto() -> None:
    # Con 60 s y tics de 30 s, un tic tras 30 s NO envia (30 < 45): el intervalo no se parte.
    assert should_send_push(130.0, 100.0, 60) is False
    assert should_send_push(100.0 + 60 - PUSH_TICK_S / 2, 100.0, 60) is True


def test_un_intervalo_mas_corto_vale_en_el_siguiente_tic() -> None:
    # Con 300 s a los 130 s no toca; si el operador baja a 60 s, a los 130 s ya sí.
    assert should_send_push(230.0, 100.0, 300) is False
    assert should_send_push(230.0, 100.0, 60) is True
