"""`0058_results_member_rejected_ix` (V7, DB-M1; S10-D106). # Rojo V7

Padre `0057_crypto_jobs_kind_rewrap_dek`. Índice parcial `ix_wod_results_member_rejected
(member_id, wod_id) WHERE rejected_at IS NOT NULL` en `results.wod_results`: lo usa «mis
resultados» con descartados (`_visible_rejected`), que los índices parciales por `is_current` no
cubren. Solo un índice: `downgrade` lo borra sin tocar datos.
"""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import consultar

REVISION = "0058_results_member_rejected_ix"
PADRE = "0057_crypto_jobs_kind_rewrap_dek"
INDICE = "ix_wod_results_member_rejected"
SQL_INDICE = (
    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'results' "
    "AND tablename = 'wod_results' AND indexname = $1"
)


def test_cuelga_de_0057_y_tiene_id_corto(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    revision = ScriptDirectory.from_config(alembic_config).get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE


def test_indice_parcial_de_descartados_por_socio(migrated_database: str) -> None:
    (ix,) = consultar(migrated_database, SQL_INDICE, INDICE)
    definicion = str(ix["indexdef"])
    assert "(member_id, wod_id)" in definicion
    assert "rejected_at IS NOT NULL" in definicion
    assert "UNIQUE" not in definicion


def test_downgrade_y_upgrade_son_reversibles(
    alembic_config: Config, migrated_database: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        assert consultar(migrated_database, SQL_INDICE, INDICE) == []
    finally:
        command.upgrade(alembic_config, "head")
    assert len(consultar(migrated_database, SQL_INDICE, INDICE)) == 1
