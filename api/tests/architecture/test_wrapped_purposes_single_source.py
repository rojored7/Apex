"""La lista de propósitos con DEK envuelta vive en un solo lugar (S10-K1; S10-D49). # Rojo K1

`core/crypto/models.py` declara `DEK_PURPOSES` y `WRAPPED_PURPOSES` (con `kem` desde K2). Nadie más
escribe a mano `("encrypt", "index")`, en cualquier orden o contenedor, ni redefine un `PURPOSES`
propio: un filtro por una tupla escrita a mano dejaría fuera la fila `kem` y `retire-local-kek`
borraría la KEK que la protege (bloqueante 1 de la exploración). Control con una fuente falsa.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

APP: Final = Path(__file__).resolve().parents[2] / "src" / "app"
FUENTE: Final = "core/crypto/models.py"
PAR: Final = frozenset({"encrypt", "index"})


def literales(fuente: str, relativa: str) -> list[str]:
    if relativa == FUENTE:
        return []
    salida: list[str] = []
    for nodo in ast.walk(ast.parse(fuente)):
        if not isinstance(nodo, ast.Tuple | ast.List | ast.Set):
            continue
        valores = [e.value for e in nodo.elts if isinstance(e, ast.Constant)]
        if len(valores) == len(nodo.elts) == 2 and set(valores) == PAR:
            salida.append(f"{relativa}:{nodo.lineno}")
    return salida


def test_el_control_detecta_la_tupla_a_mano_en_cualquier_orden() -> None:
    assert literales("x = ('encrypt', 'index')\n", "a.py")
    assert literales("q.where(c.in_(['index', 'encrypt']))\n", "a.py")
    assert literales("x = {'encrypt', 'index'}\n", "a.py")
    assert not literales("x = ('encrypt', 'index', 'sign')\n", "a.py")
    assert not literales("x = ('encrypt', 'index')\n", FUENTE)


def test_nadie_escribe_a_mano_los_propositos_envueltos() -> None:
    problemas: list[str] = []
    for ruta in sorted(APP.rglob("*.py")):
        problemas += literales(ruta.read_text(encoding="utf-8"), ruta.relative_to(APP).as_posix())
    assert problemas == []


def test_models_declara_las_constantes_de_la_fuente_unica() -> None:
    from app.core.crypto import models

    assert models.DEK_PURPOSES == ("encrypt", "index")
    assert models.WRAPPED_PURPOSES == (*models.DEK_PURPOSES, "kem")  # K2 suma la `kem`
    assert models.WRAP_ALGORITHMS == (
        "A256GCMKW",
        "transit-aes256-gcm96",
        "ML-KEM-768",
        "reference",
    )
