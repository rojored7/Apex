"""`types.reveal` tiene una sola puerta fuera de `core/` (S3-B9b; D-4, S3-D59, N-01, N-21).

Por AST sobre `src/app` (salvo `app/core`, dueño del bus):
- la llamada a `reveal(...)` (como `types.reveal(...)`, `crypto_types.reveal(...)` o el
  nombre importado de `app.core.crypto.types`) está en `modules/members/detail.py`, dentro de la
  función `_decrypt_fields` (más la segunda puerta de la exportación, S5-B12); así ninguna
  ruta nueva descifra un campo de socio sin pasar por la
  función que recibe el propósito (`mask` en la ficha, `reveal` en B10);
- ningún archivo fuera de `core/` llama a `bus.decrypt(...)` (descifrar a mano saltaría el
  propósito y el `record_id` que pone `types.reveal`).

Controles con fuentes falsas: una llamada fuera de `_decrypt_fields`, un alias importado y un
`bus.decrypt` se detectan; la puerta legítima pasa.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "src" / "app"
PUERTA = ("modules/members/detail.py", "_decrypt_fields")
# S5-B12 (S5-D60, M-10): la exportación descifra por lote con propósito `export`; es la SEGUNDA
# y última puerta permitida (Rojo B12).
PUERTA_EXPORTACION = ("modules/members/exports.py", "_decrypt_batch")
# S9-A1 (S9-D15, L-2): la TERCERA puerta de `reveal` es la de las medidas del atleta; recibe UN
# campo de la tupla de cuatro y `purpose: Literal["reveal"]` y rechaza la fila anulada.
PUERTA_MEDIDAS = ("modules/athletes/metrics.py", "_decrypt_metric_field")
# S10-A2 (S10-D26): la CUARTA puerta, la única de `auth`: el correo de acceso de una cuenta `member`
# con los propósitos `auth_link` y `self`.
PUERTA_CORREO_DE_ACCESO = ("modules/auth/login_email.py", "_decrypt_login_email")
PUERTAS = {PUERTA, PUERTA_EXPORTACION, PUERTA_MEDIDAS, PUERTA_CORREO_DE_ACCESO}
TYPES_MODULE = "app.core.crypto.types"
BUS_MODULE = "app.core.crypto.bus"


def _alias(arbol: ast.AST) -> tuple[set[str], set[str], set[str]]:
    """`(módulos types, nombres de reveal, módulos bus)` con que el archivo los importa."""
    tipos: set[str] = set()
    reveals: set[str] = set()
    buses: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom) and nodo.module == TYPES_MODULE:
            reveals |= {a.asname or a.name for a in nodo.names if a.name == "reveal"}
        if isinstance(nodo, ast.ImportFrom) and nodo.module == "app.core.crypto":
            tipos |= {a.asname or a.name for a in nodo.names if a.name == "types"}
            buses |= {a.asname or a.name for a in nodo.names if a.name == "bus"}
        if isinstance(nodo, ast.Import):
            for a in nodo.names:
                if a.name == TYPES_MODULE:
                    tipos.add(a.asname or a.name)
                if a.name == BUS_MODULE:
                    buses.add(a.asname or a.name)
    return tipos, reveals, buses


def _texto(expr: ast.expr) -> str:
    return ast.unparse(expr)


def llamadas(fuente: str) -> tuple[list[tuple[str | None, int]], list[int]]:
    """`(reveal, decrypt)`: cada llamada a `reveal` con la función que la contiene (o `None`) y
    las líneas de `bus.decrypt(...)`."""
    arbol = ast.parse(fuente)
    tipos, reveals, buses = _alias(arbol)
    de_reveal: list[tuple[str | None, int]] = []
    de_decrypt: list[int] = []

    def visitar(nodo: ast.AST, funcion: str | None) -> None:
        for hijo in ast.iter_child_nodes(nodo):
            actual = funcion
            if isinstance(hijo, ast.FunctionDef | ast.AsyncFunctionDef):
                actual = hijo.name
            if isinstance(hijo, ast.Call):
                f = hijo.func
                if isinstance(f, ast.Name) and f.id in reveals:
                    de_reveal.append((actual, hijo.lineno))
                if isinstance(f, ast.Attribute) and f.attr == "reveal":
                    if _texto(f.value) in tipos or _texto(f.value).endswith("types"):
                        de_reveal.append((actual, hijo.lineno))
                if isinstance(f, ast.Attribute) and f.attr == "decrypt":
                    if _texto(f.value) in buses or _texto(f.value).endswith("bus"):
                        de_decrypt.append(hijo.lineno)
            visitar(hijo, actual)

    visitar(arbol, None)
    return de_reveal, de_decrypt


def _fuera_de_core() -> list[Path]:
    return sorted(
        p for p in APP.rglob("*.py") if not p.relative_to(APP).as_posix().startswith("core/")
    )


def test_reveal_solo_se_llama_en_decrypt_fields_de_members_detail() -> None:
    encontradas: list[tuple[str, str | None]] = []
    for archivo in _fuera_de_core():
        de_reveal, _ = llamadas(archivo.read_text(encoding="utf-8"))
        relativo = archivo.relative_to(APP).as_posix()
        encontradas.extend((relativo, funcion) for funcion, _ in de_reveal)
    assert PUERTA in encontradas
    assert set(encontradas) <= PUERTAS, encontradas


def test_las_cuatro_puertas_de_reveal_y_solo_una_vez_cada_una() -> None:
    """S5-B12 (S5-D60): `members/exports.py::_decrypt_batch` es la segunda puerta (un lote, una
    fila de `crypto_ops` por clase). S9-A1 (S9-D15): `athletes/metrics.py::_decrypt_metric_field`
    es la tercera; S10-A2: `auth/login_email.py::_decrypt_login_email` es la cuarta;
    la de adjuntos (`bus.decrypt`) sigue aparte."""
    encontradas: list[tuple[str, str | None]] = []
    for archivo in _fuera_de_core():
        de_reveal, _ = llamadas(archivo.read_text(encoding="utf-8"))
        relativo = archivo.relative_to(APP).as_posix()
        encontradas.extend((relativo, funcion) for funcion, _ in de_reveal)
    assert sorted(encontradas, key=str) == sorted(PUERTAS, key=str)


# S6-C1 (S6-D53, S6-D60): la TERCERA puerta de descifrado es la de los adjuntos. No es `reveal` (los
# adjuntos no son campos del socio) sino `bus.decrypt` dentro de `_decrypt_file`; la fila `download`
# de `audit_log` la escribe `attachments.service.open_attachment` (no hay evento
# `SensitiveFieldRevealed`).
PUERTA_ADJUNTOS = ("modules/attachments/files.py", "_decrypt_file")
CIFRADO_ADJUNTOS = ("modules/attachments/files.py", "_encrypt_file")


def llamadas_al_bus(fuente: str, metodo: str) -> list[tuple[str | None, int]]:
    """Cada `bus.<metodo>(...)` con la función que la contiene (o `None`)."""
    arbol = ast.parse(fuente)
    _, _, buses = _alias(arbol)
    salida: list[tuple[str | None, int]] = []

    def visitar(nodo: ast.AST, funcion: str | None) -> None:
        for hijo in ast.iter_child_nodes(nodo):
            actual = (
                hijo.name if isinstance(hijo, ast.FunctionDef | ast.AsyncFunctionDef) else funcion
            )
            if (
                isinstance(hijo, ast.Call)
                and isinstance(hijo.func, ast.Attribute)
                and hijo.func.attr == metodo
                and (_texto(hijo.func.value) in buses or _texto(hijo.func.value).endswith("bus"))
            ):
                salida.append((actual, hijo.lineno))
            visitar(hijo, actual)

    visitar(arbol, None)
    return salida


def _bus_fuera_de_core(metodo: str) -> list[tuple[str, str | None]]:
    return [
        (archivo.relative_to(APP).as_posix(), funcion)
        for archivo in _fuera_de_core()
        for funcion, _ in llamadas_al_bus(archivo.read_text(encoding="utf-8"), metodo)
    ]


def test_bus_decrypt_fuera_de_core_tiene_una_sola_puerta_la_de_attachments() -> None:
    """Conjunto exacto y una sola vez: `files.py::_decrypt_file`. Nadie más descifra a mano."""
    assert _bus_fuera_de_core("decrypt") == [PUERTA_ADJUNTOS]


def test_bus_encrypt_de_attachments_es_una_llamada_en_encrypt_file() -> None:
    """`_encrypt_file` es la única llamada a `bus.encrypt` del módulo `attachments`; los demás
    llamadores de `bus.encrypt` fuera de `core/` son de `members`."""
    llamadas_encrypt = _bus_fuera_de_core("encrypt")
    de_adjuntos = [c for c in llamadas_encrypt if c[0].startswith("modules/attachments/")]
    assert de_adjuntos == [CIFRADO_ADJUNTOS]
    ajenas = [
        c
        for c in llamadas_encrypt
        if not c[0].startswith(("modules/members/", "modules/attachments/", "modules/auth/"))
    ]
    assert ajenas == [], ajenas


def test_control_la_tercera_puerta_se_detecta_y_otra_funcion_no_pasa() -> None:
    cabecera = "from app.core.crypto import bus\n\n"
    bien = cabecera + "def _decrypt_file(b, i):\n    return bus.decrypt(b, i)\n"
    assert llamadas_al_bus(bien, "decrypt") == [("_decrypt_file", 4)]
    mal = cabecera + "async def open(b, i):\n    return bus.decrypt(b, i)\n"
    assert llamadas_al_bus(mal, "decrypt") == [("open", 4)]
    assert llamadas_al_bus(mal, "encrypt") == []


def test_attachments_no_llama_a_types_reveal() -> None:
    """Los adjuntos no son campos del socio: la tercera puerta no pasa por `types.reveal`."""
    for archivo in sorted((APP / "modules" / "attachments").rglob("*.py")):
        de_reveal, _ = llamadas(archivo.read_text(encoding="utf-8"))
        assert de_reveal == [], archivo.name


# Controles del analizador --------------------------------------------------------------------

FUENTE_PUERTA = """
from app.core.crypto import types

