"""El rol `member` no entra al panel (S10-A4, S10-D27; M-1).

Recorre las rutas reales de la app: toda ruta con rol que NO admite `member` (todas salvo las
`/me/*` y la sesión propia, fijadas en `test_me_routes_owner_only.py`) responde 403 `forbidden` a
un socio con sesión válida. El rol se revisa antes que el cuerpo, así que basta `json={}`.
Una ruta nueva del panel queda cerrada al socio sin tocar nada; abrirla exige `require_member`.
"""

from __future__ import annotations

import re
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient

from app.core.security import effective_routes, route_has_role_dependency
from tests.architecture._routes import roles_de
from tests.auth._sesion import ORIGEN
from tests.conftest import CrearUsuario


def _concreta(plantilla: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _: str(uuid4()), plantilla)


def _rutas_del_panel(app: FastAPI) -> set[tuple[str, str]]:
    app.openapi()
    return {
        (metodo, ruta.path)
        for ruta in effective_routes(app)[0]
        if route_has_role_dependency(ruta) and "member" not in roles_de(ruta.dependant)
        for metodo in ruta.methods
        if metodo not in {"HEAD", "OPTIONS"}
    }


async def test_el_socio_recibe_403_forbidden_en_toda_ruta_del_panel(
    app_http: AsyncClient, api_prueba: FastAPI, usuario_real: CrearUsuario
) -> None:
    socio = await usuario_real("member")
    cabeceras = {"Authorization": f"Bearer {socio.token}", "Origin": ORIGEN}
    rutas = _rutas_del_panel(api_prueba)
    assert len(rutas) > 50, "el recorrido no vio las rutas del panel"
    fallos: list[str] = []
    for metodo, plantilla in sorted(rutas):
        r = await app_http.request(metodo, _concreta(plantilla), headers=cabeceras, json={})
        codigo = r.json().get("error", {}).get("code") if r.status_code >= 400 else None
        if r.status_code != 403 or codigo != "forbidden":
            fallos.append(f"{metodo} {plantilla} -> {r.status_code} {codigo}")
    assert fallos == []
