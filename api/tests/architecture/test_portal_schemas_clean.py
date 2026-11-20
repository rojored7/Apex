"""Los esquemas de `portal` no filtran datos del personal (S10-B1, S10-D29, S10-P6; hallazgo 5).

`portal/schemas.py` define TODA salida del portal por proyección campo a campo: ningún esquema
hereda de un esquema de otro módulo ni lo reexporta, y ningún campo (a cualquier profundidad)
lleva un nombre de la lista prohibida: ids de usuario, quién registró, validó o anuló, motivos
internos, contadores de otros socios e ids de membresía. Se prueba con el módulo real y con
esquemas sintéticos (cada violación falla).
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from typing import Final

from pydantic import BaseModel

import app
from app.modules.portal import schemas as portal_schemas

MODULO: Final = Path(app.__file__).resolve().parent / "modules" / "portal" / "schemas.py"
PROHIBIDOS: Final = frozenset(
    {
        "member_id",
        "membership_id",
        "user_id",
        "voided_by",
        "void_reason",
        "skip_reason",
        "last_error",
        "attempts",
        "result_count",
        "validated_by",
    }
)
PREFIJOS_PROHIBIDOS: Final = ("registered_by", "recorded_by_", "created_by", "updated_by")
# `recorded_by_me` (S10-B4) es un booleano sobre el propio socio: no delata a nadie.
PERMITIDOS: Final = frozenset({"recorded_by_me"})
# `attempts` delata reintentos de envío ajenos; en el progreso (S10-B3) es el número de intentos
# del propio socio en un benchmark, o la lista de los suyos.
PERMITIDOS_CALIFICADOS: Final = frozenset(
    {"MeBenchmarkRowOut.attempts", "MeBenchmarkSeriesOut.attempts", "MeResultRow.reject_reason"}
)


def _campos_prohibidos(modelo: type[BaseModel]) -> list[str]:
    malos: list[str] = []
    for nombre in modelo.model_fields:
        if nombre in PERMITIDOS or f"{modelo.__name__}.{nombre}" in PERMITIDOS_CALIFICADOS:
            continue
        if (
            nombre in PROHIBIDOS
            or nombre.startswith(PREFIJOS_PROHIBIDOS)
            or nombre in {"reason", "recorded_by"}
            or nombre.endswith(("_by", "_reason"))
            or nombre.startswith("staff")
        ):
            malos.append(f"{modelo.__name__}.{nombre}")
    return malos


def _modelos_del_modulo() -> list[type[BaseModel]]:
    return [
        obj
        for _, obj in inspect.getmembers(portal_schemas, inspect.isclass)
        if issubclass(obj, BaseModel) and obj.__module__ == portal_schemas.__name__
    ]


def _herencia_ajena(modelo: type[BaseModel]) -> list[str]:
    """Bases del modelo que no son `BaseModel` ni otro esquema del propio `portal.schemas`."""
    permitidas = {BaseModel, *_modelos_del_modulo()}
    return [b.__name__ for b in modelo.__mro__[1:] if b not in permitidas and b is not object]


def test_hay_esquemas_en_portal() -> None:
    nombres = {m.__name__ for m in _modelos_del_modulo()}
    assert {"MeSummaryOut", "MeWodOut"} <= nombres


def test_ningun_esquema_de_portal_tiene_un_campo_prohibido() -> None:
    malos = [c for m in _modelos_del_modulo() for c in _campos_prohibidos(m)]
    assert malos == []


def test_ningun_esquema_de_portal_hereda_de_otro_modulo() -> None:
    malos = {m.__name__: b for m in _modelos_del_modulo() if (b := _herencia_ajena(m))}
    assert malos == {}


def test_schemas_py_no_importa_esquemas_de_otros_modulos_para_heredarlos_ni_reexportarlos() -> None:
    arbol = ast.parse(MODULO.read_text(encoding="utf-8"))
    importados = [
        alias.asname or alias.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom) and (nodo.module or "").startswith("app.modules.")
        for alias in nodo.names
    ]
    clases_con_base_importada = [
        nodo.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ClassDef)
        for base in nodo.bases
        if isinstance(base, ast.Name) and base.id in importados
    ]
    assert clases_con_base_importada == []
    exportados = [
        n
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Assign)
        for destino in nodo.targets
        if isinstance(destino, ast.Name) and destino.id == "__all__"
        for n in ast.literal_eval(nodo.value)
    ]
    assert not set(exportados) & set(importados)


def test_todo_campo_de_salida_de_los_modelos_anidados_tambien_se_revisa() -> None:
    """`MeSummaryOut` anida `MePlanOut` y demás: están todos en el módulo, así que ya cubiertos."""
    resumen = portal_schemas.MeSummaryOut
    anidados = {
        t.__name__
        for campo in resumen.model_fields.values()
        for t in getattr(campo.annotation, "__args__", ())
        if isinstance(t, type) and issubclass(t, BaseModel)
    }
    assert anidados <= {m.__name__ for m in _modelos_del_modulo()}


# Controles del detector --------------------------------------------------------------------


class _Ajeno(BaseModel):
    x: int = 0


class _HeredaDeAjeno(_Ajeno):
    y: int = 0


class _ConCampoMalo(BaseModel):
    registered_by_name: str = ""
    member_id: str = ""
    recorded_by_me: bool = False


def test_el_detector_ve_los_campos_prohibidos() -> None:
    assert _campos_prohibidos(_ConCampoMalo) == [
        "_ConCampoMalo.registered_by_name",
        "_ConCampoMalo.member_id",
    ]


def test_el_detector_ve_la_herencia_ajena() -> None:
    assert _herencia_ajena(_HeredaDeAjeno) == ["_Ajeno"]