def _decrypt_fields(socio, campos, purpose):
    return {c: types.reveal(socio, c, purpose) for c in campos}
"""

FUENTE_MALA = """
from app.core.crypto import bus, types
from app.core.crypto.types import reveal as abrir
import app.core.crypto.types as tipos

def get(socio):
    return types.reveal(socio, "document", "mask")

def otra(socio):
    return abrir(socio, "phone", "reveal"), tipos.reveal(socio, "email", "mask")

def a_mano(blob, aad):
    return bus.decrypt(blob, aad)

valor = types.reveal(None, "document", "mask")
"""


def test_el_analizador_acepta_la_puerta() -> None:
    assert llamadas(FUENTE_PUERTA) == ([("_decrypt_fields", 5)], [])


def test_el_analizador_detecta_llamadas_fuera_de_la_puerta_alias_y_decrypt() -> None:
    de_reveal, de_decrypt = llamadas(FUENTE_MALA)
    assert sorted(de_reveal, key=lambda par: par[1]) == [
        ("get", 7),
        ("otra", 10),
        ("otra", 10),
        (None, 15),
    ]
    assert de_decrypt == [13]


# S5-B7 (S5-D27, S5-D32, M-9): el teléfono de un aviso sale por `contact_for_notification` ----


def test_notifications_no_descifra_a_mano_ni_importa_el_bus() -> None:
    """Ningún archivo de `modules/notifications/` llama a `types.reveal` ni a `bus.decrypt`, ni
    importa `app.core.crypto`: el teléfono del enlace de WhatsApp se obtiene solo con
    `members.service.contact_for_notification` (que audita `reveal` y escribe `crypto_ops`)."""
    archivos = sorted((APP / "modules" / "notifications").rglob("*.py"))
    assert archivos, "el módulo notifications debe existir"
    for archivo in archivos:
        fuente = archivo.read_text(encoding="utf-8")
        de_reveal, de_decrypt = llamadas(fuente)
        assert de_reveal == [] and de_decrypt == [], archivo.name
        assert "app.core.crypto" not in fuente, archivo.name


def test_el_router_de_attachments_no_abre_puertas_de_descifrado() -> None:
    """S6-C4 (US-150): la ruta de descarga solo llama al service; `files._decrypt_file` sigue siendo
    la única puerta de `bus.decrypt` (el conjunto exacto lo fija el test de arriba) y el router no
    importa el bus, `files` ni `types.reveal`. Rojo C4."""
    fuente = (APP / "modules" / "attachments" / "router.py").read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    importados = {
        (nodo.module or "") + "." + alias.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom)
        for alias in nodo.names
    } | {
        alias.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Import)
        for alias in nodo.names
    }
    assert not [m for m in importados if "crypto" in m or m.endswith(".files")], importados
    assert "decrypt" not in fuente and "reveal" not in fuente


# S9-A1 (S9-D15, L-2): la tercera puerta, la de las medidas del atleta ----------------------


def test_athletes_solo_descifra_en_la_puerta_de_metrics_y_no_llama_a_bus_decrypt() -> None:
    """Ningún archivo de `modules/athletes/` salvo `metrics.py` llama a `types.reveal`, y ninguno
    llama a `bus.decrypt`; en `metrics.py` la única llamada está en `_decrypt_metric_field`."""
    archivos = sorted((APP / "modules" / "athletes").rglob("*.py"))
    assert archivos, "el módulo athletes debe existir"
    for archivo in archivos:
        de_reveal, de_decrypt = llamadas(archivo.read_text(encoding="utf-8"))
        relativo = archivo.relative_to(APP).as_posix()
        assert de_decrypt == [], relativo
        if relativo == PUERTA_MEDIDAS[0]:
            assert [f for f, _ in de_reveal] == [PUERTA_MEDIDAS[1]], de_reveal
        else:
            assert de_reveal == [], relativo


def test_control_un_reveal_en_otro_archivo_de_athletes_no_es_una_puerta() -> None:
    fuente = (
        "from app.core.crypto import types"
        + chr(10)
        + chr(10)
        + "async def reveal_metric(metric):"
        + chr(10)
        + "    return types.reveal(metric, 'weight_g', 'reveal')"
        + chr(10)
    )
    de_reveal, _ = llamadas(fuente)
    assert de_reveal == [("reveal_metric", 4)]
    assert ("modules/athletes/service.py", "reveal_metric") not in PUERTAS
    assert ("modules/athletes/metrics.py", "reveal_metric") not in PUERTAS
    assert PUERTA_MEDIDAS in PUERTAS


def test_list_metrics_revealed_no_abre_una_puerta_nueva() -> None:
    """S10-B4 (S10-D31, S10-P11): la lectura en claro de las medidas del socio llama a la puerta
    `_decrypt_metric_field` dentro de `bus.batch` y NO a `types.reveal`; sigue habiendo tres
    puertas de `reveal` y la de `athletes` es solo `_decrypt_metric_field`."""
    fuente = (APP / "modules/athletes/metrics.py").read_text(encoding="utf-8")
    de_reveal, de_decrypt = llamadas(fuente)
    assert [f for f, _ in de_reveal] == ["_decrypt_metric_field"]
    assert de_decrypt == []
    arbol = ast.parse(fuente)
    funcion = next(
        n for n in ast.walk(arbol) if isinstance(n, ast.FunctionDef) and n.name == "_reveal_rows"
    )
    llamados = {_texto(n.func) for n in ast.walk(funcion) if isinstance(n, ast.Call)}
    assert "_decrypt_metric_field" in llamados
    assert "bus.batch" in llamados
    assert not {c for c in llamados if c.endswith("reveal") or c.endswith("decrypt")}
