"""Validación de un BOM contra el esquema oficial de CycloneDX 1.6, sin red (S10-Q1, S10-D57).

Los tres esquemas (`bom-1.6`, `spdx` y `jsf-0.82`) están versionados en
`tests/fixtures/cyclonedx/` (ver `README.md` de esa carpeta) y se resuelven por su `$id` con un
`referencing.Registry` cerrado: una referencia que no esté en el registro falla, no sale a la red.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any, Final

from jsonschema import Draft7Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

CARPETA: Final = Path(__file__).resolve().parents[1] / "fixtures" / "cyclonedx"
ESQUEMAS: Final = ("bom-1.6.schema.json", "spdx.schema.json", "jsf-0.82.schema.json")


@cache
def validador() -> Draft7Validator:
    cargados = [json.loads((CARPETA / n).read_text(encoding="utf-8")) for n in ESQUEMAS]
    registro: Registry[Any] = Registry().with_resources(
        [(e["$id"], Resource.from_contents(e, default_specification=DRAFT7)) for e in cargados]
    )
    return Draft7Validator(
        cargados[0], registry=registro, format_checker=Draft7Validator.FORMAT_CHECKER
    )


def errores_de_esquema(bom: Any) -> list[str]:
    """Una línea por incumplimiento (`ruta: mensaje`); vacío si el BOM es válido."""
    return [
        f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message[:200]}"
        for e in sorted(validador().iter_errors(bom), key=lambda e: list(map(str, e.path)))
    ]
