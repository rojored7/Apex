"""Grafo de imports entre los `service.py` de los módulos (S2-D53; CLAUDE.md, reglas de
módulos 2 bis y 3; G-03 y G-04; reescrita en S3-B1 por D2 del blueprint del Sprint 3).

- Nodo: cada módulo `app/modules/<m>/`. Arista `a → b`: algún archivo de `a` importa
  `app.modules.b.service` (en cualquier forma: `import`, `from ... import service`, relativo,
  dentro de una función o `importlib.import_module("...")` literal). Se revisan todos los
  archivos del módulo, no solo `service.py` (revisión Python H1: el de auth se partió y la arista
  `auth → settings` vive en `users.py`; `memberships` nace partido, D7).
- D2: las aristas de **nivel de módulo** y las **perezosas** (dentro de una función) se separan.
  El grafo acíclico se exige solo sobre las de nivel de módulo; cada perezosa se valida contra
  `LAZY_IMPORT_WHITELIST` y lleva el comentario `# lazy: G-03` en su línea o en la anterior
  (sección 0 del plan del Sprint 3).
- `ALLOWED_EDGES` (mapa de contextos) crece slice a slice con su decisión: `audit → auth`,
  `auth → settings` (S2-D14) y, desde S3-B1, `memberships → members` (`get_ref`, `names_for`),
  `memberships → plans` (`get(for_share=True)`, `names_for`) y `memberships → settings`
  (`memberships_policy`). S3-B3 agrega `payments → settings` (`memberships_policy`,
  `payment_methods`); S4A-B5 `members → audit` (historial del socio, S4A-D20); S3-B4
  `memberships → payments` (`register`, el puerto `MembershipGate`,
  `PaymentRegistered`, `sum_not_voided`); B8 `payments → members` (`search_ids`,
  `ensure_exists`) y `payments → auth` (`names_for`), donde tienen uso real (S3-D80; entran en
  el Rojo de S3-B8 con la lista, el detalle y el resumen). S4A-B8 (S4A-D27, C9) agrega las cinco
  de `dashboard` (`audit`, `auth`, `members`, `memberships` y `payments`; nunca `plans`: el nombre
  del plan sale de `memberships.refs_for`). Cada arista permitida existe de verdad.
- `payments` no importa `memberships` a nivel de módulo (D1: habla con él solo por el puerto
  `MembershipGate`, que `memberships` registra al importarse); la perezosa `payments → memberships`
  (lista blanca) llega con B8: `payments/queries.py` pide `memberships.service.refs_for` dentro
  de la función, con `# lazy: G-03 (payments -> memberships)` (lectura de presentación). Desde
  B4 el par se importa limpio en los dos órdenes (`memberships, payments` y `payments,
  memberships`).
- `LAZY_IMPORT_WHITELIST` es exactamente `{payments → memberships, members → memberships,
  plans → memberships}` (G-03); desde S3-B8 se usa `payments → memberships` y desde S3-B9b
  `members → memberships` (`member_ids_by_status` y `status_for` de la lista y la ficha, con
  `# lazy: G-03 (members -> memberships)`; condición 1 del impacto).
- Cada par de `ALLOWED_EDGES` se importa en un subproceso limpio (`python -I -c`) en los dos
  órdenes (DoD de US-071): un ciclo de imports al arrancar fallaría ahí aunque el análisis
  estático no lo viera.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

import app

MODULES_DIR: Final = Path(app.__file__).resolve().parent / "modules"
API_ROOT: Final = Path(app.__file__).resolve().parents[2]
PREFIX: Final = "app.modules."
ALLOWED_EDGES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("audit", "auth"),
        # S9-A1 (S9-D20): `athletes` valida el socio (`ensure_exists`, `consent_missing_for`) y
        # pide «Registró» a `auth` (`user_names_for`); nadie importa `athletes`.
        ("athletes", "members"),
        ("athletes", "auth"),
        # S9-B1 (S9-D20): el récord manual lee el movimiento y el benchmark (`FOR SHARE`) por
        # `wods.service` y nombra el catálogo por lote; `wods` nunca importa `athletes`.
        ("athletes", "wods"),
        # S9-B1 (S9-D6): el récord de benchmark compara con `results.service.score_key` y valida la
        # marca con `validate_score`; `results` nunca importa `athletes`.
        ("athletes", "results"),
        # S7-A2/C1 (S7-D6, S7-D7, S7-D9): `classes` valida el coach (`is_active_staff`), toma el
        # cupo por defecto de `settings.classes` y, desde el check-in, verifica al socio.
        ("classes", "auth"),
        ("classes", "members"),
        ("classes", "settings"),
        # S8-A4 (S8-D4, US-168): `classes` valida el WOD asignado (`ensure_wod`), pide el WOD de
        # cada día (`day_wod_ids`) y la fecha de un WOD (`wod_date`). Nunca `wods -> classes`.
        ("classes", "wods"),
        ("auth", "settings"),
        # S8-B1 (US-169, S8-D36): `results` valida contra el WOD, el socio y la sesion; los puertos
        # inversos (`ResultsProbe`, `ResultsPort`) los registra `results`: nunca
        # `wods`/`classes -> results`.
        ("results", "classes"),
        ("results", "members"),
        ("results", "wods"),
        # S8-B4 (US-172): `recorded_by_name` por `auth.service.user_names_for`.
        ("results", "auth"),
        # S8-C2 (US-176, S8-D18): la TV valida el token (`settings`), pide el WOD de hoy (`wods`)
        # y el ranking público (`results`).
        ("tv", "settings"),
        ("tv", "wods"),
        ("tv", "results"),
        # S4A-B8 (S4A-D27, C9): el tablero compone resumen, ingresos, `recent` y nombres.
        ("dashboard", "audit"),
        # S7-R3 (US-164, G-04): el tablero lee `week_attendance` y `today_sessions` de classes.
        ("dashboard", "classes"),
        ("dashboard", "auth"),
        ("dashboard", "members"),
        ("dashboard", "memberships"),
        # S5-B10 (S5-D47): `notifications_today` sale de `notifications.service.today_count`.
        ("dashboard", "notifications"),
        ("dashboard", "payments"),
        # S8-B5 (US-174, S8-D16): `wod_today` sale de `wods.service.today_card`.
        ("dashboard", "wods"),
        # S4A-B5 (S4A-D20, C6): `members.service.history` delega en `audit.service.member_history`.
        ("members", "audit"),
        # S6-C2 (S6-D18): la foto y los adjuntos del socio viven en `attachments`.
        ("members", "attachments"),
        # S10-A1 (S10-D12, S10-D25): `members` registra el puerto `MemberPort` de `auth` (cuenta
        # del portal) y, al dar de baja un socio, cierra sus sesiones (`revoke_sessions_for_member`,
        # M-1). Nunca `auth -> members`: cerraría el ciclo `auth -> members -> audit -> auth`.
        ("members", "auth"),
        # S6-C3 (S6-D46, S6-D60): el alta y la autorizacion tardia leen la politica vigente.
        ("members", "settings"),
        # S7-C2 (S7-D6): memberships se suscribe a `MemberCheckedIn`/`AttendanceRemoved` y registra
        # el puerto de `classes`; nunca al revés (`classes` no importa `memberships`).
        ("memberships", "classes"),
        ("memberships", "members"),
        ("memberships", "payments"),
        ("memberships", "plans"),
        ("memberships", "settings"),
        # S5-B7 (S5-D47): la generación lee `members` (canales, nombres) y `memberships`
        # (candidatos, renovados) en un solo nivel; S5-B8 (S5-D212): `settings` por `sending.py`.
        # S10-D8 (S10-D42): `records.py` lee el récord por `athletes.service.record_notice`.
        ("notifications", "athletes"),
        ("notifications", "members"),
        ("notifications", "memberships"),
        ("notifications", "settings"),
        ("payments", "auth"),
        ("payments", "members"),
        ("payments", "settings"),
        # S10-B1 (S10-D29, S10-D69): `portal` compone, en lectura, a los cinco services dueños
        # del inicio y del WOD de hoy; `athletes` y `notifications` llegan en B3, B4 y D1.
        # S10-B3 (US-191 CA1): el progreso propio delega en las lecturas de `athletes`.
        ("portal", "athletes"),
        ("portal", "members"),
        ("portal", "memberships"),
        ("portal", "notifications"),  # S10-D2: `vapid_public_key` (llave pública del push)
        ("portal", "payments"),
        ("portal", "results"),
        ("portal", "wods"),
    }
)
LAZY_IMPORT_WHITELIST: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("payments", "memberships"),
        ("members", "memberships"),
        ("plans", "memberships"),
        # S7-R2 (S7-D6, S7-D15, C5; US-163): `classes -> members` es el sentido mayoritario (nombres
        # y existencia del socio, arriba); `members` pide a `classes` la última asistencia de la
        # lista y el conjunto del filtro `last_attendance` con un import dentro de la función.
        ("members", "classes"),
    }
)
LAZY_MARK: Final = "# lazy: G-03"


def _destino(nombre: str) -> str | None:
    """`app.modules.<b>.service[...]` → `b`; cualquier otra cosa → `None`."""
    if not nombre.startswith(PREFIX):
        return None
    partes = nombre[len(PREFIX) :].split(".")
    if len(partes) >= 2 and partes[1] == "service":
        return partes[0]
    return None


def _nombres(nodo: ast.AST, modulo: str) -> list[str]:
    if isinstance(nodo, ast.Import):
        return [alias.name for alias in nodo.names]
    if isinstance(nodo, ast.ImportFrom):
        if nodo.level:
            # Dentro de `app/modules/<m>/service.py`: nivel 1 es el paquete del módulo y
            # nivel 2 es `app.modules`.
            base = {1: f"{PREFIX}{modulo}", 2: PREFIX.rstrip(".")}.get(nodo.level, "")
            origen = f"{base}.{nodo.module}" if nodo.module else base
        else:
            origen = nodo.module or ""
        return [origen, *(f"{origen}.{alias.name}" for alias in nodo.names)]
    if (
        isinstance(nodo, ast.Call)
        and isinstance(nodo.func, ast.Attribute)
        and nodo.func.attr == "import_module"
        and nodo.args
        and isinstance(nodo.args[0], ast.Constant)
        and isinstance(nodo.args[0].value, str)
    ):
        return [nodo.args[0].value]
    return []


def service_edges(fuente: str, modulo: str) -> tuple[set[str], set[str]]:
    """`(arriba, perezosas)`: services ajenos importados a nivel de módulo y dentro de
    funciones."""
    arbol = ast.parse(fuente)
    arriba: set[str] = set()
    perezosas: set[str] = set()

    def visitar(nodo: ast.AST, dentro_de_funcion: bool) -> None:
        for hijo in ast.iter_child_nodes(nodo):
            en_funcion = dentro_de_funcion or isinstance(
                hijo, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
            )
            for nombre in _nombres(hijo, modulo):
                destino = _destino(nombre)
                if destino is not None and destino != modulo:
                    (perezosas if en_funcion else arriba).add(destino)
            visitar(hijo, en_funcion)

    visitar(arbol, False)
    return arriba, perezosas


def lazy_imports_sin_marca(fuente: str, modulo: str) -> list[int]:
    """Líneas de imports perezosos de otro service sin `# lazy: G-03` en la línea o la anterior."""
    lineas = fuente.splitlines()
    faltan: list[int] = []

    def visitar(nodo: ast.AST, dentro_de_funcion: bool) -> None:
        for hijo in ast.iter_child_nodes(nodo):
            en_funcion = dentro_de_funcion or isinstance(
                hijo, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
            )
            destinos = {_destino(n) for n in _nombres(hijo, modulo)} - {None, modulo}
            if en_funcion and destinos and isinstance(hijo, ast.stmt | ast.expr):
                numero = hijo.lineno
                vecinas = lineas[max(0, numero - 2) : numero]
                if not any(LAZY_MARK in linea for linea in vecinas):
                    faltan.append(numero)
            visitar(hijo, en_funcion)

    visitar(ast.parse(fuente), False)
    return faltan


def find_cycle(grafo: dict[str, set[str]]) -> list[str] | None:
    """Un ciclo del grafo dirigido (lista de nodos con el primero repetido al final) o `None`."""
    estado: dict[str, int] = {}  # 1 = en la pila, 2 = terminado
    pila: list[str] = []

    def dfs(nodo: str) -> list[str] | None:
        estado[nodo] = 1
        pila.append(nodo)
        for vecino in sorted(grafo.get(nodo, set())):
            if estado.get(vecino) == 1:
                return [*pila[pila.index(vecino) :], vecino]
            if vecino not in estado:
                ciclo = dfs(vecino)
                if ciclo:
                    return ciclo
        pila.pop()
        estado[nodo] = 2
        return None

    for nodo in sorted(grafo):
        if nodo not in estado:
            ciclo = dfs(nodo)
            if ciclo:
                return ciclo
    return None


def _grafo_real() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """`(arriba, perezosas)` por módulo: aristas de nivel de módulo y dentro de funciones."""
    arriba: dict[str, set[str]] = {}
    perezosas: dict[str, set[str]] = {}
    for servicio in sorted(MODULES_DIR.glob("*/service.py")):
        modulo = servicio.parent.name
        arriba[modulo], perezosas[modulo] = set(), set()
        for archivo in sorted(servicio.parent.glob("*.py")):
            de_arriba, lazy = service_edges(archivo.read_text(encoding="utf-8"), modulo)
            arriba[modulo] |= de_arriba
            perezosas[modulo] |= lazy
    return arriba, perezosas


def _aristas(grafo: dict[str, set[str]]) -> set[tuple[str, str]]:
    return {(a, b) for a, destinos in grafo.items() for b in destinos}


def test_hay_services_que_revisar() -> None:
    arriba, _ = _grafo_real()
    assert {"auth", "settings", "members", "plans", "memberships", "payments"} <= set(arriba)


def test_las_aristas_del_mapa_se_ven_tras_partir_auth() -> None:
    """Control (revisión Python H1): `auth → settings` está en `users.py`, no en `service.py`;
    si el grafo mirara solo `service.py` la arista desaparecería sin que nada fallara."""
    arriba, _ = _grafo_real()
    assert "settings" in arriba["auth"]
    assert "auth" in arriba["audit"]


def test_el_grafo_de_nivel_de_modulo_es_aciclico() -> None:
    arriba, _ = _grafo_real()
    assert find_cycle(arriba) is None, f"ciclo entre services: {find_cycle(arriba)}"


def test_solo_existen_las_aristas_del_mapa_de_contextos() -> None:
    arriba, _ = _grafo_real()
    sobrantes = sorted(_aristas(arriba) - ALLOWED_EDGES)
    assert sobrantes == [], f"aristas sin decisión: {sobrantes}"


def test_cada_arista_permitida_existe() -> None:
    """Una arista declarada que nadie usa es una decisión sin código (o un import que se perdió):
    `ALLOWED_EDGES` es exactamente el grafo de nivel de módulo."""
    arriba, _ = _grafo_real()
    faltan = sorted(ALLOWED_EDGES - _aristas(arriba))
    assert faltan == [], f"aristas declaradas sin import: {faltan}"


def test_memberships_depende_de_members_payments_plans_y_settings() -> None:
    """S3-B1 (D2): `sell` toma el socio, el plan y la política por sus services. S3-B4 (D1, D2):
    `memberships` registra el gate, se suscribe a `PaymentRegistered` y registra el primer pago
    por `payments.service`, a nivel de módulo (sentido mayoritario de G-03)."""
    arriba, perezosas = _grafo_real()
    assert arriba["memberships"] == {"classes", "members", "payments", "plans", "settings"}
    assert perezosas["memberships"] == set()


def test_payments_depende_de_members_auth_y_settings_y_no_de_memberships() -> None:
    """S3-B3 (D1, D2): `payments → settings`. S3-B8 (S3-D80): `payments → members`
    (`search_ids` de `q`) y `payments → auth` (`names_for` de quien registró y anuló), a nivel
    de módulo. Hacia `memberships` nunca a nivel de módulo (el puerto `MembershipGate` y la
    perezosa de G-03 lo evitan). S3-B4: el sentido `memberships → payments` sí existe a nivel de
    módulo; el grafo sigue acíclico."""
    arriba, _ = _grafo_real()
    assert arriba["payments"] == {"auth", "members", "settings"}
    assert "memberships" not in arriba["payments"]
    assert "payments" in arriba["memberships"]


def test_el_par_perezoso_payments_memberships_existe_y_esta_permitido() -> None:
    """S3-B8 (D2, G-03): primer uso real de la lista blanca. `payments` lee los nombres y las
    fechas de la membresía (`refs_for`) con un import dentro de la función; es su única
    perezosa y lleva su comentario (lo vigila `test_todo_import_perezoso_lleva_su_comentario`)."""
    _, perezosas = _grafo_real()
    assert perezosas["payments"] == {"memberships"}
    assert ("payments", "memberships") in LAZY_IMPORT_WHITELIST
    assert ("payments", "memberships") not in ALLOWED_EDGES


def test_el_par_perezoso_members_memberships_existe_y_esta_permitido() -> None:
    """S3-B9b (D22, G-03, condición 1): `members` pide a `memberships` el conjunto de ids de la
    lista (`member_ids_by_status`) y el estado de cada página y de la ficha (`status_for`) con
    imports dentro de la función. Es su única perezosa (`memberships → members` es el sentido
    mayoritario). S4A-B5 (S4A-D20, C6): a nivel de módulo `members` importa solo `audit` (el
    historial del socio); nunca `memberships` ni `payments`."""
    arriba, perezosas = _grafo_real()
    # S7-R2 suma la perezosa `members -> classes` (lista blanca de G-03, US-163).
    assert perezosas["members"] == {"memberships", "classes"}
    # S6-C2 suma attachments; S6-C3 suma settings (lectura de la politica, sin ciclo)
    # S10-A1 suma `auth` (el puerto `MemberPort` y el cierre de sesiones de la baja, S10-D25).
    assert arriba["members"] == {"audit", "attachments", "auth", "settings"}
    assert "members" not in arriba["auth"], "auth -> members cerraría el ciclo (S10-D12)"
    assert ("members", "settings") in ALLOWED_EDGES
    assert "members" not in arriba["settings"], "settings -> members crearia un ciclo (S6-C3)"
    assert ("members", "audit") in ALLOWED_EDGES
    assert "members" not in arriba["audit"], "audit -> members crearía un ciclo (S4A-D20)"
    assert ("members", "memberships") in LAZY_IMPORT_WHITELIST
    assert ("members", "memberships") not in ALLOWED_EDGES
    assert "members" in arriba["memberships"]


def test_la_perezosa_de_members_vive_en_service_y_detail() -> None:
    """S3-B9b: la lista (`service.py`) y la ficha (`detail.py`) son los dos lugares que leen el
    estado de membresía; ningún otro archivo de `members` importa `memberships`."""
    con_perezosa = sorted(
        archivo.name
        for archivo in (MODULES_DIR / "members").glob("*.py")
        if "memberships" in service_edges(archivo.read_text(encoding="utf-8"), "members")[1]
    )
    assert con_perezosa == ["detail.py", "service.py"]


def test_la_perezosa_members_classes_vive_solo_en_service_y_es_lista_blanca() -> None:
    """S7-R2 (S7-D6, C5; US-163): `members` lee de `classes` la última asistencia por lote y el
    conjunto del filtro; solo `service.py` (o `filters.py`, si S7-R2 lo parte) lo importa, dentro
    de una función y con `# lazy: G-03`. El sentido mayoritario `classes -> members` es de nivel
    de módulo: el grafo sigue acíclico."""
    arriba, perezosas = _grafo_real()
    assert "classes" in perezosas["members"]
    assert "classes" not in arriba["members"]
    assert "members" in arriba["classes"]
    assert ("members", "classes") in LAZY_IMPORT_WHITELIST
    assert ("members", "classes") not in ALLOWED_EDGES
    assert ("classes", "members") in ALLOWED_EDGES
    con_perezosa = sorted(
        archivo.name
        for archivo in (MODULES_DIR / "members").glob("*.py")
        if "classes" in service_edges(archivo.read_text(encoding="utf-8"), "members")[1]
    )
    assert con_perezosa and set(con_perezosa) <= {"service.py", "filters.py"}, con_perezosa


@pytest.mark.parametrize(
    ("primero", "segundo"),
    [("members", "classes"), ("classes", "members")],
    ids=["members-classes", "classes-members"],
)
def test_el_par_perezoso_members_classes_se_importa_limpio_en_ambos_ordenes(
    primero: str, segundo: str
) -> None:
    """S7-R2 (C5): el par de la lista blanca se importa en un proceso limpio en los dos órdenes."""
    orden = f"import app.modules.{primero}.service, app.modules.{segundo}.service"
    resultado = subprocess.run(  # noqa: S603 - comando fijo armado con nombres de módulo
        [sys.executable, "-I", "-c", orden],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr[-2000:]


def test_plans_no_importa_services_y_solo_memberships_lo_importa() -> None:
    """Reescrita en S3-B1 (D2; antes `test_plans_no_agrega_aristas`). S4A-B7 (S4A-D24, D25,
    C8): `plans` gana su perezosa `plans → memberships` (lista blanca de G-03): la baja cuenta
    las membresías activas (`count_active_by_plan`) y las salidas llevan
    `active_members_count` (`counts_active_by_plans`). A nivel de módulo sigue sin importar
    ningún service, y solo `memberships` lo importa (B8 no lo cambia: `dashboard` no importa
    `plans`)."""
    arriba, perezosas = _grafo_real()
    assert arriba["plans"] == set()
    assert perezosas["plans"] == {"memberships"}
    assert ("plans", "memberships") in LAZY_IMPORT_WHITELIST
    assert ("plans", "memberships") not in ALLOWED_EDGES
    importadores = {a for a, destinos in arriba.items() if "plans" in destinos}
    assert importadores == {"memberships"}


def test_dashboard_importa_ocho_services_a_nivel_de_modulo_y_nadie_lo_importa() -> None:
    """S4A-B8 (S4A-D27, C9), S5-B10 (S5-D47) y S7-R3 (US-164): `dashboard` importa
    arriba exactamente `audit`, `auth`, `classes`, `members`, `memberships`, `notifications`,
    `payments` y `wods` (S8-B5; nunca `plans`, ni perezosas), y ningún módulo lo importa (va al
    final de
    `MODULES`); `plans` sigue importado solo por `memberships`."""
    arriba, perezosas = _grafo_real()
    assert arriba["dashboard"] == {
        "audit",
        "auth",
        "classes",
        "members",
        "memberships",
        "notifications",
        "payments",
        "wods",
    }
    assert perezosas["dashboard"] == set()
    assert "plans" not in arriba["dashboard"]
    importadores = {a for a, destinos in arriba.items() if "dashboard" in destinos}
    perezosos = {a for a, destinos in perezosas.items() if "dashboard" in destinos}
    assert importadores == set() and perezosos == set()
    assert {a for a, destinos in arriba.items() if "plans" in destinos} == {"memberships"}


PLANS_LAZY_MARK: Final = "# lazy: G-03 (plans -> memberships)"


def test_la_perezosa_de_plans_vive_en_service_con_su_comentario_y_sin_nombrar_membership() -> None:
    """S4A-B7 (S4A-D24, D25): la perezosa de `plans` vive solo en `plans/service.py` (o en
    `plans/changes.py` si S4A-D72 parte el archivo), cada una lleva el comentario exacto
    `# lazy: G-03 (plans -> memberships)` en su línea o en la anterior, y ningún archivo de
    `plans` nombra `Membership` (el ORM de otro módulo; cuenta por el contrato de
    `memberships.service`)."""
    archivos = sorted((MODULES_DIR / "plans").glob("*.py"))
    con_perezosa = sorted(
        archivo.name
        for archivo in archivos
        if service_edges(archivo.read_text(encoding="utf-8"), "plans")[1] == {"memberships"}
    )
    assert con_perezosa and set(con_perezosa) <= {"service.py", "changes.py"}, con_perezosa
    assert "service.py" in con_perezosa, con_perezosa
    for nombre in con_perezosa:
        fuente = (MODULES_DIR / "plans" / nombre).read_text(encoding="utf-8")
        lineas = fuente.splitlines()
        perezosas = _lineas_de_imports_perezosos(fuente, "plans")
        assert perezosas, nombre
        for numero in perezosas:
            vecinas = lineas[max(0, numero - 2) : numero]
            assert any(PLANS_LAZY_MARK in linea for linea in vecinas), (nombre, numero)
    nombran = sorted(
        archivo.name
        for archivo in archivos
        if any(
            isinstance(nodo, ast.Name | ast.alias | ast.Attribute)
            and "Membership"
            in {getattr(nodo, "id", None), getattr(nodo, "name", None), getattr(nodo, "attr", None)}
            for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8")))
        )
    )
    assert nombran == [], f"plans nombra Membership en {nombran}"


def _lineas_de_imports_perezosos(fuente: str, modulo: str) -> list[int]:
    """Líneas de los imports de otro service dentro de funciones (con o sin comentario)."""
    lineas: list[int] = []

    def visitar(nodo: ast.AST, dentro_de_funcion: bool) -> None:
        for hijo in ast.iter_child_nodes(nodo):
            en_funcion = dentro_de_funcion or isinstance(
                hijo, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
            )
            destinos = {_destino(n) for n in _nombres(hijo, modulo)} - {None, modulo}
            if en_funcion and destinos and isinstance(hijo, ast.stmt):
                lineas.append(hijo.lineno)
            visitar(hijo, en_funcion)

    visitar(ast.parse(fuente), False)
    return lineas


def test_control_la_marca_de_plans_exige_el_par_exacto() -> None:
    """Control negativo: una perezosa con la marca genérica de otro par no cuenta como la de
    `plans`, y una fuente que nombra `Membership` se detecta."""
    fuente = (
        "def contar():\n"
        "    # lazy: G-03 (payments -> memberships)\n"
        "    from app.modules.memberships import service\n"
    )
    numero = _lineas_de_imports_perezosos(fuente, "plans")
    assert numero == [3]
    vecinas = fuente.splitlines()[0:3]
    assert not any(PLANS_LAZY_MARK in linea for linea in vecinas)
    arbol = ast.parse("from app.modules.memberships.models import Membership\n")
    assert any(isinstance(n, ast.alias) and n.name == "Membership" for n in ast.walk(arbol))


def test_ningun_import_perezoso_fuera_de_la_lista_blanca() -> None:
    """Toda perezosa real está en la lista blanca (desde S3-B8, `payments → memberships`)."""
    _, perezosas = _grafo_real()
    fuera = sorted(_aristas(perezosas) - LAZY_IMPORT_WHITELIST)
    assert fuera == [], f"imports perezosos de otro service sin lista blanca: {fuera}"


def test_la_lista_blanca_es_la_de_g03() -> None:
    esperada = {
        ("payments", "memberships"),
        ("members", "memberships"),
        ("plans", "memberships"),
        ("members", "classes"),
    }
    assert frozenset(esperada) == LAZY_IMPORT_WHITELIST
    assert not LAZY_IMPORT_WHITELIST & ALLOWED_EDGES


def test_todo_import_perezoso_lleva_su_comentario() -> None:
    faltan = [
        f"{archivo.relative_to(MODULES_DIR).as_posix()}:{linea}"
        for archivo in sorted(MODULES_DIR.glob("*/*.py"))
        for linea in lazy_imports_sin_marca(
            archivo.read_text(encoding="utf-8"), archivo.parent.name
        )
    ]
    assert faltan == [], f"imports perezosos sin '{LAZY_MARK}': {faltan}"


PARES_EN_AMBOS_ORDENES = sorted({par for a, b in ALLOWED_EDGES for par in ((a, b), (b, a))})


@pytest.mark.parametrize(
    ("primero", "segundo"),
    PARES_EN_AMBOS_ORDENES,
    ids=[f"{a}-{b}" for a, b in PARES_EN_AMBOS_ORDENES],
)
def test_los_services_se_importan_en_un_proceso_limpio_en_ambos_ordenes(
    primero: str, segundo: str
) -> None:
    orden = f"import app.modules.{primero}.service, app.modules.{segundo}.service"
    resultado = subprocess.run(  # noqa: S603 - comando fijo armado con nombres de módulo
        [sys.executable, "-I", "-c", orden],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr[-2000:]


# Controles del analizador ------------------------------------------------------------------


def test_el_analizador_ve_todas_las_formas_de_import() -> None:
    fuente = (
        "from app.modules.settings import service as settings_service\n"
        "import app.modules.plans.service\n"
        "from ..members import service\n"
        "from app.modules.auth.schemas import UserOut\n"
        "from . import rules\n"
        "def f():\n"
        "    from app.modules.payments.service import payability\n"
        "    import importlib\n"
        "    importlib.import_module('app.modules.classes.service')\n"
    )
    arriba, perezosas = service_edges(fuente, "auth")
    assert arriba == {"settings", "plans", "members"}
    assert perezosas == {"payments", "classes"}


def test_el_propio_service_no_es_arista() -> None:
    arriba, perezosas = service_edges("from app.modules.auth import service\n", "auth")
    assert arriba == set() and perezosas == set()


def test_un_ciclo_solo_con_perezosas_no_cuenta_como_ciclo() -> None:
    """D2: `memberships → payments` arriba y `payments → memberships` perezosa (G-03) no son un
    ciclo de nivel de módulo."""
    memberships = "from app.modules.payments import service as payments_service\n"
    payments = (
        "def enriquecer():\n"
        "    # lazy: G-03 (payments -> memberships)\n"
        "    from app.modules.memberships import service\n"
    )
    arriba = {"memberships": service_edges(memberships, "memberships")[0]}
    arriba["payments"], perezosas = service_edges(payments, "payments")
    assert find_cycle(arriba) is None
    assert perezosas == {"memberships"}
    assert lazy_imports_sin_marca(payments, "payments") == []


def test_lazy_imports_sin_marca_ve_el_comentario_en_la_linea_o_la_anterior() -> None:
    fuente = (
        "from app.modules.members import service as members_service\n"
        "def con_marca():\n"
        "    # lazy: G-03 (payments -> memberships)\n"
        "    from app.modules.memberships import service\n"
        "def en_la_misma_linea():\n"
        "    from app.modules.memberships import service  # lazy: G-03\n"
        "def sin_marca():\n"
        "    from app.modules.memberships import service\n"
        "def ajeno():\n"
        "    from app.modules.memberships import schemas\n"
    )
    assert lazy_imports_sin_marca(fuente, "payments") == [8]


def test_find_cycle_detecta_un_ciclo_y_acepta_un_dag() -> None:
    assert find_cycle({"audit": {"auth"}, "auth": {"settings"}, "settings": set()}) is None
    ciclo = find_cycle({"a": {"b"}, "b": {"c"}, "c": {"a"}})
    assert ciclo is not None and ciclo[0] == ciclo[-1] and set(ciclo) == {"a", "b", "c"}
    assert find_cycle({"a": {"a"}}) == ["a", "a"]


def test_notifications_depende_de_members_y_memberships_a_nivel_de_modulo() -> None:
    """S5-B7 (S5-D47, G-04) y S5-B8 (S5-D212, `settings`): `generate.py` lee `members.service`
    (`channels_for`, `names_for`,
    `search_ids`) y `memberships.service` (`notification_candidates`, `has_current_or_future`) en un
    solo nivel y solo escribe en su esquema; nunca `plans` (el nombre del plan viaja en
    `NotificationCandidate`) ni imports perezosos. Desde S5-B10 (S5-D47) solo `dashboard` la
    importa (`today_count`)."""
    arriba, perezosas = _grafo_real()
    assert arriba["notifications"] == {"athletes", "members", "memberships", "settings"}
    assert perezosas["notifications"] == set()
    assert {a for a, destinos in arriba.items() if "notifications" in destinos} == {
        "dashboard",
        "portal",
    }  # S10-D2: `vapid_public_key`


def test_ningun_archivo_de_notifications_pasa_de_los_dos_vecinos_de_b7() -> None:
    """Los vecinos se importan en `generate.py`/`queries.py`/`service.py`, no en `rules.py`,
    `templates.py` ni `rules_crud.py` (puros o de solo su tabla)."""
    puros = ("rules.py", "templates.py", "rules_crud.py", "whatsapp.py", "events.py", "models.py")
    for nombre in puros:
        fuente = (MODULES_DIR / "notifications" / nombre).read_text(encoding="utf-8")
        arriba, perezosas = service_edges(fuente, "notifications")
        assert arriba == set() and perezosas == set(), nombre


def test_la_arista_notifications_a_settings_tiene_uso_real_en_sending() -> None:
    """S5-B8 (S5-D212): la arista no es decorativa; `sending.py` importa `settings.service` para
    leer `channels.email.enabled`, y ningún archivo puro del módulo la usa. # Rojo B8"""
    fuente = (MODULES_DIR / "notifications" / "sending.py").read_text(encoding="utf-8")
    arriba, perezosas = service_edges(fuente, "notifications")
    assert "settings" in arriba and "settings" not in perezosas
    assert ("notifications", "settings") in ALLOWED_EDGES


