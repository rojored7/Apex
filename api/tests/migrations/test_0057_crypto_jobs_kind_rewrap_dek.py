# ruff: noqa: S608
"""`0057_crypto_jobs_kind_rewrap_dek` (S10-R1, US-199; S10-D54). # Rojo R1

Padre `0056_crypto_keys_purpose_kem`. Solo cambia el CHECK `ck_crypto_jobs_kind`: suma el tipo
`rewrap_dek` (la re-envoltura de las DEK a ML-KEM-768 y de vuelta). Los triggers de `crypto_jobs`
no cambian (el api solo toca jobs `rotate`). `downgrade` aborta nombrando el conteo si hay jobs
`rewrap_dek` (los jobs son historia y nunca se borran).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.factories.triggers import disable_user_sql, rearm_always_sql
from tests.migrations._apoyo_notificaciones import SYSTEM_USER_ID, consultar

REVISION = "0057_crypto_jobs_kind_rewrap_dek"
PADRE = "0056_crypto_keys_purpose_kem"
TABLA = "crypto.crypto_jobs"


def _ejecutar(url: str, *sentencias: str) -> None:
    async def correr() -> None:
        conexion = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
        try:
            for sql in sentencias:
                await conexion.execute(sql)
        finally:
            await conexion.close()

    asyncio.run(correr())


def _mensaje(url: str, sql: str) -> str:
    async def correr() -> str:
        conexion = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
        tx = conexion.transaction()
        await tx.start()
        try:
            await conexion.execute(sql)
        except asyncpg.PostgresError as error:
            return str(error)
        finally:
            await tx.rollback()
            await conexion.close()
        return ""

    return asyncio.run(correr())


def _insertar(kind: str) -> str:
    return (
        f"INSERT INTO {TABLA} (id, kind, status, total, done, error, created_by) "
        f"VALUES (gen_random_uuid(), '{kind}', 'failed', 3, 1, 'busy', '{SYSTEM_USER_ID}')"
    )


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    try:
        scripts.get_revision(REVISION)
    except Exception as error:
        pytest.fail(f"no existe la revisión {REVISION}: {type(error).__name__}")
    yield migrated_database


def test_la_revision_cuelga_de_0056_y_es_head(alembic_config: Config, base: str) -> None:
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    assert len(REVISION) <= 32
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_el_check_de_kind_admite_rewrap_dek_y_sigue_rechazando_lo_demas(base: str) -> None:
    (fila,) = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conrelid = 'crypto.crypto_jobs'::regclass AND conname = 'ck_crypto_jobs_kind'",
    )
    definicion = str(fila["def"])
    for tipo in ("rotate", "reencrypt", "migrate_provider", "rewrap", "rewrap_dek"):
        assert f"'{tipo}'" in definicion
    assert _mensaje(base, _insertar("rewrap_dek")) == ""
    assert "ck_crypto_jobs_kind" in _mensaje(base, _insertar("rewrap_x"))


def test_los_triggers_de_jobs_no_cambian_y_siguen_activos(base: str) -> None:
    filas = consultar(
        base,
        "SELECT tgname, tgenabled FROM pg_trigger WHERE tgrelid = 'crypto.crypto_jobs'::regclass "
        "AND NOT tgisinternal",
    )
    assert {f["tgname"] for f in filas} == {
        "crypto_jobs_guard",
        "crypto_jobs_forbid_truncate",
        "crypto_jobs_guard_insert",
        "crypto_jobs_guard_update",
    }
    assert all(f["tgenabled"] == b"A" for f in filas)


def test_downgrade_aborta_con_jobs_rewrap_dek_y_no_cambia_nada(
    alembic_config: Config, base: str
) -> None:
    try:
        _ejecutar(base, _insertar("rewrap_dek"))
        with pytest.raises(Exception, match="rewrap_dek"):
            command.downgrade(alembic_config, PADRE)
        # La bajada corre en una sola transacción: al abortar, la base queda en el head actual
        # (V7: ya no es 0057, hay migraciones posteriores).
        (head,) = ScriptDirectory.from_config(alembic_config).get_heads()
        assert consultar(base, "SELECT version_num FROM alembic_version")[0]["version_num"] == head
    finally:
        _ejecutar(
            base,
            disable_user_sql(TABLA),
            f"DELETE FROM {TABLA} WHERE kind = 'rewrap_dek'",
            rearm_always_sql(TABLA),
        )


def test_downgrade_sin_jobs_restaura_el_check_y_el_ciclo_vuelve(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        assert "ck_crypto_jobs_kind" in _mensaje(base, _insertar("rewrap_dek"))
    finally:
        command.upgrade(alembic_config, "head")
    assert _mensaje(base, _insertar("rewrap_dek")) == ""
