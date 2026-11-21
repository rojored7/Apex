"""Tamaño de archivos y funciones de `api/src` (revisión Python H1 y M7; reglas de estilo del
equipo: archivos de 800 líneas como máximo y funciones de 50).

Antes `auth/service.py` tenía 1257 líneas y `main.create_app`, `change_password` y
`update_user` pasaban de 50. La prueba cuenta líneas físicas (docstrings incluidos) y, para las
funciones, de la línea del `def` a la última del cuerpo.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "app"
MAX_LINEAS_ARCHIVO = 800
MAX_LINEAS_FUNCION = 50


def _archivos() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def test_hay_archivos_que_medir() -> None:
    assert len(_archivos()) > 50


def test_ningun_archivo_supera_800_lineas() -> None:
    largos = [
        f"{p.relative_to(SRC).as_posix()}: {n}"
        for p in _archivos()
        if (n := len(p.read_text(encoding="utf-8").splitlines())) > MAX_LINEAS_ARCHIVO
    ]
    assert largos == [], "\n".join(largos)


def test_ninguna_funcion_supera_50_lineas() -> None:
    largas: list[str] = []
    for p in _archivos():
        arbol = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
                lineas = (nodo.end_lineno or nodo.lineno) - nodo.lineno + 1
                if lineas > MAX_LINEAS_FUNCION:
                    largas.append(f"{p.relative_to(SRC).as_posix()}:{nodo.lineno} {nodo.name}")
    assert largas == [], "\n".join(largas)


def test_los_archivos_de_b1_se_miden() -> None:
    """S4B-B1: `seed/**`, `imports/**` y `cli_ops/**` están dentro de lo que se mide (rglob)."""
    medidos = {p.relative_to(SRC).as_posix() for p in _archivos()}
    assert {
        "seed/apply.py",
        "seed/dataset.py",
        "imports/members_xlsx.py",
        "imports/report.py",
        "cli_ops/seed_demo.py",
        "cli_ops/import_members.py",
    } <= medidos


# S4B-B3b: las cuatro funciones de la rotación (S4B-D39, D95) ----------------------------------

FUNCIONES_DE_ROTACION = ("start_rotation", "reencrypt_batch", "rotate_index", "retire_key")
ARCHIVOS_DE_ROTACION = ("core/crypto/service.py", "core/crypto/rotation.py")
"""`rotation.py` solo existe si `service.py` pasa de 600 líneas (S4B-D95)."""


def _es_stub(funcion: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`True` si el cuerpo (sin docstring) es solo `raise NotImplementedError(...)` o `...`."""
    cuerpo = list(funcion.body)
    primero = cuerpo[0] if cuerpo else None
    if (
        isinstance(primero, ast.Expr)
        and isinstance(primero.value, ast.Constant)
        and isinstance(primero.value.value, str)
    ):
        cuerpo = cuerpo[1:]
    if len(cuerpo) != 1:
        return False
    unico = cuerpo[0]
    if isinstance(unico, ast.Raise):
        return "NotImplementedError" in ast.unparse(unico)
    return (
        isinstance(unico, ast.Expr)
        and isinstance(unico.value, ast.Constant)
        and unico.value.value is Ellipsis
    )


def _funciones_de_rotacion() -> dict[str, tuple[int, bool]]:
    """`{nombre: (líneas, es_stub)}` de las cuatro funciones, en `service.py` o `rotation.py`."""
    salida: dict[str, tuple[int, bool]] = {}
    for relativo in ARCHIVOS_DE_ROTACION:
        ruta = SRC / relativo
        if not ruta.is_file():
            continue
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef) and (
                nodo.name in FUNCIONES_DE_ROTACION
            ):
                lineas = (nodo.end_lineno or nodo.lineno) - nodo.lineno + 1
                salida[nodo.name] = (lineas, _es_stub(nodo))
    return salida


def test_las_cuatro_funciones_de_rotacion_estan_implementadas_y_miden_menos_de_50() -> None:
    medidas = _funciones_de_rotacion()
    assert set(medidas) == set(FUNCIONES_DE_ROTACION), sorted(
        set(FUNCIONES_DE_ROTACION) - set(medidas)
    )
    stubs = sorted(n for n, (_, es_stub) in medidas.items() if es_stub)
    assert stubs == [], f"siguen siendo stubs: {stubs}"
    largas = {n: lineas for n, (lineas, _) in medidas.items() if lineas >= MAX_LINEAS_FUNCION}
    assert largas == {}, largas


def test_service_y_rotation_respetan_el_tope_de_archivo_de_d95() -> None:
    """S4B-D95: si `service.py` pasa de 600 líneas, `rotation.py` existe con `reencrypt_batch` y
    `rotate_index`."""
    service = (SRC / "core/crypto/service.py").read_text(encoding="utf-8").splitlines()
    rotation = SRC / "core/crypto/rotation.py"
    if len(service) > 600:
        assert rotation.is_file(), "service.py pasa de 600 líneas: extraer rotation.py (D95)"
    assert len(service) <= MAX_LINEAS_ARCHIVO


def test_control_un_stub_y_una_funcion_larga_se_detectan() -> None:
    stub = ast.parse("async def f():\n    '''doc'''\n    raise NotImplementedError('x')\n").body[0]
    real = ast.parse("def f():\n    x = 1\n    return x\n").body[0]
    assert isinstance(stub, ast.AsyncFunctionDef) and _es_stub(stub)
    assert isinstance(real, ast.FunctionDef) and not _es_stub(real)


