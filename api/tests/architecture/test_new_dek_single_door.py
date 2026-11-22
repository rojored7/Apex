"""Toda DEK NUEVA se envuelve por `envelope_for_new_dek` (S10-K3; S10-D51).

Por AST sobre `src/app`: `envelope_for_new(` (la elección sin `CRYPTO_WRAP_ALG`) solo se llama
dentro de `core/crypto/envelope.py`; los tres sitios que crean DEK (bootstrap, `_swap_key`,
`new_encrypt_row`) usan `envelope_for_new_dek`. Así ninguna ruta nueva ignora la variable. Control
con una fuente falsa.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

APP: Final = Path(__file__).resolve().parents[2] / "src" / "app"
PERMITIDO: Final = "core/crypto/envelope.py"


def violaciones(fuente: str, relativa: str) -> list[str]:
    if relativa == PERMITIDO:
        return []
    return [
        f"{relativa}:{n.lineno}"
        for n in ast.walk(ast.parse(fuente))
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name | ast.Attribute)
        and (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) == "envelope_for_new"
    ]


def test_el_control_detecta_la_llamada() -> None:
    assert violaciones("x = envelope_for_new(p)\n", "x.py")
    assert not violaciones("x = envelope_for_new_dek(s, p, r, a)\n", "x.py")
    assert not violaciones("x = envelope_for_new(p)\n", PERMITIDO)


def test_solo_envelope_py_llama_a_envelope_for_new() -> None:
    culpables = [
        v
        for p in APP.rglob("*.py")
        for v in violaciones(p.read_text(encoding="utf-8"), p.relative_to(APP).as_posix())
    ]
    assert culpables == []
