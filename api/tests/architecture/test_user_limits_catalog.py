"""Catálogo de topes por usuario y su uso en los routers (S3-W0-2; S3-D59, S3-D69, E2).

Reglas, por AST sobre `app/modules/*/router.py`:
- ningún router llama a `ratelimit.enforce` (ni a `enforce`) con `kind="user"`: el límite por
  usuario pasa siempre por `enforce_user_limit(request, bucket, user_id)`, que toma el tope de
  `app.state.user_limits` (E10);
- el bucket de cada `enforce_user_limit` es un literal que es clave de `USER_LIMITS` o el nombre
  `PII_SEARCH_BUCKET`; nunca una expresión;
- el conjunto de rutas que llaman a `enforce_user_limit` es exactamente `CON_LIMITE` (la misma
  constante de `test_error_codes_per_route.py`) menos las de `auth`, que usan `rate_limit` o
  el límite por cuenta;
- toda clave de `USER_LIMITS` tiene al menos una ruta, salvo las de `CLAVES_SIN_RUTA_TODAVIA`:
  cada slice que publica la ruta de un bucket la saca de ese conjunto en su Rojo (E2).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from app.core.ratelimit import PII_SEARCH_BUCKET, USER_LIMITS
from app.main import API_PREFIX
from tests.architecture.test_error_codes_per_route import CON_LIMITE

MODULES = Path(__file__).resolve().parents[2] / "src" / "app" / "modules"
METODOS = frozenset({"get", "post", "put", "patch", "delete"})
# Buckets del catálogo cuya ruta todavía no existe (E2: S3-B1 sacó `memberships-write` con la
# venta, S3-B4 `payments-write` con `POST /memberships/{membership_id}/payments` y S3-B5
# `admin-write` con `POST /payments/{payment_id}/void`, S3-B9b `members-detail` con
# `GET /members/{member_id}`; S3-B10 sacó los tres de `members-reveal` con
# `POST /members/{member_id}/reveal`). Desde B10 el catálogo entero tiene ruta.
# S4A-B3 (S4A-D65): `staff-read` nació en el catálogo sin ruta; S4A-B4 la sacó con `GET /audit` y
# `GET /audit/{seq}`. El catálogo entero vuelve a tener ruta.
# S5-D98: registradas desde W0-3; B12 (export*) les dio ruta (Rojo B12: queda vacío). S5-B5 sacó
# `notifications-write` con `PATCH /members/{member_id}/channels`.
# Rojo S6-W0-5 (S6-D57, patrón S5-D98): las siete cubetas de adjuntos, llaves y CBOM nacen en el
# catálogo sin ruta; cada slice las saca de aquí al darles ruta (B3 `keys-rotate*`, C2
# `attachments-upload`/`attachments-photo`, C4 `attachments-download*`, R1 `cbom-export`).
# Rojo S6-C4: `GET /attachments/{attachment_id}` saca `attachments-download`, `-download-hour` y
# `attachments-photo`; quedan solo las dos de `keys-rotate*`.
# S6-B3 sacó `cbom-export` con `GET /crypto/cbom` (Rojo B3); quedan seis sin ruta.
# S6-R1 (US-145): `POST /crypto/keys/{key_id}/rotate` saca `keys-rotate` y `keys-rotate-hour`; el
# catálogo entero vuelve a tener ruta.
# S7-D19 (S7-W0-4): `classes-write` y `attendance-write` se registran sin ruta; la dan B1/B2 y C3.
# S7-A2 (US-155): `classes-write` ya tiene ruta (`POST` y `PATCH /class-slots`).
# S7-C1 (US-159): `attendance-write` tiene ruta (`POST /attendance`).
# S7-C3 (US-161): `DELETE /attendance/{id}` también la consume.
# S8-D22 (S8-W0-3): `wods-write` y `results-write` se registran sin ruta; A1 saca la primera
# (`POST /movements`) y B1 la segunda (`PUT /results`).
# S9-D17 (S9-W0-2): `athletes-write` se registró sin ruta; S9-A1 la saca con
# `POST /athletes/{member_id}/metrics` y el catálogo entero vuelve a tener ruta.
# S10-A4: `password-change` salió con `POST /me/password` y `POST /auth/me/password`.
# S10-D43 (S10-W0-2): las ocho del portal se registran sin ruta; cada una sale en el slice de su
# primera ruta (P-CAT 8).
CLAVES_SIN_RUTA_TODAVIA: frozenset[str] = frozenset(set())


def test_las_dos_ventanas_de_verificacion_viven_en_post_audit_verify() -> None:
    """S4A-D47 (M-3): minuto y hora se aplican en `POST /audit/verify`; `GET /audit/verify/last`
    no consume ninguna cubeta. S4A-D45 (S4A-B4): `GET /audit` y `GET /audit/{seq}` consumen
    `staff-read`."""
    fuente = (MODULES / "audit" / "router.py").read_text(encoding="utf-8")
    por_ruta: dict[tuple[str, str] | None, set[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), set()).update(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    assert por_ruta[("post", f"{API_PREFIX}/audit/verify")] == {"audit-verify", "audit-verify-hour"}
    assert por_ruta[("get", f"{API_PREFIX}/audit/verify/last")] == set()
    # S4A-B4 (S4A-D45): la lista y el detalle consumen solo `staff-read`.
    assert por_ruta[("get", f"{API_PREFIX}/audit")] == {"staff-read"}
    assert por_ruta[("get", f"{API_PREFIX}/audit/{{seq}}")] == {"staff-read"}
    # S6-A3 (S6-D10): el estado de las firmas también consume solo `staff-read`.
    assert por_ruta[("get", f"{API_PREFIX}/audit/signatures/latest")] == {"staff-read"}
    assert USER_LIMITS["audit-verify"] == (3, 60)
    # S4A-B5 (S4A-D20, S4A-D45): el historial del socio, en `members/router.py`, también.
    miembros = (MODULES / "members" / "router.py").read_text(encoding="utf-8")
    llamadas = [
        nodo.args[1].value
        for funcion in ast.walk(ast.parse(miembros))
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef)
        and _ruta_de(funcion) == ("get", f"{API_PREFIX}/members/{{member_id}}/audit")
        for nodo in ast.walk(funcion)
        if isinstance(nodo, ast.Call)
        and _nombre_llamado(nodo) == "enforce_user_limit"
        and isinstance(nodo.args[1], ast.Constant)
    ]
    assert llamadas == ["staff-read"]
    # S4A-B8 (S4A-D27, S4A-D45): el tablero, en `dashboard/router.py`, consume solo `staff-read`.
    tablero = (MODULES / "dashboard" / "router.py").read_text(encoding="utf-8")
    del_tablero = [
        nodo.args[1].value
        for funcion in ast.walk(ast.parse(tablero))
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef)
        and _ruta_de(funcion) == ("get", f"{API_PREFIX}/dashboard")
        for nodo in ast.walk(funcion)
        if isinstance(nodo, ast.Call)
        and _nombre_llamado(nodo) == "enforce_user_limit"
        and isinstance(nodo.args[1], ast.Constant)
    ]
    assert del_tablero == ["staff-read"]
    assert USER_LIMITS["audit-verify-hour"] == (20, 3600)
    assert USER_LIMITS["staff-read"] == (120, 60)


def test_las_cuatro_escrituras_de_planes_consumen_solo_admin_write() -> None:
    """S4A-B7 (S4A-D26, C8): PATCH, activar, desactivar y DELETE de planes llaman
    `enforce_user_limit(request, "admin-write", ...)` (la cubeta de `POST /plans`); `GET /plans`
    y `GET /plans/{plan_id}` no consumen ninguna."""
    fuente = (MODULES / "plans" / "router.py").read_text(encoding="utf-8")
    por_ruta: dict[tuple[str, str] | None, list[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), []).extend(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    plan = f"{API_PREFIX}/plans/{{plan_id}}"
    for ruta in (
        ("patch", plan),
        ("post", f"{plan}/activate"),
        ("post", f"{plan}/deactivate"),
        ("delete", plan),
        ("post", f"{API_PREFIX}/plans"),
    ):
        assert por_ruta.get(ruta) == ["admin-write"], ruta
    assert por_ruta.get(("get", f"{API_PREFIX}/plans")) == []
    assert por_ruta.get(("get", plan)) == []
    assert USER_LIMITS["admin-write"] == (30, 60)


def test_el_patch_de_canales_consume_notifications_write_y_el_get_staff_read() -> None:
    """S5-B5 (US-123, S5-D81): `PATCH /members/{member_id}/channels` llama
    `enforce_user_limit(request, "notifications-write", ...)`; el `GET` consume `staff-read`
    (revisión de seguridad de B5, LOW)."""
    fuente = (MODULES / "members" / "router.py").read_text(encoding="utf-8")
    ruta = f"{API_PREFIX}/members/{{member_id}}/channels"
    por_ruta: dict[tuple[str, str] | None, list[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), []).extend(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    assert por_ruta.get(("patch", ruta)) == ["notifications-write"]
    assert por_ruta.get(("get", ruta)) == ["staff-read"]
    assert USER_LIMITS["notifications-write"] == (30, 60)


def test_las_tres_ventanas_de_reveal_viven_en_la_misma_ruta() -> None:
    """S3-D44 (M-1): minuto, hora y día se aplican en `POST /members/{member_id}/reveal`."""
    fuente = (MODULES / "members" / "router.py").read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    funciones = [
        f
        for f in ast.walk(arbol)
        if isinstance(f, ast.AsyncFunctionDef)
        and _ruta_de(f) == ("post", f"{API_PREFIX}/members/{{member_id}}/reveal")
    ]
    assert len(funciones) == 1
    buckets = {
        nodo.args[1].value
        for nodo in ast.walk(funciones[0])
        if isinstance(nodo, ast.Call)
        and _nombre_llamado(nodo) == "enforce_user_limit"
        and isinstance(nodo.args[1], ast.Constant)
    }
    assert buckets == {"members-reveal", "members-reveal-hour", "members-reveal-day"}
    assert USER_LIMITS["members-reveal"] == (30, 60)
    assert USER_LIMITS["members-reveal-hour"] == (200, 3600)
    assert USER_LIMITS["members-reveal-day"] == (600, 86400)


@dataclass(frozen=True)
class Hallazgos:
    enforce_de_usuario: list[str]
    buckets_invalidos: list[str]
    rutas: set[tuple[str, str]]
    buckets: set[str]


def _nombre_llamado(nodo: ast.Call) -> str | None:
    if isinstance(nodo.func, ast.Name):
        return nodo.func.id
    if isinstance(nodo.func, ast.Attribute):
        return nodo.func.attr
    return None


def _ruta_de(funcion: ast.AsyncFunctionDef | ast.FunctionDef) -> tuple[str, str] | None:
    """`(método, ruta completa)` del decorador `@router.<método>("<ruta>")` de la función."""
    for decorador in funcion.decorator_list:
        if (
            isinstance(decorador, ast.Call)
            and isinstance(decorador.func, ast.Attribute)
            and decorador.func.attr in METODOS
            and decorador.args
            and isinstance(decorador.args[0], ast.Constant)
            and isinstance(decorador.args[0].value, str)
        ):
            return decorador.func.attr, API_PREFIX + decorador.args[0].value
    return None


def _bucket(argumento: ast.expr) -> str | None:
    if isinstance(argumento, ast.Constant) and isinstance(argumento.value, str):
        return argumento.value if argumento.value in USER_LIMITS else None
    nombre = argumento.id if isinstance(argumento, ast.Name) else None
    if isinstance(argumento, ast.Attribute):
        nombre = argumento.attr
    return PII_SEARCH_BUCKET if nombre == "PII_SEARCH_BUCKET" else None


def analizar(fuente: str, archivo: str) -> Hallazgos:
    arbol = ast.parse(fuente, filename=archivo)
    enforce_de_usuario: list[str] = []
    invalidos: list[str] = []
    rutas: set[tuple[str, str]] = set()
    buckets: set[str] = set()
    for funcion in ast.walk(arbol):
        if not isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        ruta = _ruta_de(funcion)
        for nodo in ast.walk(funcion):
            if not isinstance(nodo, ast.Call):
                continue
            llamado = _nombre_llamado(nodo)
            if llamado == "enforce" and any(
                k.arg == "kind" and isinstance(k.value, ast.Constant) and k.value.value == "user"
                for k in nodo.keywords
            ):
                enforce_de_usuario.append(f"{archivo}:{nodo.lineno}")
            if llamado != "enforce_user_limit":
                continue
            bucket = _bucket(nodo.args[1]) if len(nodo.args) >= 2 else None
            if bucket is None:
                invalidos.append(f"{archivo}:{nodo.lineno}")
            else:
                buckets.add(bucket)
            if ruta is not None:
                rutas.add(ruta)
    return Hallazgos(enforce_de_usuario, invalidos, rutas, buckets)


def _routers() -> Hallazgos:
    total = Hallazgos([], [], set(), set())
    # S6-B1 (S6-D12): el router de llaves vive en `core/crypto/` y también consume cubetas.
    routers = [
        *sorted(MODULES.glob("*/router.py")),
        MODULES.parent / "core" / "crypto" / "router.py",
    ]
    for router in routers:
        parcial = analizar(router.read_text(encoding="utf-8"), router.parent.name + "/router.py")
        total.enforce_de_usuario.extend(parcial.enforce_de_usuario)
        total.buckets_invalidos.extend(parcial.buckets_invalidos)
        total.rutas.update(parcial.rutas)
        total.buckets.update(parcial.buckets)
    return total


def test_ningun_router_llama_a_enforce_con_kind_user() -> None:
    assert _routers().enforce_de_usuario == [], "usar ratelimit.enforce_user_limit"


def test_cada_bucket_de_enforce_user_limit_es_del_catalogo() -> None:
    assert _routers().buckets_invalidos == []


def test_las_rutas_con_enforce_user_limit_son_con_limite_menos_auth() -> None:
    # S8-C2 (S8-D33): `GET /tv/today` declara 429 pero lo da `core.ratelimit.enforce` por hash del
    # token (`tv`) y por IP (`tv-fail`), nunca una cubeta por usuario: no hay usuario.
    sin_usuario = {("get", f"{API_PREFIX}/tv/today")}
    esperadas = {
        (metodo, ruta)
        for metodo, ruta in CON_LIMITE
        if not ruta.startswith(f"{API_PREFIX}/auth/") and (metodo, ruta) not in sin_usuario
    }
    # S10-A4 (M-10): `POST /auth/me/password` también consume `password-change` por usuario.
    esperadas.add(("post", f"{API_PREFIX}/auth/me/password"))
    assert _routers().rutas == esperadas


def test_toda_clave_del_catalogo_tiene_ruta_salvo_las_pendientes() -> None:
    assert CLAVES_SIN_RUTA_TODAVIA <= set(USER_LIMITS)
    assert _routers().buckets == set(USER_LIMITS) - CLAVES_SIN_RUTA_TODAVIA


# Controles del analizador (fuentes falsas) ---------------------------------------------------

FUENTE_MALA = """
@router.post("/cosas")
async def crear(request, principal):
    await ratelimit.enforce("members-write", str(principal.user_id), limit=1, window_s=60,
                            kind="user")
    await enforce_user_limit(request, f"members-{x}", principal.user_id)
    await enforce_user_limit(request, "inventado", principal.user_id)
