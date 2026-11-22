"""`0053_crypto_backup_signatures` (S10-G2, US-196; S10-D56). # Rojo G2

Padre `0052_notifications_record_target`. Crea `crypto.backup_signatures` (append-only, una fila por
firma de un manifiesto de respaldo hecha por el bus):
- comunes más `manifest_name` (CHECK `^(apex|pre-deploy|pre-restore)-AAAAMMDD-HHMMSS$`),
  `manifest_sha256 char(64)` (CHECK de 64 hexadecimales), `manifest_created_at`, `signature`,
  `key_id` (FK `RESTRICT` a `crypto.crypto_keys`), `algorithm` (`Ed25519` o `ML-DSA-65`),
  `payload_version` (por omisión 1, mayor o igual a 1) y `signed_at`;
- único `(manifest_sha256, key_id)` (S10-D56): un digest admite otra firma con otra llave,
  nunca dos con la misma;
- índice `ix_backup_signatures_signed_at (signed_at DESC)`;
- triggers `backup_signatures_forbid_mutation` (UPDATE o DELETE) y
  `backup_signatures_forbid_truncate` con `ENABLE ALWAYS` (`tgenabled = 'A'`), sobre
`crypto.forbid_backup_signature_mutation()`. `downgrade`: triggers, función y tabla.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.conftest import LIMPIAR_BACKUP_SIGNATURES
from tests.factories.crypto_material import APXW1
from tests.factories.triggers import disable_user_sql, rearm_always_sql
from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    FOREIGN_KEY_VIOLATION,
    UNIQUE_VIOLATION,
    columnas,
    consultar,
    existe,
    resultados,
)

REVISION = "0053_crypto_backup_signatures"
PADRE = "0052_notifications_record_target"
SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000001")
INMUTABLE = "P0001"
DIGEST = "0123456789abcdef" * 4
KEY_ID = UUID("00000000-0000-0000-0000-0000000000b1")
KEY_ID_2 = UUID("00000000-0000-0000-0000-0000000000b2")
CLASE_LLAVE = "test.cero_cincuenta_y_tres"
AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
TRIGGERS = ("backup_signatures_forbid_mutation", "backup_signatures_forbid_truncate")
FUNCION = "forbid_backup_signature_mutation"
TABLA = "crypto.backup_signatures"

COLUMNAS = {
    "id": ("uuid", "NO"),
    "manifest_name": ("text", "NO"),
    "manifest_sha256": ("character", "NO"),
    "manifest_created_at": ("timestamp with time zone", "NO"),
    "signature": ("text", "NO"),
    "key_id": ("uuid", "NO"),
    "algorithm": ("text", "NO"),
    "payload_version": ("smallint", "NO"),
    "signed_at": ("timestamp with time zone", "NO"),
    "created_at": ("timestamp with time zone", "NO"),
    "updated_at": ("timestamp with time zone", "NO"),
    "created_by": ("uuid", "NO"),
}


def _dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _ejecutar(url: str, *sentencias: str) -> None:
    async def correr() -> None:
        conexion = await asyncpg.connect(_dsn(url))
        try:
            for sql in sentencias:
                await conexion.execute(sql)
        finally:
            await conexion.close()

    asyncio.run(correr())


def _sqlstate(url: str, *sentencias: str) -> str | None:
    try:
        _ejecutar(url, *sentencias)
    except asyncpg.PostgresError as error:
        return str(error.sqlstate)
    return None


def _firma(**cambios: Any) -> dict[str, Any]:
    fila: dict[str, Any] = {
        "id": uuid4(),
        "manifest_name": "apex-20261121-020000",
        "manifest_sha256": DIGEST,
        "manifest_created_at": AHORA,
        "signature": "apx1." + str(KEY_ID) + ".ML-DSA-65.c2lnbmF0dXJh",
        "key_id": KEY_ID,
        "algorithm": "ML-DSA-65",
        "payload_version": 1,
        "signed_at": AHORA,
        "created_by": SYSTEM_USER_ID,
    }
    fila.update(cambios)
    return fila


def _paso(tabla: str, fila: dict[str, Any]) -> tuple[str, list[Any]]:
    cols = list(fila)
    marcas = ", ".join(f"${i}" for i in range(1, len(cols) + 1))
    sql = f"INSERT INTO {tabla} ({', '.join(cols)}) VALUES ({marcas})"  # noqa: S608
    return sql, [fila[c] for c in cols]


def _insertar(url: str, tabla: str, fila: dict[str, Any]) -> None:
    sql, args = _paso(tabla, fila)

    async def correr() -> None:
        conexion = await asyncpg.connect(_dsn(url))
        try:
            await conexion.execute(sql, *args)
        finally:
            await conexion.close()

    asyncio.run(correr())


def _llave(llave_id: UUID, **cambios: Any) -> dict[str, Any]:
    fila: dict[str, Any] = {
        "id": llave_id,
        "created_by": SYSTEM_USER_ID,
        "purpose": "encrypt",
        "data_class": CLASE_LLAVE,
        "algorithm": "A256GCM",
        "provider": "local",
        "version": 1 if llave_id == KEY_ID else 2,
        "state": "active",
        "wrapped_material": APXW1,
    }
    fila.update(cambios)
    return fila


def _revision_existe(alembic_config: Config) -> None:
    scripts = ScriptDirectory.from_config(alembic_config)
    try:
        revision = scripts.get_revision(REVISION)
    except Exception as error:
        pytest.fail(f"no existe la revisión {REVISION}: {type(error).__name__}")
    if revision is None:
        pytest.fail(f"no existe la revisión {REVISION}")


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    """La base migrada con `0053`, con dos llaves de prueba; borra las firmas que la prueba deje."""
    _revision_existe(alembic_config)
    _insertar(migrated_database, "crypto.crypto_keys", _llave(KEY_ID))
    _insertar(
        migrated_database,
        "crypto.crypto_keys",
        _llave(KEY_ID_2, purpose="index", algorithm="HMAC-SHA256"),
    )
    try:
        yield migrated_database
    finally:
        if existe(migrated_database, TABLA):
            _ejecutar(migrated_database, LIMPIAR_BACKUP_SIGNATURES)
        _ejecutar(
            migrated_database,
            disable_user_sql("crypto.crypto_keys"),
            f"DELETE FROM crypto.crypto_keys WHERE data_class = '{CLASE_LLAVE}'",  # noqa: S608
            rearm_always_sql("crypto.crypto_keys"),
        )


def test_la_revision_cuelga_de_0052_y_esta_en_la_cadena_hasta_head(alembic_config: Config) -> None:
    _revision_existe(alembic_config)
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_columnas_tipos_y_nulabilidad(base: str) -> None:
    assert columnas(base, TABLA) == COLUMNAS
    largo = consultar(
        base,
        "SELECT character_maximum_length AS n FROM information_schema.columns "
        "WHERE table_schema = 'crypto' AND table_name = 'backup_signatures' "
        "AND column_name = 'manifest_sha256'",
    )[0]["n"]
    assert largo == 64


def test_payload_version_vale_1_por_omision(base: str) -> None:
    filas = consultar(
        base,
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_schema = 'crypto' AND table_name = 'backup_signatures' "
        "AND column_name = 'payload_version'",
    )
    assert filas and str(filas[0]["column_default"]).strip("() ").startswith("1")


def test_indices_unico_por_digest_y_llave_y_signed_at_descendente(base: str) -> None:
    filas = consultar(
        base,
        "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = 'crypto' AND tablename = 'backup_signatures'",
    )
    por_nombre = {f["indexname"]: f["indexdef"] for f in filas}
    unico = por_nombre["uq_backup_signatures_sha256_key"]
    assert unico.startswith("CREATE UNIQUE INDEX") and unico.endswith("(manifest_sha256, key_id)")
    assert por_nombre["ix_backup_signatures_signed_at"].endswith("(signed_at DESC)")
    assert len(filas) == 3  # la PK, el único y `signed_at DESC`


def test_una_fila_valida_entra_y_los_dos_algoritmos_y_los_tres_prefijos_se_aceptan(
    base: str,
) -> None:
    _insertar(base, TABLA, _firma())
    _insertar(base, TABLA, _firma(manifest_sha256="1" * 64, algorithm="Ed25519"))
    _insertar(
        base, TABLA, _firma(manifest_sha256="2" * 64, manifest_name="pre-deploy-20261121-020000")
    )
    _insertar(
        base, TABLA, _firma(manifest_sha256="3" * 64, manifest_name="pre-restore-20261121-020000")
    )
    assert consultar(base, "SELECT count(*) AS n FROM crypto.backup_signatures")[0]["n"] == 4


def test_el_mismo_digest_con_otra_llave_entra_y_con_la_misma_llave_no(base: str) -> None:
    _insertar(base, TABLA, _firma())
    _insertar(base, TABLA, _firma(key_id=KEY_ID_2))
    estado, _ = resultados(base, [[_paso(TABLA, _firma())]])[0]
    assert estado == UNIQUE_VIOLATION


@pytest.mark.parametrize(
    "cambios",
    [
        {"manifest_sha256": "A" * 64},
        {"manifest_sha256": "g" * 64},
        {"manifest_sha256": "a" * 63},
        {"manifest_sha256": "a" * 63 + " "},
        {"manifest_name": "latest"},
        {"manifest_name": "apex-2026112-020000"},
        {"manifest_name": "otro-20261121-020000"},
        {"manifest_name": "apex-20261121-020000\n"},
        {"manifest_name": "../apex-20261121-020000"},
        {"algorithm": "RSA"},
        {"algorithm": "ed25519"},
        {"algorithm": "ML-DSA-44"},
        {"payload_version": 0},
        {"payload_version": -1},
    ],
)
def test_cada_check_rechaza(base: str, cambios: dict[str, Any]) -> None:
    estado, _ = resultados(base, [[_paso(TABLA, _firma(**cambios))]])[0]
    assert estado == CHECK_VIOLATION


@pytest.mark.parametrize(
    "sentencia",
    [
        "UPDATE crypto.backup_signatures SET algorithm = 'Ed25519'",
        "UPDATE crypto.backup_signatures SET signature = 'x'",
        "DELETE FROM crypto.backup_signatures",
        "TRUNCATE crypto.backup_signatures",
    ],
    ids=["update_algoritmo", "update_firma", "delete", "truncate"],
)
def test_update_delete_y_truncate_se_rechazan(base: str, sentencia: str) -> None:
    _insertar(base, TABLA, _firma())
    assert _sqlstate(base, sentencia) == INMUTABLE
    assert len(consultar(base, "SELECT id FROM crypto.backup_signatures")) == 1


@pytest.mark.parametrize(
    "sentencia",
    [
        "UPDATE crypto.backup_signatures SET algorithm = 'Ed25519'",
        "DELETE FROM crypto.backup_signatures",
        "TRUNCATE crypto.backup_signatures",
    ],
    ids=["update", "delete", "truncate"],
)
def test_bajo_replica_los_triggers_siguen_disparando(base: str, sentencia: str) -> None:
    _insertar(base, TABLA, _firma())
    assert _sqlstate(base, "SET session_replication_role = replica", sentencia) == INMUTABLE
    assert len(consultar(base, "SELECT id FROM crypto.backup_signatures")) == 1


def test_triggers_en_always_con_la_definicion_esperada(base: str) -> None:
    filas = consultar(
        base,
        "SELECT t.tgname, t.tgenabled::text AS estado, pg_get_triggerdef(t.oid) AS def, "
        "p.proname AS funcion, n.nspname AS esquema "
        "FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
        "JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE t.tgrelid = 'crypto.backup_signatures'::regclass AND NOT t.tgisinternal",
    )
    por_nombre = {f["tgname"]: f for f in filas}
    assert set(por_nombre) == set(TRIGGERS)
    assert {f["estado"] for f in filas} == {"A"}
    mutacion, vaciado = (por_nombre[n] for n in TRIGGERS)
    assert "BEFORE DELETE OR UPDATE" in mutacion["def"] and "FOR EACH ROW" in mutacion["def"]
    assert "BEFORE TRUNCATE" in vaciado["def"]
    assert (mutacion["esquema"], mutacion["funcion"]) == ("crypto", FUNCION)


def test_key_id_es_llave_foranea_restrict_a_crypto_keys(base: str) -> None:
    filas = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conrelid = 'crypto.backup_signatures'::regclass AND contype = 'f'",
    )
    assert len(filas) == 1
    assert "FOREIGN KEY (key_id) REFERENCES crypto.crypto_keys(id)" in filas[0]["def"]
    assert "ON DELETE RESTRICT" in filas[0]["def"]
    estado, _ = resultados(base, [[_paso(TABLA, _firma(key_id=uuid4()))]])[0]
    assert estado == FOREIGN_KEY_VIOLATION


def test_la_funcion_del_trigger_es_security_invoker_con_search_path_fijo(base: str) -> None:
    fila = consultar(
        base,
        "SELECT pg_get_functiondef('crypto.forbid_backup_signature_mutation'::regproc) AS def, "
        "prosecdef AS definer FROM pg_proc "
        "WHERE oid = 'crypto.forbid_backup_signature_mutation'::regproc",
    )[0]
    assert fila["definer"] is False and "SECURITY DEFINER" not in fila["def"]
    assert "SET search_path TO 'pg_catalog'" in fila["def"]


def _funcion_existe(url: str) -> bool:
    return bool(
        consultar(
            url,
            "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'crypto' AND p.proname = $1",
            FUNCION,
        )
    )


def test_downgrade_quita_tabla_triggers_y_funcion_y_el_ciclo_vuelve(
    alembic_config: Config, base: str
) -> None:
    assert existe(base, TABLA) and _funcion_existe(base)
    try:
        command.downgrade(alembic_config, PADRE)
        assert not existe(base, TABLA)
        assert not _funcion_existe(base)
        assert (
            consultar(
                base, "SELECT tgname FROM pg_trigger WHERE tgname = ANY($1::text[])", list(TRIGGERS)
            )
            == []
        )
        # lo anterior (las firmas de la cadena) no se toca
        assert existe(base, "audit.signatures")
    finally:
        command.upgrade(alembic_config, "head")
    assert existe(base, TABLA) and _funcion_existe(base)
