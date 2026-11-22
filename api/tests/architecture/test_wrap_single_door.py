"""Nadie envuelve ni abre una DEK fuera de `core/crypto/envelope.py` (S10-K1; S10-D52). # Rojo K1

Por AST sobre `src/app`: una llamada `x.wrap(...)`, `x.unwrap(...)` o `x.rewrap(...)` solo existe
en `envelope.py` y en las dos implementaciones del puerto (`local_provider.py`,
`openbao_provider.py`). Los seis sitios que antes llamaban al proveedor (keyring, `cli_keyring`,
bootstrap, `service._swap_key`, `keys_data_class`, `migration`) pasan por la envoltura, que decide
el formato por `wrap_algorithm` y nunca por `provider`. Control con una fuente falsa.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

APP: Final = Path(__file__).resolve().parents[2] / "src" / "app"
LLAMADAS: Final = frozenset({"wrap", "unwrap", "rewrap"})
PERMITIDOS: Final = frozenset(
    {
        "core/crypto/envelope.py",
        "core/crypto/local_provider.py",
        "core/crypto/openbao_provider.py",
    }
)
AJENOS: Final = frozenset({"textwrap"})


def violaciones(fuente: str, relativa: str) -> list[str]:
    if relativa in PERMITIDOS:
        return []
    salida: list[str] = []
    for nodo in ast.walk(ast.parse(fuente)):
        if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
            continue
        if nodo.func.attr not in LLAMADAS:
            continue
        receptor = nodo.func.value
        if isinstance(receptor, ast.Name) and receptor.id in AJENOS:
            continue
        salida.append(f"{relativa}:{nodo.lineno} .{nodo.func.attr}(")
    return salida


def test_el_control_detecta_una_llamada_directa_al_proveedor() -> None:
    assert violaciones("async def f(p, d):\n    return await p.wrap(d)\n", "x.py")
    assert violaciones("r = resolver(n).unwrap(m)\n", "x.py")
    assert not violaciones("import textwrap\ntextwrap.wrap('a')\n", "x.py")
    assert not violaciones("await p.wrap(d)\n", "core/crypto/envelope.py")


def test_ningun_archivo_envuelve_o_abre_fuera_de_la_puerta_unica() -> None:
    assert (APP / "core/crypto/envelope.py").is_file(), "falta core/crypto/envelope.py"
    problemas: list[str] = []
    for ruta in sorted(APP.rglob("*.py")):
        relativa = ruta.relative_to(APP).as_posix()
        problemas += violaciones(ruta.read_text(encoding="utf-8"), relativa)
    assert problemas == []