# S6-B1 (S6-D12, S6-D44): `service.py` no crece al ramificar por el puerto `Reencryptor` --------

MAX_LINEAS_SERVICE_S6_B1 = 593
"""Líneas físicas de `core/crypto/service.py` al cerrar A3 (medidas con `splitlines()`). El plan
dice 556 (cifra anterior a A1 y A2); el tope real es el medido. Si la rama del puerto no cabe, se
extrae `core/crypto/service_pending.py` con decisión del slice (plan, paso 60)."""
ARCHIVOS_NUEVOS_DE_B1 = ("router", "inventory", "schemas", "reencryptor")
MAX_LINEAS_ARCHIVO_NUEVO_B1 = 400


def test_s6_b1_service_de_crypto_no_crece() -> None:
    lineas = len((SRC / "core/crypto/service.py").read_text(encoding="utf-8").splitlines())
    assert lineas <= MAX_LINEAS_SERVICE_S6_B1, lineas


def test_s6_b1_los_archivos_nuevos_de_crypto_miden_menos_de_400() -> None:
    largos = {}
    for nombre in ARCHIVOS_NUEVOS_DE_B1:
        ruta = SRC / "core/crypto" / f"{nombre}.py"
        assert ruta.is_file(), f"falta core/crypto/{nombre}.py"
        lineas = len(ruta.read_text(encoding="utf-8").splitlines())
        if lineas >= MAX_LINEAS_ARCHIVO_NUEVO_B1:
            largos[nombre] = lineas
    assert largos == {}, largos


def test_s6_c2_members_service_y_router_caben_en_el_tope() -> None:
    """S6-C2: `members/service.py` < 800 líneas y `members/router.py` < 400, o las rutas de
    adjuntos pasan a `members/router_attachments.py` (privado, con decisión)."""
    base = SRC / "modules/members"
    assert len((base / "service.py").read_text(encoding="utf-8").splitlines()) < MAX_LINEAS_ARCHIVO
    router = len((base / "router.py").read_text(encoding="utf-8").splitlines())
    assert router < 400 or (base / "router_attachments.py").is_file(), router


def test_s6_r1_rotate_job_existe_y_mide_menos_de_400_lineas() -> None:
    """S6-R1 (S6-D61): la rotación compartida entre el CLI y la pantalla vive en
    `core/crypto/rotate_job.py`, con menos de 400 líneas y funciones de menos de 50."""
    ruta = SRC / "core" / "crypto" / "rotate_job.py"
    assert ruta.is_file()
    assert len(ruta.read_text(encoding="utf-8").splitlines()) < 400
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    funciones = {
        nodo.name: (nodo.end_lineno or nodo.lineno) - nodo.lineno + 1
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    assert {"rotation_engine", "run_rotation", "resume_running_jobs"} <= set(funciones)
    assert [n for n, lineas in funciones.items() if lineas >= MAX_LINEAS_FUNCION] == []


def test_s6_r1_cli_ops_rotate_key_sigue_bajo_260_lineas() -> None:
    """S6-D80, S6-D109: al pasar el bucle a `run_rotation` el CLI se mantiene bajo su tope."""
    ruta = SRC / "cli_ops" / "rotate_key.py"
    assert len(ruta.read_text(encoding="utf-8").splitlines()) < 260
    assert len((SRC / "cli_ops" / "retire_key.py").read_text(encoding="utf-8").splitlines()) <= 200


# S10-G0 (S10-D71): lo puro de las llaves vive en `service_rules.py`, que no importa `service.py` --

MAX_LINEAS_SERVICE_RULES = 120
"""Tope de `core/crypto/service_rules.py` (hoy 56): solo reglas puras, sin base."""


def test_s10_g0_service_rules_cabe_y_no_importa_service() -> None:
    texto = (SRC / "core/crypto/service_rules.py").read_text(encoding="utf-8")
    assert len(texto.splitlines()) <= MAX_LINEAS_SERVICE_RULES
    assert _importa_service(texto) == [], _importa_service(texto)


def _importa_service(texto: str) -> list[str]:
    """Toda forma de importar `core/crypto/service.py`: absoluta, `from app.core.crypto import
    service`, `import app.core.crypto.service` y relativas (`from . import service`,
    `from .service import x`). Revisión de G0: la primera versión solo veía la primera."""
    malas: list[str] = []
    for nodo in ast.walk(ast.parse(texto)):
        if isinstance(nodo, ast.Import):
            malas += [a.name for a in nodo.names if a.name == "app.core.crypto.service"]
        elif isinstance(nodo, ast.ImportFrom):
            modulo = nodo.module or ""
            base = "." * nodo.level + modulo
            if modulo == "app.core.crypto.service" or (nodo.level and modulo == "service"):
                malas.append(base)
            elif modulo == "app.core.crypto" or (nodo.level and not modulo):
                malas += [f"{base}:{a.name}" for a in nodo.names if a.name == "service"]
    return malas


@pytest.mark.parametrize(
    "fuente",
    [
        "from app.core.crypto.service import x\n",
        "from app.core.crypto import service\n",
        "import app.core.crypto.service\n",
        "from . import service\n",
        "from .service import x\n",
    ],
)
def test_s10_g0_el_detector_ve_cada_forma_de_importar_service(fuente: str) -> None:
    assert _importa_service(fuente) != []


def test_s10_g0_el_detector_no_confunde_service_rules() -> None:
    assert _importa_service("from app.core.crypto.service_rules import x\nimport json\n") == []
