"""Reglas puras de las llaves: máquina de estados y validación del motivo (S10-G0, S10-D71).

Sin base, sin sesión y sin importar `service.py`: `service.py` las importa y reexporta, de modo que
quien las importa desde `service` (CLI, rotación desde pantalla, pruebas) no cambia. Lo que toca la
base (`recent_kek_verify`, `signatures_reference`) vive en `service_refs.py` (S10-K4).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from app.core.crypto.models import KeyState

MAX_REASON_LENGTH: Final = 200

KeyEvent = Literal["rotate", "retire"]

_EMAIL = re.compile(r"\S+@\S+\.\S+")
_LONG_NUMBER = re.compile(r"\d{6,}")


class InvalidTransition(Exception):
    """Transición de estado de llave no permitida."""


def next_key_state(current: KeyState, event: KeyEvent, purpose: str) -> KeyState:
    """Estado siguiente de una llave (pura); `InvalidTransition` si no es legal.

    `rotate`: `active -> decrypt_only`. `retire`: solo `decrypt_only -> retired`; retirar una
    llave `active` dejaría sin cifrar o sin buscar lo nuevo (el trigger lo
    admitiría, el servicio no).
    """
    if event == "rotate" and current == "active":
        return "decrypt_only"
    if event == "retire" and current == "decrypt_only":
        return "retired"
    raise InvalidTransition(f"la llave {purpose} en {current} no admite el evento {event}")


def validate_reason(reason: str) -> str:
    """`reason` ≤ 200, sin control, sin correo ni `\\d{6,}`; `ValueError` si no.

    Los mensajes no repiten el texto recibido (podría traer datos personales).
    """
    limpio = reason.strip()
    if not limpio:
        raise ValueError("el motivo es obligatorio")
    if len(limpio) > MAX_REASON_LENGTH:
        raise ValueError(f"el motivo supera {MAX_REASON_LENGTH} caracteres")
    if not limpio.isprintable():
        raise ValueError("el motivo no admite saltos de línea ni caracteres de control")
    if _EMAIL.search(limpio) or _LONG_NUMBER.search(limpio):
        raise ValueError("el motivo no admite correos ni números de seis o más dígitos")
    return limpio
