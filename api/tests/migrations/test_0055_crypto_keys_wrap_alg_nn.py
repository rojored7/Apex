# ruff: noqa: S608, E501
"""`0055_crypto_keys_wrap_alg_nn` (S10-K1, US-198; S10-D58). # Rojo K1

Padre `0054_crypto_keys_wrap_alg`. Aborta nombrando el conteo si queda alguna fila con
`wrap_algorithm` nulo; vuelve la columna `NOT NULL`; crea `crypto.fill_wrap_algorithm()` y el
trigger `crypto_keys_fill_wrap` (`BEFORE INSERT`, `ENABLE ALWAYS`): un `INSERT` que no conoce la
columna (imagen anterior, `ORM` sin asignar) sigue valiendo y la llena con la regla de `0054`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.factories.triggers import disable_user_sql, rearm_always_sql
from tests.migrations._apoyo_notificaciones import (
    NOT_NULL_VIOLATION,
    SYSTEM_USER_ID,
    columnas,
    consultar,
    resultados,
)

REVISION = "0055_crypto_keys_wrap_alg_nn"
PADRE = "0054_crypto_keys_wrap_alg"
CLASE = "test.cero_cincuenta_y_cinco"
TABLA = "crypto.crypto_keys"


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


def _limpiar(url: str) -> None:
    _ejecutar(
        url,
        disable_user_sql(TABLA),
        f"DELETE FROM crypto.crypto_keys WHERE data_class LIKE '{CLASE}%'",
        rearm_always_sql(TABLA),
    )


def _insert(
    purpose: str, provider: str, clase: str, extra: str = "", material: str | None = None
) -> str:
    algoritmo = {"encrypt": "A256GCM", "index": "HMAC-SHA256", "sign": "Ed25519"}[purpose]
    # `0056`: la forma del material sigue al algoritmo que el trigger llena (proveedor)
    material = material or ("'vault:v1:x'" if provider == "openbao" else "'\\x6170787731'")
    publica_col, publica_val = (", public_key", ", 'cGs='") if purpose == "sign" else ("", "")
    return (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, provider, "
        f"version, state, wrapped_material{publica_col}{extra}) VALUES ('{uuid4()}', "
        f"'{SYSTEM_USER_ID}', '{purpose}', '{clase}', '{algoritmo}', '{provider}', 1, 'active', "
        f"{material}{publica_val}%s)"
    )


def _revision(alembic_config: Config) -> None:
    scripts = ScriptDirectory.from_config(alembic_config)
    try:
        revision = scripts.get_revision(REVISION)
    except Exception as error:
        pytest.fail(f"no existe la revisión {REVISION}: {type(error).__name__}")
    assert revision is not None and revision.down_revision == PADRE


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    _revision(alembic_config)
    try:
        yield migrated_database
    finally:
        _limpiar(migrated_database)


async def _devolver(url: str, sql: str) -> str:
    conexion = await asyncpg.connect(_dsn(url))
    tx = conexion.transaction()
    await tx.start()
    try:
        return str(await conexion.fetchval(sql))
    finally:
        await tx.rollback()
        await conexion.close()


@pytest.mark.parametrize(
    ("purpose", "provider", "esperado"),
    [
        ("encrypt", "local", "A256GCMKW"),
        ("index", "openbao", "transit-aes256-gcm96"),
        ("sign", "local", "reference"),
        ("sign", "openbao", "reference"),
    ],
)
def test_un_insert_sin_la_columna_la_recibe_llenada(
    base: str, purpose: str, provider: str, esperado: str
) -> None:
    sql = (_insert(purpose, provider, CLASE) % "") + " RETURNING wrap_algorithm"
    assert asyncio.run(_devolver(base, sql)) == esperado


def test_un_valor_explicito_se_respeta(base: str) -> None:
    material = "'\\x6170787731'"
    sql = (
        _insert("encrypt", "openbao", CLASE, extra=", wrap_algorithm", material=material)
        % ", 'A256GCMKW'"
    ) + " RETURNING wrap_algorithm"
    assert asyncio.run(_devolver(base, sql)) == "A256GCMKW"  # el relleno daría `transit-...`


def test_la_columna_es_not_null_y_un_update_a_nulo_falla(base: str) -> None:
    assert columnas(base, TABLA)["wrap_algorithm"] == ("text", "NO")
    estado, _ = resultados(
        base,
        [
            [
                (_insert("encrypt", "local", CLASE) % "", []),
                (
                    f"UPDATE crypto.crypto_keys SET wrap_algorithm = NULL, wrapped_material = '\x02' WHERE data_class = '{CLASE}'",
                    [],
                ),
            ]
        ],
    )[0]
    assert estado == NOT_NULL_VIOLATION


def test_el_trigger_de_relleno_es_before_insert_y_always(base: str) -> None:
    (fila,) = consultar(
        base,
        "SELECT t.tgenabled::text AS estado, pg_get_triggerdef(t.oid) AS def, p.prosecdef AS definer "
        "FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
        "WHERE t.tgrelid = 'crypto.crypto_keys'::regclass AND t.tgname = 'crypto_keys_fill_wrap'",
    )
    assert fila["estado"] == "A"
    assert "BEFORE INSERT" in fila["def"] and "FOR EACH ROW" in fila["def"]
    assert "crypto.fill_wrap_algorithm()" in fila["def"]
    assert fila["definer"] is False


def test_el_orm_no_necesita_la_columna_en_su_insert(base: str) -> None:
    """Pregunta 3 del plan: el `INSERT` del ORM la omite y el trigger la llena."""
    from app.core.crypto.models import CryptoKey

    columna = CryptoKey.__table__.c.wrap_algorithm
    assert columna.nullable is False
    assert columna.server_default is not None


def test_aborta_con_nulos_nombrando_el_conteo_y_no_deja_nada_a_medias(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        _ejecutar(base, _insert("encrypt", "local", CLASE) % "")
        with pytest.raises(Exception) as excepcion:
            command.upgrade(alembic_config, "head")
        mensaje = str(excepcion.value)
        assert "wrap_algorithm" in mensaje and "1" in mensaje, mensaje
        version = consultar(base, "SELECT version_num FROM alembic_version")[0]["version_num"]
        assert version == PADRE
        assert columnas(base, TABLA)["wrap_algorithm"][1] == "YES"
    finally:
        _limpiar(base)
        command.upgrade(alembic_config, "head")


def test_downgrade_quita_trigger_y_funcion_y_la_columna_vuelve_a_ser_nula(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        assert not consultar(
            base, "SELECT 1 FROM pg_trigger WHERE tgname = 'crypto_keys_fill_wrap'"
        )
        assert not consultar(base, "SELECT 1 FROM pg_proc WHERE proname = 'fill_wrap_algorithm'")
        assert columnas(base, TABLA)["wrap_algorithm"][1] == "YES"
    finally:
        command.upgrade(alembic_config, "head")
    assert columnas(base, TABLA)["wrap_algorithm"][1] == "NO"
