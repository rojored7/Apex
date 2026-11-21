"""Terceros confinados a un solo sitio (S4B-B1; S4B-D21).

Por AST sobre `src/app` (también imports dentro de funciones, relativos ignorados porque ningún
tercero es relativo, y `importlib.import_module("x")` / `__import__("x")` con cadena literal):

- `openpyxl` y `defusedxml` solo se importan bajo `imports/` (la lectura de la plantilla);
- `subprocess` solo en `core/crypto/archive.py` (el binario `age`) y, desde B3a, ese archivo SÍ
  lo importa (S4B-D21): lista de un solo archivo con un importador real;
- `pyrage` no se importa en ninguna parte (S4B-D37: se descartó por licencia);
- `python-multipart` y `multipart` no se declaran ni se importan (S6-D59: cuerpo crudo);
- `imports/members_xlsx.py` sí usa `openpyxl` (es quien lee el libro).
Controles con fuentes falsas: cada regla debe fallar ante su violación.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path
from typing import Final

import pytest

SRC: Final = Path(__file__).resolve().parents[2] / "src" / "app"
SOLO_BAJO_IMPORTS: Final = ("openpyxl", "defusedxml")
SUBPROCESS_PERMITIDO: Final = frozenset({"core/crypto/archive.py"})
NUNCA: Final = ("pyrage",)


def terceros_importados(fuente: str) -> set[str]:
    """Raíces (`openpyxl` de `openpyxl.xml.x`) de todo import absoluto de `fuente`."""
    salida: set[str] = set()
    for nodo in ast.walk(ast.parse(fuente)):
        if isinstance(nodo, ast.Import):
            salida.update(a.name.split(".")[0] for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            salida.add(nodo.module.split(".")[0])
        elif (
            isinstance(nodo, ast.Call)
            and nodo.args
            and isinstance(nodo.args[0], ast.Constant)
            and isinstance(nodo.args[0].value, str)
            and (
                (isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "import_module")
                or (isinstance(nodo.func, ast.Name) and nodo.func.id == "__import__")
            )
        ):
            salida.add(nodo.args[0].value.split(".")[0])
    return salida


def _archivos() -> list[tuple[str, str]]:
    return [
        (p.relative_to(SRC).as_posix(), p.read_text(encoding="utf-8"))
        for p in sorted(SRC.rglob("*.py"))
    ]


def importadores(tercero: str) -> set[str]:
    return {r for r, f in _archivos() if tercero in terceros_importados(f)}


def fuera_de_imports(relativo: str, fuente: str) -> list[str]:
    """`openpyxl` / `defusedxml` importados desde un archivo que no está bajo `imports/`."""
    if relativo.startswith("imports/"):
        return []
    return sorted(set(SOLO_BAJO_IMPORTS) & terceros_importados(fuente))


def subprocess_fuera_de_archive(relativo: str, fuente: str) -> bool:
    return relativo not in SUBPROCESS_PERMITIDO and "subprocess" in terceros_importados(fuente)


# Reglas sobre el árbol real -------------------------------------------------------------------


@pytest.mark.parametrize("tercero", SOLO_BAJO_IMPORTS)
def test_openpyxl_y_defusedxml_solo_bajo_imports(tercero: str) -> None:
    fuera = sorted(r for r in importadores(tercero) if not r.startswith("imports/"))
    assert fuera == [], fuera


def test_imports_members_xlsx_es_quien_lee_el_libro_con_openpyxl() -> None:
    assert "imports/members_xlsx.py" in importadores("openpyxl")


def test_subprocess_solo_en_core_crypto_archive() -> None:
    fuera = sorted(importadores("subprocess") - SUBPROCESS_PERMITIDO)
    assert fuera == [], fuera


def test_subprocess_tiene_exactamente_un_importador_real_archive() -> None:
    """S4B-B3a: la regla deja de ser preventiva; `archive.py` importa `subprocess`."""
    assert importadores("subprocess") == SUBPROCESS_PERMITIDO


def test_archive_lanza_age_con_lista_sin_shell_y_con_entorno_vacio() -> None:
    """S4B-D58: `Popen([...], env={}, shell=False)`; nunca `shell=True`, `os.system` ni `run`
    con una cadena; la KEK entra por descriptor, no por el entorno."""
    fuente = (SRC / "core" / "crypto" / "archive.py").read_text(encoding="utf-8")
    llamadas_popen = [
        n
        for n in ast.walk(ast.parse(fuente))
        if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "Popen"
    ]
    assert llamadas_popen, "archive.py no lanza age con Popen"
    for llamada in llamadas_popen:
        claves = {k.arg: k.value for k in llamada.keywords}
        assert isinstance(claves.get("env"), ast.Dict) and not claves["env"].keys, "env={}"
        shell = claves.get("shell")
        assert shell is None or (isinstance(shell, ast.Constant) and shell.value is False)
    assert "shell=True" not in fuente and "os.system" not in fuente
    assert "--passphrase" not in fuente


@pytest.mark.parametrize("tercero", NUNCA)
def test_pyrage_no_se_importa_en_ninguna_parte(tercero: str) -> None:
    assert importadores(tercero) == set()


# Controles con fuentes falsas ------------------------------------------------------------------

FALSAS: Final = {
    "import openpyxl\n": {"openpyxl"},
    "from openpyxl import load_workbook\n": {"openpyxl"},
    "from openpyxl.xml import DEFUSEDXML\n": {"openpyxl"},
    "import defusedxml.ElementTree as ET\n": {"defusedxml"},
    "def f():\n    import subprocess\n": {"subprocess"},
    "import importlib\nimportlib.import_module('subprocess')\n": {"importlib", "subprocess"},
    "x = __import__('pyrage')\n": {"pyrage"},
    "from . import openpyxl\n": set(),
}


@pytest.mark.parametrize(("fuente", "esperado"), sorted(FALSAS.items()))
def test_control_el_analizador_ve_cada_forma_de_import(fuente: str, esperado: set[str]) -> None:
    assert terceros_importados(fuente) == esperado


@pytest.mark.parametrize(
    "relativo",
    ["modules/members/service.py", "cli_ops/import_members.py", "seed/apply.py", "main.py"],
)
def test_control_openpyxl_o_defusedxml_fuera_de_imports_falla(relativo: str) -> None:
    assert fuera_de_imports(relativo, "import openpyxl\n") == ["openpyxl"]
    assert fuera_de_imports(relativo, "from defusedxml import ElementTree\n") == ["defusedxml"]


def test_control_bajo_imports_si_pueden_usarlos() -> None:
    assert fuera_de_imports("imports/members_xlsx.py", "import openpyxl\n") == []
    assert fuera_de_imports("imports/report.py", "import defusedxml\n") == []


@pytest.mark.parametrize("relativo", ["cli.py", "worker/jobs/backup_check.py", "core/jobs.py"])
def test_control_subprocess_fuera_de_archive_falla(relativo: str) -> None:
    assert subprocess_fuera_de_archive(relativo, "import subprocess\n")
    assert not subprocess_fuera_de_archive("core/crypto/archive.py", "import subprocess\n")


@pytest.mark.parametrize("relativo", ["worker/jobs/backup_check.py", "core/backup_status.py"])
def test_el_job_y_el_estado_de_backup_no_lanzan_procesos(relativo: str) -> None:
    """S4B-B2 (S4B-D59): el worker no ejecuta `age`; ni `subprocess` ni `asyncio.subprocess`."""
    fuente = (SRC / relativo).read_text(encoding="utf-8")
    assert "subprocess" not in terceros_importados(fuente)
    assert "create_subprocess" not in fuente
    assert "os.system" not in fuente
    assert "popen" not in fuente.lower()


# S4B-B3b: ningún archivo nuevo importa `pyrage` ni lanza procesos (S4B-D37, D58) ----------------

ARCHIVOS_DE_B3B: Final = (
    "core/crypto/discovery.py",
    "core/crypto/service.py",
    "cli_ops/rotate_key.py",
    "cli_ops/retire_key.py",
)


def test_los_archivos_de_b3b_no_importan_pyrage_subprocess_ni_openpyxl() -> None:
    for relativo in ARCHIVOS_DE_B3B:
        ruta = SRC / relativo
        assert ruta.is_file(), relativo
        importados = terceros_importados(ruta.read_text(encoding="utf-8"))
        assert not importados & {"pyrage", "subprocess", "openpyxl", "defusedxml"}, relativo


def test_pyrage_sigue_ausente_con_los_archivos_de_b3b_presentes() -> None:
    """Control de la regla global: los cuatro archivos nuevos están en el barrido y `pyrage` no
    aparece en ninguno."""
    barridos = {r for r, _ in _archivos()}
    assert set(ARCHIVOS_DE_B3B) <= barridos
    assert importadores("pyrage") == set()


def test_control_pyrage_en_un_archivo_de_b3b_se_detectaria() -> None:
    assert terceros_importados("import pyrage\n") == {"pyrage"}
    assert terceros_importados("def f():\n    import subprocess\n") == {"subprocess"}


# S5-B1: `httpx` confinado al proveedor de OpenBao (S5-D17, S5-D29) -------------------------------

# S5-B4 (S5-D29): el sink de Telegram es el segundo (y último) sitio con `httpx`.
HTTPX_PERMITIDO: Final = frozenset({"core/crypto/openbao_provider.py", "core/alerts_telegram.py"})


def httpx_fuera_de_sitio(relativo: str, fuente: str) -> bool:
    return relativo not in HTTPX_PERMITIDO and "httpx" in terceros_importados(fuente)


def test_httpx_solo_en_el_proveedor_de_openbao() -> None:
    fuera = sorted(importadores("httpx") - HTTPX_PERMITIDO)
    assert fuera == [], fuera


def test_httpx_tiene_exactamente_dos_importadores_reales_proveedor_y_sink() -> None:
    assert importadores("httpx") == HTTPX_PERMITIDO


@pytest.mark.parametrize(
    "relativo", ["core/health.py", "core/alerts.py", "main.py", "modules/members/service.py"]
)
def test_control_httpx_fuera_del_proveedor_falla(relativo: str) -> None:
    assert httpx_fuera_de_sitio(relativo, "import httpx\n")
    assert httpx_fuera_de_sitio(relativo, "from httpx import AsyncClient\n")
    assert httpx_fuera_de_sitio(relativo, "import importlib\nimportlib.import_module('httpx')\n")
    assert not httpx_fuera_de_sitio("core/crypto/openbao_provider.py", "import httpx\n")


# S5-B4 (S5-D64, S5-D29): smtplib y httpx confinados ----------------------------------------------

SMTPLIB_PERMITIDO: Final = frozenset({"core/mail.py"})


def tercero_fuera_de(relativo: str, fuente: str, tercero: str, permitidos: frozenset[str]) -> bool:
    return relativo not in permitidos and tercero in terceros_importados(fuente)


def test_smtplib_solo_en_core_mail() -> None:
    fuera = sorted(importadores("smtplib") - SMTPLIB_PERMITIDO)
    assert fuera == [], fuera


def test_smtplib_tiene_exactamente_un_importador_real_core_mail() -> None:
    """S5-B4: `core/mail.py` es el único sitio que habla SMTP (M-7)."""
    assert importadores("smtplib") == SMTPLIB_PERMITIDO


def test_aiosmtplib_no_se_importa_en_ninguna_parte() -> None:
    """S5-D64: SMTP con la biblioteca estándar en `asyncio.to_thread`, sin dependencia nueva."""
    assert importadores("aiosmtplib") == set()


@pytest.mark.parametrize(
    ("tercero", "permitidos", "fuente"),
    [
        ("smtplib", SMTPLIB_PERMITIDO, "import smtplib\n"),
        ("smtplib", SMTPLIB_PERMITIDO, "def f():\n    from smtplib import SMTP\n"),
        ("httpx", HTTPX_PERMITIDO, "import httpx\n"),
        ("httpx", HTTPX_PERMITIDO, "from httpx import AsyncClient\n"),
    ],
)
@pytest.mark.parametrize(
    "relativo", ["modules/notifications/service.py", "main.py", "core/alerts.py"]
)
def test_control_smtplib_o_httpx_fuera_de_su_sitio_falla(
    relativo: str, tercero: str, permitidos: frozenset[str], fuente: str
) -> None:
    assert tercero_fuera_de(relativo, fuente, tercero, permitidos) is True


def test_control_en_su_sitio_si_pueden_usarlos() -> None:
    assert not tercero_fuera_de("core/mail.py", "import smtplib\n", "smtplib", SMTPLIB_PERMITIDO)
    assert not tercero_fuera_de(
        "core/alerts_telegram.py", "import httpx\n", "httpx", HTTPX_PERMITIDO
    )


# S5-B11: PDF propio; `pypdf` solo en pruebas (S5-D65, M-11) ------------------------------------

PDF_PROHIBIDOS: Final = ("reportlab", "fpdf", "fpdf2", "PIL", "pypdf")


@pytest.mark.parametrize("tercero", PDF_PROHIBIDOS)
def test_ninguna_biblioteca_de_pdf_se_importa_en_src(tercero: str) -> None:
    assert importadores(tercero) == set()


def test_pypdf_vive_solo_en_el_grupo_dev_y_las_prohibidas_en_ninguno() -> None:
    import tomllib

    datos = tomllib.loads((SRC.parents[1] / "pyproject.toml").read_text(encoding="utf-8"))

    def nombres(lista: list[str]) -> set[str]:
        return {re.split(r"[<>=!~\[ ;]", d, maxsplit=1)[0].lower() for d in lista}

    runtime = nombres(datos["project"]["dependencies"])
    dev = nombres(datos["dependency-groups"]["dev"])
    assert "pypdf" in dev
    assert "pypdf" not in runtime
    todos = (
        runtime
        | dev
        | {
            n
            for g in datos["dependency-groups"].values()
            for n in nombres([x for x in g if isinstance(x, str)])
        }
    )
    assert not todos & {"reportlab", "fpdf2", "fpdf", "pillow"}


# S6-W0-1: `python-multipart` / `multipart` prohibidos por nombre (S6-D59, E1) ---------------------
# La subida de adjuntos es un cuerpo crudo acotado (`request.stream()`); el multipart de Starlette
# manda el archivo a un `SpooledTemporaryFile` sin tope y parsea antes de poder validar `kind`.

PROHIBIDOS_POR_NOMBRE: Final = ("python-multipart", "multipart")
MODULOS_PROHIBIDOS: Final = ("python_multipart", "multipart")
PYPROJECT: Final = Path(__file__).resolve().parents[2] / "pyproject.toml"
UV_LOCK: Final = Path(__file__).resolve().parents[2] / "uv.lock"


def dependencias_declaradas(pyproject: str) -> list[str]:
    """Nombres normalizados (minúsculas, `_` a `-`, sin extras ni versión) de todas las
    dependencias de `pyproject.toml`: runtime, grupos opcionales y grupos de desarrollo."""
    datos = tomllib.loads(pyproject)
    crudas: list[str] = list(datos.get("project", {}).get("dependencies", []))
    for grupo in datos.get("project", {}).get("optional-dependencies", {}).values():
        crudas.extend(grupo)
    for grupo in datos.get("dependency-groups", {}).values():
        crudas.extend(d for d in grupo if isinstance(d, str))
    return [re.split(r"[\[<>=!~; ]", d, maxsplit=1)[0].lower().replace("_", "-") for d in crudas]


def test_multipart_no_se_declara_como_dependencia() -> None:
    declaradas = dependencias_declaradas(PYPROJECT.read_text(encoding="utf-8"))
    assert sorted(set(declaradas) & set(PROHIBIDOS_POR_NOMBRE)) == []


def test_multipart_no_esta_en_el_lock() -> None:
    nombres = re.findall(r'^name = "([^"]+)"$', UV_LOCK.read_text(encoding="utf-8"), re.MULTILINE)
    assert sorted(set(nombres) & set(PROHIBIDOS_POR_NOMBRE)) == []


@pytest.mark.parametrize("modulo", MODULOS_PROHIBIDOS)
def test_multipart_no_se_importa_en_ninguna_parte(modulo: str) -> None:
    assert importadores(modulo) == set()


def test_control_dependencias_declaradas_ve_runtime_extras_y_grupos() -> None:
    texto = (
        '[project]\ndependencies = ["fastapi>=0.1", "Python_Multipart>=0.0.20"]\n'
        '[project.optional-dependencies]\ns3 = ["boto3>=1", "multipart"]\n'
        '[dependency-groups]\ndev = ["pytest>=8", "python-multipart[extra]"]\n'
    )
    assert dependencias_declaradas(texto) == [
        "fastapi",
        "python-multipart",
        "boto3",
        "multipart",
        "pytest",
        "python-multipart",
    ]


def test_control_un_import_de_multipart_se_detecta() -> None:
    assert terceros_importados("import python_multipart\n") == {"python_multipart"}
    assert terceros_importados("from multipart import parse\n") == {"multipart"}


# S6-C1 (S6-D21, S6-D59, E1/E9): boto3 confinado y nada de spool de Starlette ---------------

S3_PERMITIDO: Final = frozenset({"modules/attachments/storage/s3.py"})
TERCEROS_S3: Final = ("boto3", "botocore")
PROHIBIDOS_DOTTED: Final = (
    "python_multipart",
    "multipart",
    "starlette.formparsers",
    "starlette.datastructures.UploadFile",
    "tempfile.SpooledTemporaryFile",
)


def nombres_dotted(fuente: str) -> set[str]:
    """Todo nombre importado con ruta completa: `import a.b` -> `a.b`; `from a.b import c` ->
    `a.b` y `a.b.c`; `import_module('a.b')` / `__import__('a.b')` -> `a.b`. Incluye los
    relativos (sin resolver) y el uso por atributo de `tempfile.SpooledTemporaryFile(...)`."""
    salida: set[str] = set()
    arbol = ast.parse(fuente)
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            salida.update(a.name for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            base = nodo.module
            salida.add(base)
            salida.update(f"{base}.{a.name}" for a in nodo.names)
        elif (
            isinstance(nodo, ast.Call)
            and nodo.args
            and isinstance(nodo.args[0], ast.Constant)
            and isinstance(nodo.args[0].value, str)
            and (
                (isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "import_module")
                or (isinstance(nodo.func, ast.Name) and nodo.func.id == "__import__")
            )
        ):
            salida.add(nodo.args[0].value)
        elif isinstance(nodo, ast.Attribute) and nodo.attr == "SpooledTemporaryFile":
            salida.add("tempfile.SpooledTemporaryFile")
    return salida


def prohibidos_en(fuente: str) -> list[str]:
    vistos = nombres_dotted(fuente)
    return sorted(
        p for p in PROHIBIDOS_DOTTED if any(v == p or v.startswith(f"{p}.") for v in vistos)
    )


@pytest.mark.parametrize("tercero", TERCEROS_S3)
def test_boto3_y_botocore_solo_en_storage_s3(tercero: str) -> None:
    assert importadores(tercero) <= S3_PERMITIDO, importadores(tercero)


def test_storage_s3_existe_y_sus_imports_de_boto3_son_perezosos() -> None:
    """S6-D21: `boto3` se importa dentro de una función (el extra `s3` puede no estar instalado);
    ningún import de `boto3`/`botocore` a nivel de módulo."""
    ruta = SRC / "modules" / "attachments" / "storage" / "s3.py"
    assert ruta.is_file()
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    for nodo in arbol.body:
        if isinstance(nodo, ast.Import):
            assert not {a.name.split(".")[0] for a in nodo.names} & set(TERCEROS_S3), nodo.lineno
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            assert nodo.module.split(".")[0] not in TERCEROS_S3, nodo.lineno


def test_ni_multipart_ni_formparsers_ni_uploadfile_ni_spooled_en_src() -> None:
    """E1/E9: la subida lee `request.stream()`; nada de `request.form()` en el módulo."""
    malos = {r: p for r, f in _archivos() if (p := prohibidos_en(f))}
    assert malos == {}, malos
    for relativo, fuente in _archivos():
        if relativo.startswith(("modules/attachments/", "modules/members/")):
            assert ".form(" not in fuente, relativo
            assert "UploadFile" not in fuente, relativo


@pytest.mark.parametrize(
    ("fuente", "esperado"),
    [
        ("import python_multipart\n", ["python_multipart"]),
        ("from multipart import parse\n", ["multipart"]),
        ("from starlette.formparsers import MultiPartParser\n", ["starlette.formparsers"]),
        (
            "from starlette.datastructures import UploadFile\n",
            ["starlette.datastructures.UploadFile"],
        ),
        (
            "import tempfile\nx = tempfile.SpooledTemporaryFile()\n",
            ["tempfile.SpooledTemporaryFile"],
        ),
        ("from tempfile import SpooledTemporaryFile\n", ["tempfile.SpooledTemporaryFile"]),
        (
            "import importlib\nimportlib.import_module('starlette.formparsers')\n",
            ["starlette.formparsers"],
        ),
        ("from starlette.datastructures import Headers\nimport tempfile\n", []),
    ],
)
def test_control_el_detector_de_spool_y_multipart_ve_cada_forma(
    fuente: str, esperado: list[str]
) -> None:
    assert prohibidos_en(fuente) == esperado


def test_control_boto3_fuera_de_s3_py_se_detecta() -> None:
    assert "boto3" in terceros_importados("def f():\n    import boto3\n")
    assert "botocore" in terceros_importados("from botocore.config import Config\n")


# S10-D6 (S10-D1, S10-D38; M-6): `pywebpush` y `requests` confinados al canal push -----------------

WEBPUSH_PERMITIDO: Final = frozenset({"modules/notifications/channels/webpush.py"})
TERCEROS_WEBPUSH: Final = ("pywebpush", "requests", "py_vapid", "http_ece")
SIN_IMPORTADORES: Final = ("aiohttp",)
MPL_SIN_MODIFICAR: Final = ("pywebpush", "py-vapid")
EXCEPCIONES: Final = SRC.parents[2] / "scripts" / "ci" / "licenses-exceptions.txt"
CLAUDE_MD: Final = SRC.parents[2] / "CLAUDE.md"
NOTICE: Final = SRC.parents[2] / "NOTICE"


@pytest.mark.parametrize("tercero", TERCEROS_WEBPUSH)
def test_pywebpush_y_requests_solo_en_el_canal_webpush(tercero: str) -> None:
    assert importadores(tercero) <= WEBPUSH_PERMITIDO, importadores(tercero)


def test_el_canal_webpush_si_importa_pywebpush_y_requests() -> None:
    """Un importador real por cada uno: si el recorrido no lo viera, la regla no probaría nada."""
    assert importadores("pywebpush") == WEBPUSH_PERMITIDO
    assert importadores("requests") == WEBPUSH_PERMITIDO


@pytest.mark.parametrize("tercero", SIN_IMPORTADORES)
def test_aiohttp_no_tiene_importadores_en_src(tercero: str) -> None:
    assert importadores(tercero) == set()


@pytest.mark.parametrize(
    "relativo",
    ["modules/notifications/service.py", "modules/notifications/sending_push.py", "main.py"],
)
@pytest.mark.parametrize("tercero", TERCEROS_WEBPUSH)
def test_control_pywebpush_o_requests_fuera_del_canal_falla(relativo: str, tercero: str) -> None:
    assert tercero_fuera_de(relativo, f"import {tercero}\n", tercero, WEBPUSH_PERMITIDO)
    assert tercero_fuera_de(relativo, f"from {tercero} import x\n", tercero, WEBPUSH_PERMITIDO)
    assert not tercero_fuera_de(
        "modules/notifications/channels/webpush.py",
        f"import {tercero}\n",
        tercero,
        WEBPUSH_PERMITIDO,
    )


def test_pywebpush_esta_declarada_con_version_fija_y_py_vapid_llega_transitiva() -> None:
    datos = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    fijas = [d for d in datos["project"]["dependencies"] if d.lower().startswith("pywebpush")]
    assert len(fijas) == 1 and re.fullmatch(r"pywebpush==\d+\.\d+\.\d+", fijas[0]), fijas
    nombres = re.findall(r'^name = "([^"]+)"$', UV_LOCK.read_text(encoding="utf-8"), re.MULTILINE)
    assert {"pywebpush", "py-vapid"} <= set(nombres)


def test_los_dos_paquetes_mpl_estan_en_excepciones_notice_y_claude_md() -> None:
    lineas = [
        re.split(r"\s", linea.strip(), maxsplit=1)[0]
        for linea in EXCEPCIONES.read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.startswith("#")
    ]
    claude = CLAUDE_MD.read_text(encoding="utf-8")
    notice = NOTICE.read_text(encoding="utf-8")
    for paquete in MPL_SIN_MODIFICAR:
        assert paquete in lineas, paquete
        assert paquete in notice, paquete
        assert paquete in claude, paquete
    assert not {"requests", "http-ece", "aiohttp"} & set(lineas)  # esas son permisivas


# S10-Q1 (S10-D57; L-9): `jsonschema` y `referencing` solo en pruebas ------------------------------

SOLO_PRUEBAS: Final = ("jsonschema", "referencing", "jsonschema_specifications", "rpds")


@pytest.mark.parametrize("tercero", SOLO_PRUEBAS)
def test_jsonschema_y_su_cadena_no_tienen_importadores_en_src(tercero: str) -> None:
    assert importadores(tercero) == set()


def test_control_jsonschema_en_src_se_detecta() -> None:
    assert "jsonschema" in terceros_importados("from jsonschema import Draft7Validator\n")
    assert "referencing" in terceros_importados("import referencing.jsonschema\n")


def test_jsonschema_vive_solo_en_el_grupo_de_desarrollo() -> None:
    datos = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    runtime = [d.lower() for d in datos["project"]["dependencies"]]
    opcionales = [
        d.lower() for g in datos["project"].get("optional-dependencies", {}).values() for d in g
    ]
    desarrollo = [d.lower() for d in datos["dependency-groups"]["dev"]]
    assert not [d for d in runtime + opcionales if d.startswith(("jsonschema", "referencing"))]
    assert any(d.startswith("jsonschema") for d in desarrollo), desarrollo


def test_notice_nombra_jsonschema_y_los_esquemas_de_cyclonedx() -> None:
    texto = NOTICE.read_text(encoding="utf-8")
    assert "jsonschema" in texto and "CycloneDX" in texto and "bom-1.6.schema.json" in texto
