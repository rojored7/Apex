"""La guarda de base de `rewrap-keys` (S10-R1, US-199; S10-D3, S10-D54). # Rojo R1

Por texto y AST sobre el repositorio:
- `cli_ops/rewrap_keys.py` llama a la guarda de base (`database_error`) ANTES de cargar llaves, de
  resolver el actor, de las pruebas de custodia, del candado de la KEK y de la re-envoltura, y no
  usa `crypto_runtime` (ese arranque carga el keyring);
- la bandera que salta la guarda NO aparece en `scripts/`, `infra/`, `.github/` ni en
  `docs/operacion/` salvo en `docs/operacion/re-envoltura.md` (la guía para quien la ejecuta a mano
  sobre una base real; ningún agente ni guion la pasa).
Controles con fuentes falsas: cada regla debe fallar ante su violación.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

RAIZ: Final = Path(__file__).resolve().parents[3]
CLI: Final = RAIZ / "api" / "src" / "app" / "cli_ops" / "rewrap_keys.py"
BANDERA: Final = "--i-know-real-database"
GUARDA: Final = "database_error"
DESPUES_DE_LA_GUARDA: Final = (
    "resolve_admin_actor",
    "custody_proofs",
    "rewrap_custody",
    "_exigir",
    "_escribir",
    "status_lines",
    "get_sessionmaker",
    "kek_lock",
    "rewrap_keys",
    "make_resolver",
    "load_keyring",
    "crypto_runtime",
)
CARPETAS_SIN_BANDERA: Final = ("scripts", "infra", ".github", "docs/operacion")
UNICA_GUIA: Final = "docs/operacion/re-envoltura.md"
SUFIJOS: Final = {".sh", ".md", ".yml", ".yaml", ".py", ".conf", ".hcl", ".txt", ".env", ""}
SUFIJOS |= {".json", ".toml", ".ps1", ".in", ".cfg", ".ini"}


def _llamadas(nodo_raiz: ast.AST) -> list[tuple[int, str]]:
    salida: list[tuple[int, str]] = []
    for nodo in ast.walk(nodo_raiz):
        if isinstance(nodo, ast.Call):
            f = nodo.func
            if isinstance(f, ast.Name):
                nombre = f.id
            else:
                nombre = f.attr if isinstance(f, ast.Attribute) else ""
            salida.append((nodo.lineno, nombre))
    return sorted(salida)


def guarda_primero(fuente: str) -> list[str]:
    """Problemas: sin guarda, o una llamada de `DESPUES_DE_LA_GUARDA` antes de ella dentro de la
    función que la llama."""
    funciones = [
        f
        for f in ast.walk(ast.parse(fuente))
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(nombre == GUARDA for _n, nombre in _llamadas(f))
    ]
    if not funciones:
        return ["no llama a la guarda de base"]
    llamadas = _llamadas(funciones[-1])  # la más interna: la que contiene la llamada
    primera = min(n for n, nombre in llamadas if nombre == GUARDA)
    return [
        f"{nombre} (línea {n}) corre antes de la guarda (línea {primera})"
        for n, nombre in llamadas
        if nombre in DESPUES_DE_LA_GUARDA and n < primera
    ]


def sin_crypto_runtime(fuente: str) -> bool:
    return not any(nombre == "crypto_runtime" for _n, nombre in _llamadas(ast.parse(fuente)))


def bandera_fuera_de_lugar(raiz: Path) -> list[str]:
    """Archivos de las carpetas vigiladas que nombran la bandera, salvo la guía."""
    problemas: list[str] = []
    for carpeta in CARPETAS_SIN_BANDERA:
        base = raiz / carpeta
        if not base.exists():
            continue
        for ruta in sorted(base.rglob("*")):
            if not ruta.is_file() or ruta.suffix not in SUFIJOS or ".git/" in ruta.as_posix():
                continue
            relativa = ruta.relative_to(raiz).as_posix()
            if relativa == UNICA_GUIA:
                continue
            try:
                texto = ruta.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if BANDERA in texto:
                problemas.append(relativa)
    return problemas


# Controles --------------------------------------------------------------------------------------


def test_el_control_detecta_la_guarda_ausente_y_la_guarda_tardia() -> None:
    assert guarda_primero("def f():\n    resolve_admin_actor()\n")
    assert guarda_primero("def f():\n    resolve_admin_actor()\n    database_error()\n")
    assert guarda_primero("def f():\n    database_error()\n    resolve_admin_actor()\n") == []


def test_el_control_detecta_crypto_runtime_y_la_bandera(tmp_path: Path) -> None:
    assert not sin_crypto_runtime(
        "async def f():\n    async with crypto_runtime(s):\n        pass\n"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "x.sh").write_text(f"rewrap-keys {BANDERA}\n", encoding="utf-8")
    (tmp_path / "docs" / "operacion").mkdir(parents=True)
    (tmp_path / "docs" / "operacion" / "re-envoltura.md").write_text(BANDERA, encoding="utf-8")
    (tmp_path / "docs" / "operacion" / "otra.md").write_text(BANDERA, encoding="utf-8")
    assert sorted(bandera_fuera_de_lugar(tmp_path)) == ["docs/operacion/otra.md", "scripts/x.sh"]


# Reglas -----------------------------------------------------------------------------------------


def test_el_comando_existe() -> None:
    assert CLI.is_file(), "falta cli_ops/rewrap_keys.py"


def test_la_guarda_de_base_corre_antes_de_todo_lo_demas() -> None:
    assert guarda_primero(CLI.read_text(encoding="utf-8")) == []


def test_el_comando_no_carga_el_keyring_con_crypto_runtime() -> None:
    assert sin_crypto_runtime(CLI.read_text(encoding="utf-8"))


def test_la_bandera_solo_aparece_en_la_guia_de_re_envoltura() -> None:
    assert bandera_fuera_de_lugar(RAIZ) == []


def test_la_guia_existe_y_dice_que_ningun_agente_la_ejecuta() -> None:
    guia = RAIZ / UNICA_GUIA
    assert guia.is_file(), "falta docs/operacion/re-envoltura.md"
    texto = guia.read_text(encoding="utf-8")
    assert BANDERA in texto
    assert "no lo ejecuta ningún agente" in texto.lower()