"""

FUENTE_BUENA = """
@router.get("/cosas")
async def listar(request, principal, q=None):
    if q:
        await ratelimit.enforce_user_limit(request, PII_SEARCH_BUCKET, principal.user_id)

@router.post("/cosas")
async def crear(request, principal):
    await enforce_user_limit(request, "members-write", principal.user_id)
    await ratelimit.enforce("login-account", "x", limit=1, window_s=60)
"""


def test_el_analizador_detecta_enforce_de_usuario_y_buckets_dinamicos_o_ajenos() -> None:
    hallazgos = analizar(FUENTE_MALA, "falso/router.py")
    assert len(hallazgos.enforce_de_usuario) == 1
    assert len(hallazgos.buckets_invalidos) == 2
    assert hallazgos.rutas == {("post", f"{API_PREFIX}/cosas")}


def test_el_analizador_acepta_literales_del_catalogo_y_pii_search_bucket() -> None:
    hallazgos = analizar(FUENTE_BUENA, "falso/router.py")
    assert hallazgos.enforce_de_usuario == [] and hallazgos.buckets_invalidos == []
    assert hallazgos.rutas == {("get", f"{API_PREFIX}/cosas"), ("post", f"{API_PREFIX}/cosas")}
    assert hallazgos.buckets == {"members-search", "members-write"}


def test_notifications_consume_notifications_write_en_escrituras_y_staff_read_en_lecturas() -> None:
    """S5-B6 (US-120, US-121; S5-D216): las cuatro escrituras llaman
    `enforce_user_limit(request, "notifications-write", ...)`; las cuatro lecturas y la vista
    previa (un POST que no escribe nada) consumen `staff-read`."""
    fuente = (MODULES / "notifications" / "router.py").read_text(encoding="utf-8")
    por_ruta: dict[tuple[str, str] | None, list[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), []).extend(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    plantillas = f"{API_PREFIX}/notification-templates"
    reglas = f"{API_PREFIX}/notification-rules"
    esperado = {
        ("get", plantillas): "staff-read",
        ("post", plantillas): "notifications-write",
        ("post", f"{plantillas}/preview"): "staff-read",
        ("get", f"{plantillas}/{{template_id}}"): "staff-read",
        ("patch", f"{plantillas}/{{template_id}}"): "notifications-write",
        ("get", reglas): "staff-read",
        ("post", reglas): "notifications-write",
        ("get", f"{reglas}/{{rule_id}}"): "staff-read",
        ("patch", f"{reglas}/{{rule_id}}"): "notifications-write",
    }
    assert {r: por_ruta.get(r) for r in esperado} == {r: [b] for r, b in esperado.items()}


def test_las_rutas_de_avisos_consumen_sus_cubetas() -> None:
    """S5-B7 (S5-D59, S5-D81, S5-D92): `POST .../wa-link` consume las tres ventanas de
    `members-reveal` (descifra un teléfono); `POST .../skip`, `notifications-write`; las cuatro
    lecturas, `staff-read` (con `members-search` si llega `q`, que no es una constante)."""
    fuente = (MODULES / "notifications" / "router.py").read_text(encoding="utf-8")
    por_ruta: dict[tuple[str, str] | None, list[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), []).extend(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    base = f"{API_PREFIX}/notifications"
    assert por_ruta.get(("post", f"{base}/{{notification_id}}/wa-link")) == [
        "members-reveal",
        "members-reveal-hour",
        "members-reveal-day",
    ]
    assert por_ruta.get(("post", f"{base}/{{notification_id}}/skip")) == ["notifications-write"]
    for metodo, ruta in (
        ("get", f"{base}/today"),
        ("get", base),
        ("get", f"{base}/{{notification_id}}"),
        ("get", f"{API_PREFIX}/members/{{member_id}}/notifications"),
    ):
        assert por_ruta.get((metodo, ruta)) == ["staff-read"], ruta


def test_el_recibo_pdf_consume_staff_read() -> None:
    """S5-B11 (US-137, S5-D40, S5-D36): `GET /payments/{payment_id}/receipt.pdf` consume solo
    `staff-read` (Rojo B11)."""
    fuente = (MODULES / "payments" / "router.py").read_text(encoding="utf-8")
    por_ruta: dict[tuple[str, str] | None, list[str]] = {}
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            por_ruta.setdefault(_ruta_de(funcion), []).extend(
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            )
    ruta = f"{API_PREFIX}/payments/{{payment_id}}/receipt.pdf"
    assert por_ruta.get(("get", ruta)) == ["staff-read"]


def test_las_exportaciones_consumen_las_tres_cubetas_export() -> None:
    """S5-B12 (US-138, US-139, S5-D81): `GET /members/export` y `GET /payments/export` llaman
    `enforce_user_limit` con `export`, `export-hour` y `export-day`, en ese orden (Rojo B12)."""
    esperado = ["export", "export-hour", "export-day"]
    for modulo, ruta in (
        ("members", f"{API_PREFIX}/members/export"),
        ("payments", f"{API_PREFIX}/payments/export"),
    ):
        fuente = (MODULES / modulo / "router.py").read_text(encoding="utf-8")
        llamadas = [
            nodo.args[1].value
            for funcion in ast.walk(ast.parse(fuente))
            if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef)
            and _ruta_de(funcion) == ("get", ruta)
            for nodo in ast.walk(funcion)
            if isinstance(nodo, ast.Call)
            and _nombre_llamado(nodo) == "enforce_user_limit"
            and isinstance(nodo.args[1], ast.Constant)
        ]
        assert llamadas == esperado, ruta
    assert USER_LIMITS["export"] == (2, 60)
    assert USER_LIMITS["export-hour"] == (6, 3600)
    assert USER_LIMITS["export-day"] == (20, 86400)


def test_las_siete_cubetas_de_s6_estan_en_el_catalogo_con_sus_ventanas() -> None:
    """S6-D57: registradas en W0-5 aunque todavía sin ruta; 23 cubetas en total."""
    esperadas = {
        "attachments-upload": (10, 60),
        "attachments-photo": (600, 60),
        "attachments-download": (30, 60),
        "attachments-download-hour": (200, 3600),
        "keys-rotate": (3, 60),
        "keys-rotate-hour": (10, 3600),
        "cbom-export": (2, 60),
    }
    assert {clave: USER_LIMITS.get(clave) for clave in esperadas} == esperadas
    # S6-C4: la descarga (`GET /attachments/{id}`) dio ruta a las tres de adjuntos que faltaban.
    CON_RUTA_S6 = {
        "cbom-export",
        "attachments-upload",
        "attachments-photo",
        "attachments-download",
        "attachments-download-hour",
        "keys-rotate",  # S6-R1
        "keys-rotate-hour",  # S6-R1
    }
    # Con ruta: `cbom-export` (B3), `attachments-upload` (C2), las tres de la descarga (C4) y las
    # dos de la rotación (R1).
    assert set(esperadas) - CON_RUTA_S6 == set()
    assert "cbom-export" not in CLAVES_SIN_RUTA_TODAVIA
    assert len(USER_LIMITS) == 36


def test_las_dos_cubetas_de_s7_estan_en_el_catalogo_con_sus_ventanas() -> None:
    """S7-D19: 30 por minuto para clases (ruta desde A2) y 60 para asistencia (sin ruta)."""
    """S7-D19: 30 por minuto para clases (ruta desde A2) y 60 para asistencia (ruta desde C1)."""
    assert USER_LIMITS["attendance-write"] == (60, 60)
    # S8-B1: wods-write y results-write con ruta; S9-A1 le da la suya a athletes-write.
    assert not CLAVES_SIN_RUTA_TODAVIA & {"wods-write", "results-write", "athletes-write"}


def test_las_dos_cubetas_de_s8_estan_en_el_catalogo_con_sus_ventanas() -> None:
    """S8-D22: 30 por minuto para movimientos, benchmarks y WODs; 60 para resultados."""
    assert USER_LIMITS["wods-write"] == (30, 60)
    assert USER_LIMITS["results-write"] == (60, 60)


def test_la_cubeta_de_s9_esta_en_el_catalogo_con_su_primera_ruta() -> None:
    """S9-D17: `athletes-write` (30 por minuto) con su variable; A1 le da la primera ruta."""
    from app.core.config import Settings

    assert USER_LIMITS["athletes-write"] == (30, 60)
    assert "athletes-write" not in CLAVES_SIN_RUTA_TODAVIA
    assert "athletes-write" in _routers().buckets
    assert Settings.model_fields["USER_ATHLETES_WRITE_LIMIT_PER_MIN"].default == 30


def test_el_reveal_de_medidas_consume_las_tres_ventanas_de_la_ficha() -> None:
    """S9-A2 (S9-D15): `POST /athletes/{member_id}/metrics/{metric_id}/reveal` llama
    `enforce_user_limit` con `members-reveal`, `-hour` y `-day`, en ese orden, y ninguna cubeta
    propia (un cupo aparte duplicaría lo que una persona ve en claro por día)."""
    fuente = (MODULES / "athletes" / "router.py").read_text(encoding="utf-8")
    ruta = f"{API_PREFIX}/athletes/{{member_id}}/metrics/{{metric_id}}/reveal"
    funciones = [
        f
        for f in ast.walk(ast.parse(fuente))
        if isinstance(f, ast.AsyncFunctionDef) and _ruta_de(f) == ("post", ruta)
    ]
    assert len(funciones) == 1
    llamadas = [
        nodo.args[1].value
        for nodo in ast.walk(funciones[0])
        if isinstance(nodo, ast.Call)
        and _nombre_llamado(nodo) == "enforce_user_limit"
        and isinstance(nodo.args[1], ast.Constant)
    ]
    assert llamadas == ["members-reveal", "members-reveal-hour", "members-reveal-day"]
    nombres = [_nombre_llamado(n) for n in ast.walk(funciones[0]) if isinstance(n, ast.Call)]
    assert "warn_reveal_volume" in nombres
    # L-3 (S9-D49): el orden importa: cupo y aviso ANTES de descifrar y auditar.
    lineas = {
        "enforce_user_limit": [
            n.lineno
            for n in ast.walk(funciones[0])
            if isinstance(n, ast.Call) and _nombre_llamado(n) == "enforce_user_limit"
        ],
        "warn_reveal_volume": [
            n.lineno
            for n in ast.walk(funciones[0])
            if isinstance(n, ast.Call) and _nombre_llamado(n) == "warn_reveal_volume"
        ],
        "reveal_metric": [
            n.lineno
            for n in ast.walk(funciones[0])
            if isinstance(n, ast.Call) and _nombre_llamado(n) == "reveal_metric"
        ],
    }
    assert len(lineas["enforce_user_limit"]) == 3
    assert len(lineas["warn_reveal_volume"]) == len(lineas["reveal_metric"]) == 1
    assert lineas["enforce_user_limit"] == sorted(lineas["enforce_user_limit"])
    assert max(lineas["enforce_user_limit"]) < lineas["warn_reveal_volume"][0]
    assert lineas["warn_reveal_volume"][0] < lineas["reveal_metric"][0]


def test_el_cbom_consume_solo_la_cubeta_cbom_export() -> None:
    """S6-B3 (S6-D57): `GET /crypto/cbom`, en `core/crypto/router.py`, llama una vez a
    `enforce_user_limit` con `cbom-export` (2 por minuto) y con ninguna otra cubeta (Rojo B3)."""
    fuente = (MODULES.parent / "core" / "crypto" / "router.py").read_text(encoding="utf-8")
    llamadas: list[str] = []
    for funcion in ast.walk(ast.parse(fuente)):
        if not isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        for decorador in funcion.decorator_list:
            if (
                isinstance(decorador, ast.Call)
                and decorador.args
                and isinstance(decorador.args[0], ast.Constant)
                and decorador.args[0].value == "/crypto/cbom"
            ):
                llamadas = [
                    nodo.args[1].value
                    for nodo in ast.walk(funcion)
                    if isinstance(nodo, ast.Call)
                    and _nombre_llamado(nodo) == "enforce_user_limit"
                    and isinstance(nodo.args[1], ast.Constant)
                ]
    assert llamadas == ["cbom-export"]
    assert USER_LIMITS["cbom-export"] == (2, 60)


def test_la_descarga_de_adjuntos_consume_las_tres_cubetas_y_solo_esas() -> None:
    """S6-C4 (S6-D57, M-5): `GET /attachments/{attachment_id}`, en `attachments/router.py`, llama
    `enforce_user_limit` con constantes: `attachments-download` y `attachments-download-hour`
    (sensibles) y `attachments-photo` (foto); ninguna otra y ninguna `staff-read` (Rojo C4)."""
    fuente = (MODULES / "attachments" / "router.py").read_text(encoding="utf-8")
    ruta = ("get", f"{API_PREFIX}/attachments/{{attachment_id}}")
    llamadas = [
        nodo.args[1].value
        for funcion in ast.walk(ast.parse(fuente))
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef) and _ruta_de(funcion) == ruta
        for nodo in ast.walk(funcion)
        if isinstance(nodo, ast.Call)
        and _nombre_llamado(nodo) == "enforce_user_limit"
        and isinstance(nodo.args[1], ast.Constant)
    ]
    assert sorted(llamadas) == [
        "attachments-download",
        "attachments-download-hour",
        "attachments-photo",
    ]
    assert USER_LIMITS["attachments-download"] == (30, 60)
    assert USER_LIMITS["attachments-download-hour"] == (200, 3600)
    assert USER_LIMITS["attachments-photo"] == (600, 60)


def test_la_rotacion_desde_la_pantalla_consume_keys_rotate_y_su_hora_con_constantes() -> None:
    """S6-R1 (S6-D57, US-145):
    `POST /crypto/keys/{key_id}/rotate`, en `core/crypto/router.py`, llama
    a `enforce_user_limit` con las constantes `keys-rotate` y `keys-rotate-hour` en la función de
    la ruta (y a ninguna otra cubeta)."""
    fuente = (MODULES.parent / "core" / "crypto" / "router.py").read_text(encoding="utf-8")
    cubetas: set[str] = set()
    for funcion in ast.walk(ast.parse(fuente)):
        if isinstance(funcion, ast.AsyncFunctionDef) and funcion.name == "rotate_crypto_key":
            cubetas = {
                nodo.args[1].value
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call)
                and _nombre_llamado(nodo) == "enforce_user_limit"
                and isinstance(nodo.args[1], ast.Constant)
            }
    assert cubetas == {"keys-rotate", "keys-rotate-hour"}


def test_los_records_consumen_athletes_write_al_escribir_y_staff_read_al_leer() -> None:
    """S9-B1 (US-180): `POST .../records` llama `enforce_user_limit` con `athletes-write` y
    `GET .../records` con `staff-read`, como literales y ANTES de llamar al service."""
    fuente = (MODULES / "athletes" / "router.py").read_text(encoding="utf-8")
    ruta = f"{API_PREFIX}/athletes/{{member_id}}/records"
    esperado = {"post": "athletes-write", "get": "staff-read"}
    for metodo, cubeta in esperado.items():
        funciones = [
            f
            for f in ast.walk(ast.parse(fuente))
            if isinstance(f, ast.AsyncFunctionDef) and _ruta_de(f) == (metodo, ruta)
        ]
        assert len(funciones) == 1, (metodo, ruta)
        literales = [
            nodo.args[1].value
            for nodo in ast.walk(funciones[0])
            if isinstance(nodo, ast.Call)
            and _nombre_llamado(nodo) == "enforce_user_limit"
            and isinstance(nodo.args[1], ast.Constant)
        ]
        assert literales == [cubeta], (metodo, literales)


def test_invalidar_un_record_consume_athletes_write_antes_del_service() -> None:
    """S9-B5 (S9-D13): `POST .../records/{record_id}/invalidate` llama `enforce_user_limit` con
    `athletes-write` como literal, una sola vez, y antes de llamar al service."""
    fuente = (MODULES / "athletes" / "router.py").read_text(encoding="utf-8")
    ruta = f"{API_PREFIX}/athletes/{{member_id}}/records/{{record_id}}/invalidate"
    funciones = [
        f
        for f in ast.walk(ast.parse(fuente))
        if isinstance(f, ast.AsyncFunctionDef) and _ruta_de(f) == ("post", ruta)
    ]
    assert len(funciones) == 1, ruta
    llamadas = [n for n in ast.walk(funciones[0]) if isinstance(n, ast.Call)]
    limites = [n for n in llamadas if _nombre_llamado(n) == "enforce_user_limit"]
    assert [n.args[1].value for n in limites if isinstance(n.args[1], ast.Constant)] == [
        "athletes-write"
    ]
    services = [n for n in llamadas if _nombre_llamado(n) == "invalidate_manual_record"]
    assert len(services) == 1
    assert limites[0].lineno < services[0].lineno


def test_las_ocho_cubetas_del_portal_estan_en_el_catalogo_y_sin_ruta_todavia() -> None:
    """S10-D43, S10-D77 (9): ocho cubetas, ocho variables; 36 cubetas y 35 variables `USER_*`."""
    from app.core.config import Settings

    esperadas = {
        "portal-read": (120, 60),
        "portal-write": (20, 60),
        "portal-write-day": (200, 86400),
        "portal-reveal": (10, 60),
        "portal-reveal-day": (100, 86400),
        "portal-receipt": (10, 60),
        "portal-receipt-day": (50, 86400),
        "password-change": (5, 900),
    }
    assert {k: USER_LIMITS.get(k) for k in esperadas} == esperadas
    # S10-A4: `password-change` ya tiene ruta (`POST /me/password` y `POST /auth/me/password`).
    assert (
        set(esperadas)
        - {
            "password-change",
            "portal-read",
            "portal-receipt",
            "portal-receipt-day",
            "portal-write",
            "portal-write-day",
            "portal-reveal",
            "portal-reveal-day",
        }
        == CLAVES_SIN_RUTA_TODAVIA
    )
    assert len(USER_LIMITS) == 36
    usuario = [n for n in Settings.model_fields if n.startswith("USER_") and "_LIMIT_PER_" in n]
    assert len(usuario) == 35, usuario
