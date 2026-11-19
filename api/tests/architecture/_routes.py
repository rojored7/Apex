"""Ayudas compartidas por las pruebas de arquitectura que recorren las rutas (S10-W0-3)."""

from __future__ import annotations

from fastapi.dependencies.models import Dependant


def roles_de(dependant: Dependant) -> set[str]:
    """Unión de las marcas `__apex_roles__` de todo el árbol de dependencias de una ruta."""
    roles: set[str] = set()
    for dep in dependant.dependencies:
        marca = getattr(dep.call, "__apex_roles__", None)
        if marca is not None:
            roles |= set(marca)
        roles |= roles_de(dep)
    return roles
