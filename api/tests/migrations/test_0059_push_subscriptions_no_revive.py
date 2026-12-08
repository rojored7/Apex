"""`0059_push_subs_no_revive` (V7, DB-M3; S10-D106). # Rojo V7

Padre `0058_results_member_rejected_ix`. Trigger `push_subscriptions_no_revive` (`BEFORE UPDATE`,
por fila, `ENABLE ALWAYS`) sobre `members.push_subscriptions`: una suscripción dada de baja
(`disabled_at` lleno) no revive y su `disabled_reason` no cambia, aunque el rol tenga `UPDATE` de
esas columnas. La baja de una viva y los cambios de otras columnas siguen permitidos.
"""

from __future__ import annotations

from datetime import UTC, datetime

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import consultar, resultados
from tests.migrations.test_0049_members_push_subscriptions import (
    TABLA,
    _escenario,
    _suscripcion,
)

REVISION = "0059_push_subs_no_revive"
PADRE = "0058_results_member_rejected_ix"
TRIGGER = "push_subscriptions_no_revive"
INMUTABLE = "P0001"
AHORA = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _actualizar(sql_set: str, *args: object) -> tuple[str, tuple[object, ...]]:
    return f"UPDATE {TABLA} SET {sql_set}", args  # noqa: S608


def _baja(**cambios: object) -> dict[str, object]:
    return _suscripcion(None, disabled_at=AHORA, disabled_reason="gone", **cambios)


def _correr(url: str, actualizacion: tuple[str, tuple[object, ...]], *, baja: bool) -> str:
    fila = _baja() if baja else _suscripcion(None)
    [(estado, _)] = resultados(url, [[*_escenario(fila), actualizacion]])
    return estado


def test_cuelga_de_0058_y_tiene_id_corto(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    revision = ScriptDirectory.from_config(alembic_config).get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = ScriptDirectory.from_config(alembic_config).get_heads()
    assert REVISION in {
        r.revision
        for r in ScriptDirectory.from_config(alembic_config).iterate_revisions(head, "base")
    }


def test_el_trigger_existe_y_dispara_siempre(migrated_database: str) -> None:
    (fila,) = consultar(
        migrated_database,
        "SELECT tgenabled, tgtype FROM pg_trigger WHERE tgrelid = to_regclass($1) AND tgname = $2",
        TABLA,
        TRIGGER,
    )
    assert fila["tgenabled"] == b"A"
    assert fila["tgtype"] & 1 and fila["tgtype"] & 2 and fila["tgtype"] & 16  # fila, BEFORE, UPDATE


def test_una_baja_no_revive(migrated_database: str) -> None:
    assert (
        _correr(
            migrated_database,
            _actualizar("disabled_at = NULL, disabled_reason = NULL"),
            baja=True,
        )
        == INMUTABLE
    )


def test_una_baja_no_cambia_su_motivo_ni_su_fecha(migrated_database: str) -> None:
    assert (
        _correr(migrated_database, _actualizar("disabled_reason = 'member'"), baja=True)
        == INMUTABLE
    )
    assert (
        _correr(
            migrated_database,
            _actualizar("disabled_at = disabled_at + interval '1 day'"),
            baja=True,
        )
        == INMUTABLE
    )


def test_otras_columnas_de_una_baja_si_cambian(migrated_database: str) -> None:
    assert (
        _correr(migrated_database, _actualizar("user_agent = 'x', updated_at = now()"), baja=True)
        == ""
    )


def test_una_viva_se_da_de_baja_con_cualquier_motivo_valido(migrated_database: str) -> None:
    for motivo in ("member", "gone", "replaced"):
        paso = _actualizar("disabled_at = now(), disabled_reason = $1", motivo)
        assert _correr(migrated_database, paso, baja=False) == "", motivo


def test_downgrade_quita_trigger_y_funcion_y_el_ciclo_vuelve(
    alembic_config: Config, migrated_database: str
) -> None:
    sql_fn = "SELECT 1 FROM pg_proc WHERE proname = 'forbid_push_subscription_revival'"
    try:
        command.downgrade(alembic_config, PADRE)
        assert (
            consultar(
                migrated_database,
                "SELECT 1 FROM pg_trigger WHERE tgrelid = to_regclass($1) AND tgname = $2",
                TABLA,
                TRIGGER,
            )
            == []
        )
        assert consultar(migrated_database, sql_fn) == []
        revivir = _correr(
            migrated_database, _actualizar("disabled_at = NULL, disabled_reason = NULL"), baja=True
        )
        assert revivir == ""  # sin trigger, el CHECK de pareja (NULL, NULL) deja revivir
    finally:
        command.upgrade(alembic_config, "head")
    assert len(consultar(migrated_database, sql_fn)) == 1
