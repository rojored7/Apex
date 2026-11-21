"""`record_mark_text`: la marca de un récord como texto del push (S10-D8, S10-D42). Pura. # Rojo D8

«85 kg» para un RM; «11:42 RX» para un tiempo; sin hora cuando no llega a una; sin datos
personales ni ids: solo cifras y palabras fijas (el aviso nunca lleva el nombre del socio aquí).
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.modules.athletes.schemas import RecordNotice
from app.modules.notifications.records import record_mark_text


def _aviso(**cambios: object) -> RecordNotice:
    base: dict[str, object] = {
        "member_id": uuid4(),
        "kind": "rm",
        "name": "Deadlift",
        "score_type": None,
        "value_g": None,
        "level": None,
        "seconds": None,
        "rounds": None,
        "reps": None,
        "load_g": None,
        "capped": False,
    }
    base.update(cambios)
    return RecordNotice(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("gramos", "esperado"),
    [
        (85_000, "85 kg"),
        (100_000, "100 kg"),
        (87_500, "87,5 kg"),
        (100_250, "100,25 kg"),
        (1_000, "1 kg"),
        (500, "0,5 kg"),
        (1_000_000, "1000 kg"),
    ],
)
def test_un_rm_se_dice_en_kilos_con_coma(gramos: int, esperado: str) -> None:
    assert record_mark_text(_aviso(value_g=gramos)) == esperado


@pytest.mark.parametrize(
    ("segundos", "nivel", "esperado"),
    [
        (702, "rx", "11:42 RX"),
        (59, "rx", "0:59 RX"),
        (3_725, "rx_plus", "1:02:05 RX+"),
        (300, "scaled", "5:00 Scaled"),
    ],
)
def test_un_tiempo_se_dice_mm_ss_con_su_nivel(segundos: int, nivel: str, esperado: str) -> None:
    aviso = _aviso(kind="benchmark", score_type="time", seconds=segundos, level=nivel)
    assert record_mark_text(aviso) == esperado


def test_rondas_y_repeticiones() -> None:
    aviso = _aviso(kind="benchmark", score_type="rounds_reps", rounds=5, reps=12, level="rx")
    assert record_mark_text(aviso) == "5+12 RX"


def test_repeticiones() -> None:
    aviso = _aviso(kind="benchmark", score_type="reps", reps=120, level="rx")
    assert record_mark_text(aviso) == "120 reps RX"


def test_carga_de_un_benchmark() -> None:
    aviso = _aviso(kind="benchmark", score_type="load", load_g=85_000, level="rx_plus")
    assert record_mark_text(aviso) == "85 kg RX+"


def test_time_cap_dice_las_repeticiones() -> None:
    aviso = _aviso(
        kind="benchmark", score_type="time", seconds=600, reps=90, capped=True, level="rx"
    )
    assert record_mark_text(aviso) == "90 reps (time cap) RX"


def test_el_texto_no_lleva_ids_ni_nombres() -> None:
    aviso = _aviso(value_g=85_000)
    texto = record_mark_text(aviso)
    assert str(aviso.member_id) not in texto and aviso.name not in texto


def test_una_forma_sin_marca_es_un_error_de_programacion() -> None:
    with pytest.raises(ValueError, match="marca"):
        record_mark_text(_aviso(kind="benchmark", score_type="time"))
