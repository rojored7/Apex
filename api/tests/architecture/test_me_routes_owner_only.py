"""Las rutas `/me/*` solo sirven al dueño (S10-W0-3, S10-D27; hallazgo IDOR, M-1).

El socio nunca llega por el cliente: toda ruta bajo `/api/v1/me` depende de `require_member`
(marca `__apex_member_owner__`, roles exactamente `{member}`), ningún parámetro de ruta, de
consulta, de cabecera ni campo de cuerpo se llama `member_id` y todo cuerpo lleva
`extra="forbid"`. Se prueba con apps sintéticas (cada violación falla) y con la app real.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Annotated, Any, Final, get_args

from fastapi import APIRouter, Depends, FastAPI, Header, Query
from fastapi.dependencies.models import Dependant
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.security import (
    OwnerDep,
    Principal,
    effective_routes,
    require_role,
    route_has_member_owner,
)
from app.main import create_app
from tests.architecture._routes import roles_de

API: Final = "/api/v1"
ME_PREFIX: Final = f"{API}/me"
# Cada slice de `/me/*` suma aquí su ruta (21 al cierre del sprint). A4: `POST /me/password`;
# B1: `GET /me/summary` y `GET /me/wod-today`.
ME_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("POST", f"{API}/me/password"),
        ("GET", f"{API}/me"),
        ("PATCH", f"{API}/me"),
        ("GET", f"{API}/me/summary"),
        ("GET", f"{API}/me/wod-today"),
        ("GET", f"{API}/me/payments"),
        ("GET", f"{API}/me/payments/{{payment_id}}/receipt.pdf"),
        ("GET", f"{API}/me/records"),
        ("GET", f"{API}/me/rms"),
        ("GET", f"{API}/me/benchmarks"),
        ("GET", f"{API}/me/benchmarks/{{benchmark_id}}"),
        ("GET", f"{API}/me/metrics"),
        ("POST", f"{API}/me/metrics"),
        ("GET", f"{API}/me/results"),
        ("POST", f"{API}/me/results"),
        # S10-D2 (US-194): suscripción push propia y llave pública VAPID.
        ("GET", f"{API}/me/push-public-key"),
        ("POST", f"{API}/me/push-subscription"),
        ("DELETE", f"{API}/me/push-subscription"),
        # S10-D3 (US-193): canales y avisos recibidos.
        ("GET", f"{API}/me/channels"),
        ("PATCH", f"{API}/me/channels"),
        ("GET", f"{API}/me/notifications"),
    }
)
# Rutas fuera de `/me` que hoy admiten `member`: la sesión propia (S2-B3, allow_pending_password).
MEMBER_FUERA_DE_ME: Final[frozenset[tuple[str, str]]] = frozenset(
    {("GET", f"{API}/auth/me"), ("POST", f"{API}/auth/me/password")}
)


def _es_socio(nombre: object) -> bool:
    """Nombre que delata al socio (`member_id`, `memberId`, `X-Member-Id`...), normalizado."""
    return "memberid" in re.sub(r"[^a-z0-9]", "", str(nombre).lower())


def _nombres(objeto: object, *atributos: str) -> list[str]:
    return [str(v) for a in atributos if isinstance(v := getattr(objeto, a, None), str) and v]


def _params(dependant: Dependant) -> list[tuple[str, str]]:
    """(origen, nombre o alias) de todo parámetro del árbol de dependencias."""
    salida: list[tuple[str, str]] = []
    grupos: dict[str, Any] = {
        "ruta": dependant.path_params,
        "consulta": dependant.query_params,
        "cabecera": dependant.header_params,
        "cookie": dependant.cookie_params,
    }
    for origen, params in grupos.items():
        for p in params:
            salida.extend((origen, n) for n in _nombres(p, "name", "alias"))
    for dep in dependant.dependencies:
        salida.extend(_params(dep))
    return salida


def _modelos_en(anotacion: object, vistos: set[type]) -> list[type[BaseModel]]:
    """Todo modelo alcanzable desde una anotación: uniones, listas, dicts, Annotated y anidados."""
    if isinstance(anotacion, type) and issubclass(anotacion, BaseModel):
        if anotacion in vistos:
            return []
        vistos.add(anotacion)
        salida = [anotacion]
        for campo in anotacion.model_fields.values():
            salida.extend(_modelos_en(campo.annotation, vistos))
        return salida
    return [m for arg in get_args(anotacion) for m in _modelos_en(arg, vistos)]


def _cuerpos(dependant: Dependant) -> list[tuple[list[str], list[type[BaseModel]]]]:
    """(nombres y alias del parámetro de cuerpo, modelos alcanzables) por cada cuerpo."""
    salida: list[tuple[list[str], list[type[BaseModel]]]] = []
    for campo in dependant.body_params:
        nombres = _nombres(campo, "name", "alias") + _nombres(campo.field_info, "alias")
        salida.append((nombres, _modelos_en(campo.field_info.annotation, set())))
    for dep in dependant.dependencies:
        salida.extend(_cuerpos(dep))
    return salida


def _campos_de(modelo: type[BaseModel]) -> list[str]:
    nombres: list[str] = []
    for nombre, campo in modelo.model_fields.items():
        nombres.append(nombre)
        nombres.extend(
            _nombres(campo, "alias", "serialization_alias")
            + [v for v in [campo.validation_alias] if isinstance(v, str)]
        )
    return nombres


def violaciones_me(app: FastAPI, prefijo: str) -> list[str]:
    """Incumplimientos de las reglas de `/me/*` en las rutas bajo `prefijo` (vacía si no hay)."""
    app.openapi()
    fallos: list[str] = []
    for ruta in effective_routes(app)[0]:
        if ruta.path != prefijo and not ruta.path.startswith(prefijo + "/"):
            continue
        for metodo in sorted(ruta.methods - {"HEAD", "OPTIONS"}):
            etiqueta = f"{metodo} {ruta.path}"
            if not route_has_member_owner(ruta):
                fallos.append(f"{etiqueta}: sin require_member")
            if roles_de(ruta.dependant) != {"member"}:
                fallos.append(f"{etiqueta}: roles distintos de {{member}}")
            for origen, nombre in _params(ruta.dependant):
                if _es_socio(nombre):
                    fallos.append(f"{etiqueta}: parámetro de {origen} `{nombre}`")
            for nombres, modelos in _cuerpos(ruta.dependant):
                if any(_es_socio(n) for n in nombres):
                    fallos.append(f"{etiqueta}: campo de cuerpo `{nombres[0]}`")
                for modelo in modelos:
                    if any(_es_socio(n) for n in _campos_de(modelo)):
                        fallos.append(f"{etiqueta}: {modelo.__name__} tiene `member_id`")
                    if modelo.model_config.get("extra") != "forbid":
                        fallos.append(f"{etiqueta}: {modelo.__name__} sin extra=forbid")
    return sorted(set(fallos))


# Apps sintéticas --------------------------------------------------------------------------


class _CuerpoCerrado(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nota: str = ""


class _CuerpoAbierto(BaseModel):
    nota: str = ""


class _CuerpoConSocio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str = ""


def _app_sintetica(montar: Callable[[APIRouter], None]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    router = APIRouter()
    montar(router)
    app.include_router(router)
    return app


def test_una_ruta_correcta_no_da_violaciones() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(owner: OwnerDep, limit: int = 25) -> dict[str, str]:
            return {}

        @r.post("/me/y")
        async def y(owner: OwnerDep, cuerpo: _CuerpoCerrado) -> dict[str, str]:
            return {}

    assert violaciones_me(_app_sintetica(montar), "/me") == []


def test_una_ruta_sin_require_member_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(p: Annotated[Principal, Depends(require_role("member"))]) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert fallos == ["GET /me/x: sin require_member"]


async def _dependencia_con_marca_copiada() -> None:
    return None


_dependencia_con_marca_copiada.__apex_member_owner__ = True  # type: ignore[attr-defined]


def test_una_dependencia_que_copia_la_marca_no_es_require_member() -> None:
    """La marca sola no basta: la dependencia debe ser `require_member` (LOW de W0-3)."""

    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(
            f: Annotated[None, Depends(_dependencia_con_marca_copiada)],
            p: Annotated[Principal, Depends(require_role("member"))],
        ) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert fallos == ["GET /me/x: sin require_member"]


def test_una_ruta_que_admite_otro_rol_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(
            owner: OwnerDep, p: Annotated[Principal, Depends(require_role("admin"))]
        ) -> dict[str, str]:
            return {}

    assert violaciones_me(_app_sintetica(montar), "/me") == [
        "GET /me/x: roles distintos de {member}"
    ]


def test_un_parametro_member_id_falla_en_ruta_y_consulta() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/p/{member_id}")
        async def en_ruta(owner: OwnerDep, member_id: str) -> dict[str, str]:
            return {}

        @r.get("/me/q")
        async def en_consulta(owner: OwnerDep, member_id: str = "") -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert any("parámetro de ruta `member_id`" in f for f in fallos), fallos
    assert any("parámetro de consulta `member_id`" in f for f in fallos), fallos


def test_un_campo_member_id_en_el_cuerpo_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.post("/me/x")
        async def x(owner: OwnerDep, cuerpo: _CuerpoConSocio) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert any("_CuerpoConSocio tiene `member_id`" in f for f in fallos), fallos


def test_un_cuerpo_sin_extra_forbid_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.post("/me/x")
        async def x(owner: OwnerDep, cuerpo: _CuerpoAbierto) -> dict[str, str]:
            return {}

    assert violaciones_me(_app_sintetica(montar), "/me") == [
        "POST /me/x: _CuerpoAbierto sin extra=forbid"
    ]


class _Anidado(BaseModel):
    model_config = ConfigDict(extra="forbid")
    socio: str = Field(default="", alias="memberId")


class _ConAnidado(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hijo: _Anidado | None = None


class _ConLista(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hijos: list[_CuerpoAbierto] = []


def test_modelos_anidados_en_union_o_lista_y_alias_no_evaden() -> None:
    def montar(r: APIRouter) -> None:
        @r.post("/me/a")
        async def a(owner: OwnerDep, cuerpo: _ConAnidado) -> dict[str, str]:
            return {}

        @r.post("/me/b")
        async def b(owner: OwnerDep, cuerpo: _ConLista | None = None) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert any("POST /me/a: _Anidado tiene" in f for f in fallos), fallos
    assert any("POST /me/b: _CuerpoAbierto sin extra=forbid" in f for f in fallos), fallos


async def _dependencia_socio(x_member_id: Annotated[str, Header()] = "") -> str:
    return x_member_id


_ViaDependencia = Annotated[str, Depends(_dependencia_socio)]


def test_una_dependencia_anidada_con_member_id_en_cabecera_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(owner: OwnerDep, d: _ViaDependencia) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert any("parámetro de cabecera" in f for f in fallos), fallos


def test_un_alias_de_consulta_camel_case_falla() -> None:
    def montar(r: APIRouter) -> None:
        @r.get("/me/x")
        async def x(
            owner: OwnerDep, socio: Annotated[str, Query(alias="memberId")] = ""
        ) -> dict[str, str]:
            return {}

    fallos = violaciones_me(_app_sintetica(montar), "/me")
    assert any("parámetro de consulta `memberId`" in f for f in fallos), fallos


# App real ---------------------------------------------------------------------------------


def _app_real(settings: Settings) -> FastAPI:
    app = create_app(settings, run_migrations_on_startup=False)
    app.openapi()
    return app


def test_toda_ruta_me_de_la_app_real_cumple_las_reglas(settings_prueba: Settings) -> None:
    assert violaciones_me(_app_real(settings_prueba), ME_PREFIX) == []


def test_las_rutas_me_son_exactamente_me_routes(settings_prueba: Settings) -> None:
    rutas = {
        (metodo, ruta.path)
        for ruta in effective_routes(_app_real(settings_prueba))[0]
        if ruta.path == ME_PREFIX or ruta.path.startswith(ME_PREFIX + "/")
        for metodo in ruta.methods - {"HEAD", "OPTIONS"}
    }
    assert rutas == ME_ROUTES


def test_las_rutas_que_admiten_member_estan_fijadas(settings_prueba: Settings) -> None:
    admiten = {
        (metodo, ruta.path)
        for ruta in effective_routes(_app_real(settings_prueba))[0]
        if "member" in roles_de(ruta.dependant)
        for metodo in ruta.methods - {"HEAD", "OPTIONS"}
    }
    assert admiten == ME_ROUTES | MEMBER_FUERA_DE_ME
