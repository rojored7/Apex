"""`0048_results_reject` (S10-C2, S10-D34, M-5): el descarte de un envío del socio.

Padre `0047_results_source_portal`. `results.wod_results` gana `rejected_by`, `rejected_at` y
`reject_reason` (nulos). CHECK: motivo de lista cerrada, las tres columnas o ninguna, y un
descartado es `pending`, no vigente y de origen `portal`. La guarda de `0040` (reemplazada) deja
pasar los tres campos de nulo a valor solo en el `UPDATE` que apaga un `pending` vigente del
portal sin cambiar `status`, y no se reescriben; `require_successor` no exige sucesor a un
descartado; una fila nunca nace descartada. `downgrade` aborta con descartes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.context import SYSTEM_USER_ID
from tests.conftest import LIMPIAR_WOD_RESULTS
from tests.migrations._apoyo_notificaciones import consultar, existe, resultados
from tests.migrations.test_0023_attachments import _ejecutar
from tests.migrations.test_0036_results_wod_results import TABLA, fila
from tests.migrations.test_0037_results_immutability import GUARDA, _confirmar, _upd

REVISION = "0048_results_reject"
PADRE = "0047_results_source_portal"
CHECK_VIOLATION = "23514"
DESCARTAR = "is_current = false, rejected_by = $2, rejected_at = now(), reject_reason = 'duplicado'"
MOTIVOS = ("marca_incorrecta", "no_asistio", "duplicado", "otro")


def _pendiente(**cambios: Any) -> tuple[str, list[Any]]:
    valores: dict[str, Any] = {"status": "pending", "vby": None, "vat": None, "source": "portal"}
    valores.update(cambios)
    return fila(**valores)


def _descartar(rid: Any, motivo: str = "duplicado") -> tuple[str, list[Any]]:
    return _upd(
        rid,
        f"is_current = false, rejected_by = $2, rejected_at = now(), reject_reason = '{motivo}'",
        SYSTEM_USER_ID,
    )


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    try:
        yield migrated_database
    finally:
        if existe(migrated_database, TABLA):
            _ejecutar(migrated_database, LIMPIAR_WOD_RESULTS)


def test_cuelga_de_0047_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_las_tres_columnas_nacen_nulas_y_los_tres_check_existen(base: str) -> None:
    columnas = consultar(
        base,
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'results' AND table_name = 'wod_results' "
        "AND column_name IN ('rejected_by', 'rejected_at', 'reject_reason')",
    )
    assert {c["column_name"]: c["is_nullable"] for c in columnas} == {
        "rejected_by": "YES",
        "rejected_at": "YES",
        "reject_reason": "YES",
    }
    checks = consultar(
        base,
        "SELECT conname FROM pg_constraint WHERE conrelid = 'results.wod_results'::regclass "
        "AND contype = 'c' AND conname LIKE 'ck_wod_results_reject%'",
    )
    assert {c["conname"] for c in checks} == {
        "ck_wod_results_reject_reason",
        "ck_wod_results_rejected_shape",
        "ck_wod_results_rejected_state",
    }


@pytest.mark.parametrize("motivo", MOTIVOS)
def test_un_pending_vigente_del_portal_se_descarta_con_cada_motivo(base: str, motivo: str) -> None:
    rid = uuid4()
    assert resultados(base, [[_pendiente(id=rid), _descartar(rid, motivo)]]) == [("", None)]


def test_un_motivo_fuera_de_la_lista_viola_el_check(base: str) -> None:
    rid = uuid4()
    salidas = resultados(
        base, [[_pendiente(id=rid), _descartar(rid, "porque_si")], [_pendiente(id=uuid4())]]
    )
    assert salidas == [(CHECK_VIOLATION, "ck_wod_results_reject_reason"), ("", None)]


@pytest.mark.parametrize(
    "asignacion",
    [
        "is_current = false, rejected_by = $2",
        "is_current = false, rejected_by = $2, rejected_at = now()",
        "is_current = false, rejected_at = now(), reject_reason = 'otro'",
        "is_current = false, reject_reason = 'otro'",
    ],
)
def test_las_tres_columnas_van_juntas_o_ninguna(base: str, asignacion: str) -> None:
    rid = uuid4()
    previa = _pendiente(id=rid)
    sql, args = _upd(rid, asignacion, SYSTEM_USER_ID)
    salidas = resultados(base, [[previa, (sql, args if "$2" in asignacion else args[:1])]])
    assert salidas == [(CHECK_VIOLATION, "ck_wod_results_rejected_shape")]


def test_un_descartado_sigue_pending_y_no_vigente(base: str) -> None:
    rid = uuid4()
    asignacion = "rejected_by = $2, rejected_at = now(), reject_reason = 'otro'"  # sigue vigente
    sin_apagar = _upd(rid, asignacion, SYSTEM_USER_ID)
    validar_y_descartar = _upd(
        rid,
        "status = 'validated', validated_by = $2, validated_at = now(), " + DESCARTAR,
        SYSTEM_USER_ID,
    )
    salidas = resultados(
        base,
        [
            [_pendiente(id=rid), sin_apagar],
            [_pendiente(id=rid), validar_y_descartar],
        ],
    )
    assert salidas[0][0] in {GUARDA, CHECK_VIOLATION}  # la guarda lo ve antes que el CHECK
    assert salidas[1][0] in {GUARDA, CHECK_VIOLATION}  # la guarda o el CHECK lo impiden


@pytest.mark.parametrize("origen", ["desk", "kiosk"])
def test_solo_se_descarta_un_envio_del_portal(base: str, origen: str) -> None:
    rid = uuid4()
    previa = _pendiente(id=rid, source=origen)
    assert resultados(base, [[previa, _descartar(rid)]]) == [(GUARDA, None)]


def test_un_validado_no_se_descarta(base: str) -> None:
    rid = uuid4()
    previa = fila(id=rid, source="portal")  # validated, vigente, portal
    assert resultados(base, [[previa, _descartar(rid)]]) == [(GUARDA, None)]


def test_el_descarte_no_se_reescribe(base: str) -> None:
    rid = uuid4()
    previos = [_pendiente(id=rid), _descartar(rid, "otro")]
    cambios = [
        _upd(rid, "reject_reason = 'duplicado'"),
        _upd(rid, "rejected_by = NULL"),
        _upd(rid, "rejected_at = now() + interval '1 second'"),
        _upd(rid, "is_current = true"),
    ]
    salidas = resultados(base, [[*previos, c] for c in cambios])
    assert [s[0] for s in salidas] == [GUARDA] * 4


def test_un_descartado_no_pasa_a_validado(base: str) -> None:
    rid = uuid4()
    validar = _upd(
        rid, "status = 'validated', validated_by = $2, validated_at = now()", SYSTEM_USER_ID
    )
    salidas = resultados(base, [[_pendiente(id=rid), _descartar(rid), validar]])
    assert salidas[0][0] in {GUARDA, CHECK_VIOLATION}


def test_una_fila_descartada_no_exige_sucesor_y_una_apagada_sin_descarte_si(base: str) -> None:
    a, b = uuid4(), uuid4()
    assert _confirmar(base, [_pendiente(id=a), _descartar(a)]) == ""
    assert _confirmar(base, [_pendiente(id=b), _upd(b, "is_current = false")]) == GUARDA


def test_el_socio_puede_enviar_otro_tras_el_descarte(base: str) -> None:
    a, b = uuid4(), uuid4()
    assert _confirmar(base, [_pendiente(id=a), _descartar(a), _pendiente(id=b)]) == ""


def test_una_fila_nunca_nace_descartada(base: str) -> None:
    # El INSERT de `fila` no lista las columnas del descarte: se inserta y se rellena aparte.
    nacida = (
        "INSERT INTO results.wod_results (id, created_by, wod_id, member_id, wod_date, level, "
        "seconds, status, recorded_by, is_current, source, rejected_by, rejected_at, "
        "reject_reason) VALUES ($1, $2, $3, $4, $5, 'rx', 300, 'pending', $2, true, 'portal', "
        "$2, now(), 'otro')"
    )
    from datetime import date

    salida = resultados(
        base,
        [[(nacida, [uuid4(), SYSTEM_USER_ID, uuid4(), uuid4(), date(2026, 10, 21)])]],
    )
    assert salida[0][0] in {GUARDA, CHECK_VIOLATION}


def test_las_guardas_siguen_siempre_activas(base: str) -> None:
    filas = consultar(
        base,
        "SELECT tgname, tgenabled FROM pg_trigger WHERE tgname IN "
        "('wod_results_guard_update', 'wod_results_guard_insert', 'wod_results_require_successor')",
    )
    assert filas and all(f["tgenabled"] in {"A", b"A"} for f in filas)
    assert len(filas) == 3


def test_downgrade_aborta_con_descartes(alembic_config: Config, base: str) -> None:
    rid = uuid4()
    insertar, args_ins = _pendiente(id=rid)
    descartar, args_desc = _descartar(rid)

    async def sembrar() -> None:
        import asyncpg

        from tests.migrations._apoyo_notificaciones import _dsn

        conexion = await asyncpg.connect(_dsn(base))
        try:
            await conexion.execute(insertar, *args_ins)
            await conexion.execute(descartar, *args_desc)
        finally:
            await conexion.close()

    asyncio.run(sembrar())
    with pytest.raises(Exception, match="descartad"):
        command.downgrade(alembic_config, PADRE)
    revision = consultar(base, "SELECT version_num FROM public.alembic_version")
    cabeza = ScriptDirectory.from_config(alembic_config).get_current_head()
    assert [r["version_num"] for r in revision] == [cabeza]  # DDL transaccional: nada se deshizo
    (descartado,) = consultar(
        base, "SELECT reject_reason, is_current FROM results.wod_results WHERE id = $1", rid
    )
    assert (descartado["reject_reason"], descartado["is_current"]) == ("duplicado", False)


def test_no_se_inserta_un_sucesor_de_una_fila_descartada(base: str) -> None:
    """Revisión de BD (MEDIUM): el descartado no tiene sucesor; un envío nuevo es independiente."""
    a, b, c = uuid4(), uuid4(), uuid4()
    salidas = resultados(
        base,
        [
            [_pendiente(id=a), _descartar(a), _pendiente(id=b, sup=a)],
            [_pendiente(id=c), _upd(c, "is_current = false"), _pendiente(id=b, sup=c)],
        ],
    )
    assert salidas[0] == (GUARDA, None)
    assert salidas[1] == ("", None)  # un sucesor legítimo de una fila apagada sigue pasando