# S5-B9 (D37): los correos de cuenta no pasan por la cola de `notifications`. # Rojo B9

AUTH_DIR = MODULES_DIR / "auth"


def test_auth_no_depende_de_notifications_y_mantiene_la_arista_a_settings() -> None:
    arriba, perezosas = _grafo_real()
    assert "notifications" not in arriba["auth"] | perezosas["auth"]
    assert "settings" in arriba["auth"]


@pytest.mark.parametrize("archivo", ["links.py", "users.py"])
def test_auth_envia_los_correos_de_cuenta_con_core_mail_directamente(archivo: str) -> None:
    fuente = (AUTH_DIR / archivo).read_text(encoding="utf-8")
    patron = r"^from app.core(.mail| import .*mail)"
    assert re.search(patron, fuente, re.MULTILINE), f"{archivo} debe llamar app.core.mail (S5-D37)"
    assert "notifications" not in fuente


def test_auth_no_usa_smtplib_ni_importa_el_texto_de_otro_modulo() -> None:
    for archivo in AUTH_DIR.glob("*.py"):
        assert "smtplib" not in archivo.read_text(encoding="utf-8"), archivo.name
    assert (AUTH_DIR / "mail_texts.py").exists()
    for otro in MODULES_DIR.glob("*/*.py"):
        if otro.parent.name != "auth":
            assert "auth.mail_texts" not in otro.read_text(encoding="utf-8"), otro


def test_attachments_no_tiene_aristas_salientes_a_otros_modulos() -> None:
    """S6-C1 (S6-D18, S6-D60): `attachments` no importa el `service.py` de ningún módulo ni a
    nivel de módulo ni perezoso. S6-C2: la única arista que nombra a `attachments` es
    `members -> attachments`, de nivel de módulo (no perezosa, fuera de la lista blanca)."""
    assert (MODULES_DIR / "attachments" / "service.py").is_file()
    arriba, perezosas = _grafo_real()
    assert arriba["attachments"] == set()
    assert perezosas["attachments"] == set()
    assert {par for par in ALLOWED_EDGES if "attachments" in par} == {("members", "attachments")}
    assert not any("attachments" in par for par in LAZY_IMPORT_WHITELIST)
    assert ("members", "attachments") in _aristas(arriba)


def test_wods_no_tiene_aristas_salientes_en_a1() -> None:
    """S8-A1 (S8-D5): `wods` no importa el `service.py` de ningun otro modulo; la arista
    `classes -> wods` llega en A4 (S8-D4) y nunca `wods -> classes`."""
    arriba, perezosas = _grafo_real()
    assert arriba["wods"] == set()
    assert perezosas["wods"] == set()
