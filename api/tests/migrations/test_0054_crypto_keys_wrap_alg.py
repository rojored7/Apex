# ruff: noqa: S608
"""`0054_crypto_keys_wrap_alg` (S10-K1, US-198; S10-D49, S10-D58). # Rojo K1

Padre `0053_crypto_backup_signatures`. Añade a `crypto.crypto_keys`:
- `wrap_algorithm text` (nula hasta `0055`): cómo se envolvió el material (`A256GCMKW`,
  `transit-aes256-gcm96`, `ML-KEM-768` o `reference`), con el CHECK `ck_crypto_keys_wrap_algorithm`
  del vocabulario;
- `wrap_key_id uuid` (nula; sin llave foránea hasta `0056`).
Llena las filas existentes DENTRO de la migración (S10-D6): `sign` -> `reference`, `local` ->
`A256GCMKW`, `openbao` -> `transit-aes256-gcm96`, sin tocar `wrapped_material` ni `updated_at`.
Tras el `UPDATE` dispara los eventos diferidos del trigger de cierre
(`SET CONSTRAINTS crypto.crypto_keys_guard_cierre IMMEDIATE`): sin eso el `ALTER TABLE` siguiente
da SQLSTATE 55006 (sonda W0-5). Reemplaza `crypto.guard_keys_update()` por el cuerpo de `0025` más
dos reglas: `wrap_algorithm` y `wrap_key_id` solo cambian junto con `wrapped_material`, y el api no
las cambia nunca. `downgrade`: aborta si hay filas `ML-KEM-768`, restaura el cuerpo de `0025` y
quita las columnas.
"""

from __future__ import annotations

import asyncio
import importlib.util
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.factories.triggers import disable_user_sql, rearm_always_sql
from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    SYSTEM_USER_ID,
    columnas,
    consultar,
    resultados,
)

REVISION = "0054_crypto_keys_wrap_alg"
PADRE = "0053_crypto_backup_signatures"
HIJA = "0055_crypto_keys_wrap_alg_nn"
VERSIONES = Path(__file__).resolve().parents[2] / "migrations" / "versions"
MIGRACION_0025 = VERSIONES / "0025_s6_hardening.py"
CLASE = "test.cero_cincuenta_y_cuatro"
TABLA = "crypto.crypto_keys"
VOCABULARIO = ("A256GCMKW", "transit-aes256-gcm96", "ML-KEM-768", "reference")

INSERT_BASE = (
    "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, provider, "
    "version, state, wrapped_material{extra_cols}) VALUES ('{id}', '{system}', '{purpose}', "
    "'{clase}', '{algoritmo}', '{provider}', {version}, 'active', {material}{extra_vals})"
)


def _insert(
    purpose: str = "encrypt",
    provider: str = "local",
    clase: str = CLASE,
    version: int = 1,
    wrap_algorithm: str | None = None,
    publica: str | None = None,
) -> str:
    algoritmo = {"encrypt": "A256GCM", "index": "HMAC-SHA256", "sign": "Ed25519"}[purpose]
    extra_cols, extra_vals = "", ""
    if wrap_algorithm is not None:
        extra_cols += ", wrap_algorithm"
        extra_vals += f", '{wrap_algorithm}'"
    if publica is not None:
        extra_cols += ", public_key"
        extra_vals += f", '{publica}'"
    # `0056`: la forma del material sigue al algoritmo (apxw1 / vault:v / cualquiera en `sign`).
    transit = provider == "openbao" or wrap_algorithm == "transit-aes256-gcm96"
    material = "'vault:v1:x'" if transit and purpose != "sign" else "'\\x6170787731'"
    return INSERT_BASE.format(
        material=material,
        extra_cols=extra_cols,
        id=uuid4(),
        system=SYSTEM_USER_ID,
        purpose=purpose,
        clase=clase,
        algoritmo=algoritmo,
        provider=provider,
        version=version,
        extra_vals=extra_vals,
    )


def _ejecutar(url: str, *sentencias: str) -> None:
    async def correr() -> None:
        conexion = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
        try:
            for sql in sentencias:
                await conexion.execute(sql)
        finally:
            await conexion.close()

    asyncio.run(correr())


def _pasos(*sentencias: str) -> list[tuple[str, list[object]]]:
    return [(sql, []) for sql in sentencias]


def _limpiar(url: str) -> None:
    _ejecutar(
        url,
        disable_user_sql(TABLA),
        f"DELETE FROM crypto.crypto_keys WHERE data_class LIKE '{CLASE}%'",
        rearm_always_sql(TABLA),
    )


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
    _revision_existe(alembic_config)
    try:
        yield migrated_database
    finally:
        _limpiar(migrated_database)


def _cuerpo_0025() -> str:
    spec = importlib.util.spec_from_file_location("m0025", MIGRACION_0025)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    sql: str = modulo.KEYS_0025_SQL
    return sql[sql.index("$$") + 2 : sql.rindex("$$")].strip()


def _prosrc(url: str) -> str:
    (fila,) = consultar(
        url,
        "SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'crypto' AND p.proname = 'guard_keys_update'",
    )
    return str(fila["prosrc"]).strip()


def _version(url: str) -> str:
    return str(consultar(url, "SELECT version_num FROM alembic_version")[0]["version_num"])


def test_la_revision_cuelga_de_0053_y_esta_en_la_cadena_hasta_head(alembic_config: Config) -> None:
    _revision_existe(alembic_config)
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_columnas_nuevas_y_tipos(base: str) -> None:
    cols = columnas(base, TABLA)
    assert cols["wrap_algorithm"][0] == "text"
    assert cols["wrap_key_id"] == ("uuid", "YES")


def test_el_vocabulario_lo_fija_un_check_con_su_nombre(base: str) -> None:
    (fila,) = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conrelid = 'crypto.crypto_keys'::regclass "
        "AND conname = 'ck_crypto_keys_wrap_algorithm'",
    )
    for valor in VOCABULARIO:
        assert f"'{valor}'" in fila["def"]


def test_el_vocabulario_acepta_los_valores_y_rechaza_otros(base: str) -> None:
    """`ML-KEM-768` también está en el vocabulario, pero con `0056` solo entra con su `kem`
    (forma y `wrap_key_id`): lo cubre `test_0056_crypto_keys_purpose_kem.py`."""
    validos = [
        _pasos(_insert(wrap_algorithm="A256GCMKW", clase=f"{CLASE}_a")),
        _pasos(_insert(provider="openbao", wrap_algorithm="transit-aes256-gcm96", clase=CLASE)),
        _pasos(_insert("sign", wrap_algorithm="reference", clase=f"{CLASE}_d", publica="pk")),
    ]
    assert [estado for estado, _ in resultados(base, validos)] == [""] * 3
    estado, constraint = resultados(base, [_pasos(_insert(wrap_algorithm="otra"))])[0]
    assert (estado, constraint) == (CHECK_VIOLATION, "ck_crypto_keys_wrap_algorithm")


def test_wrap_algorithm_sin_material_falla_y_con_material_pasa(base: str) -> None:
    fila = _insert(wrap_algorithm="A256GCMKW")
    solo_algoritmo = "UPDATE crypto.crypto_keys SET wrap_algorithm = 'transit-aes256-gcm96'"
    solo_llave = "UPDATE crypto.crypto_keys SET wrap_key_id = gen_random_uuid()"
    con_material = (
        "UPDATE crypto.crypto_keys SET provider = 'openbao', wrapped_material = 'vault:v1:x', "
        "wrap_algorithm = 'transit-aes256-gcm96'"
    )
    esperado = f"WHERE data_class = '{CLASE}'"
    r = resultados(
        base,
        [
            _pasos(fila, solo_algoritmo + " " + esperado),
            _pasos(fila, solo_llave + " " + esperado),
            _pasos(fila, con_material + " " + esperado),
        ],
    )
    assert [estado for estado, _ in r] == [CHECK_VIOLATION, CHECK_VIOLATION, ""]


def test_el_mensaje_de_la_guarda_nombra_la_regla(base: str) -> None:
    async def correr() -> str:
        url = base.replace("postgresql+asyncpg://", "postgresql://", 1)
        conexion = await asyncpg.connect(url)
        tx = conexion.transaction()
        await tx.start()
        try:
            await conexion.execute(_insert(wrap_algorithm="A256GCMKW"))
            await conexion.execute(
                "UPDATE crypto.crypto_keys SET wrap_algorithm = 'transit-aes256-gcm96' "
                f"WHERE data_class = '{CLASE}'"
            )
        except asyncpg.PostgresError as error:
            return str(error)
        finally:
            await tx.rollback()
            await conexion.close()
        return ""

    mensaje = asyncio.run(correr())
    assert "wrap_algorithm" in mensaje and "wrapped_material" in mensaje, mensaje


def test_la_guarda_conserva_las_reglas_de_0025_y_los_triggers_siguen_always(base: str) -> None:
    cuerpo = _prosrc(base)
    assert cuerpo != _cuerpo_0025()
    assert "public_key no nula es inmutable" in cuerpo
    assert cuerpo.startswith(_cuerpo_0025()[:200])
    filas = consultar(
        base,
        "SELECT t.tgname, t.tgenabled::text AS estado FROM pg_trigger t "
        "WHERE t.tgname IN ('crypto_keys_guard', 'crypto_keys_guard_cierre')",
    )
    assert len(filas) == 2 and {f["estado"] for f in filas} == {"A"}


# Llenado dentro de la migración (S10-D6) ---


def _sembrar_previas(url: str) -> dict[str, str]:
    """Tres filas en el esquema de `0053` (sin la columna): `local`, `openbao` y `sign`."""
    ids = {
        "local": str(uuid4()),
        "openbao": str(uuid4()),
        "sign": str(uuid4()),
    }
    sql = (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, provider, "
        "version, state, wrapped_material, public_key) VALUES "
        f"('{ids['local']}', '{SYSTEM_USER_ID}', 'encrypt', '{CLASE}_l', 'A256GCM', 'local', 1, "
        "'active', '\\x6170787731aa', NULL), "
        f"('{ids['openbao']}', '{SYSTEM_USER_ID}', 'index', '{CLASE}_o', 'HMAC-SHA256', 'openbao', "
        "1, 'decrypt_only', '\\x7661756c743a76313a6262', NULL), "
        f"('{ids['sign']}', '{SYSTEM_USER_ID}', 'sign', '{CLASE}_s', 'Ed25519', 'local', 1, "
        "'active', '\\x6c6f63616c3a7369676e2d65643235353139', 'cGs=')"
    )
    _ejecutar(url, sql)
    return ids


def test_upgrade_desde_el_padre_llena_las_filas_sin_tocar_material_ni_updated_at(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        ids = _sembrar_previas(base)
        antes = {
            str(f["id"]): (bytes(f["wrapped_material"]), f["updated_at"])
            for f in consultar(
                base, "SELECT id, wrapped_material, updated_at FROM crypto.crypto_keys"
            )
        }
        command.upgrade(alembic_config, "head")  # sin 55006: el SET CONSTRAINTS dispara lo diferido
        filas = {
            str(f["id"]): f
            for f in consultar(
                base,
                "SELECT id, wrap_algorithm, wrap_key_id, wrapped_material, updated_at "
                "FROM crypto.crypto_keys",
            )
        }
        assert filas[ids["local"]]["wrap_algorithm"] == "A256GCMKW"
        assert filas[ids["openbao"]]["wrap_algorithm"] == "transit-aes256-gcm96"
        assert filas[ids["sign"]]["wrap_algorithm"] == "reference"
        for id_, fila in filas.items():
            assert fila["wrap_key_id"] is None
            assert (bytes(fila["wrapped_material"]), fila["updated_at"]) == antes[id_]
        assert all(f["wrap_algorithm"] for f in filas.values())
    finally:
        command.upgrade(alembic_config, "head")


def test_el_set_constraints_deja_el_trigger_de_cierre_diferido_al_terminar(base: str) -> None:
    (fila,) = consultar(
        base,
        "SELECT c.condeferrable, c.condeferred FROM pg_constraint c "
        "WHERE c.conname = 'crypto_keys_guard_cierre' "
        "AND c.conrelid = 'crypto.crypto_keys'::regclass",
    )
    assert fila["condeferrable"] is True and fila["condeferred"] is True


# Downgrade ---


def test_downgrade_aborta_con_filas_ml_kem_y_no_cambia_nada(
    alembic_config: Config, base: str
) -> None:
    """Con `0056` en el head una fila `ML-KEM-768` exige su `kem`; el aborto de `0054` se prueba
    bajando antes a `0055` (sin la forma ni la FK), donde esa fila puede existir sola."""
    try:
        command.downgrade(alembic_config, HIJA)
        antes = _version(base)
        _ejecutar(base, _insert(wrap_algorithm="ML-KEM-768"))
        with pytest.raises(Exception) as excepcion:
            command.downgrade(alembic_config, PADRE)
        mensaje = str(excepcion.value)
        assert "ML-KEM-768" in mensaje and "1" in mensaje, mensaje
        assert _version(base) == antes  # transaccional: nada quedó a medias
        assert "wrap_algorithm" in columnas(base, TABLA)
    finally:
        _limpiar(base)
        command.upgrade(alembic_config, "head")


def test_downgrade_restaura_el_cuerpo_de_0025_y_quita_las_columnas_y_el_ciclo_vuelve(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        cols = columnas(base, TABLA)
        assert "wrap_algorithm" not in cols and "wrap_key_id" not in cols
        assert _prosrc(base) == _cuerpo_0025()
        assert not consultar(
            base, "SELECT 1 FROM pg_constraint WHERE conname = 'ck_crypto_keys_wrap_algorithm'"
        )
    finally:
        command.upgrade(alembic_config, "head")
    assert "wrap_algorithm" in columnas(base, TABLA)
    assert _prosrc(base) != _cuerpo_0025()


def test_la_hija_cuelga_de_esta_revision(alembic_config: Config) -> None:
    scripts = ScriptDirectory.from_config(alembic_config)
    try:
        hija = scripts.get_revision(HIJA)
    except Exception as error:
        pytest.fail(f"no existe la revisión {HIJA}: {type(error).__name__}")
    assert hija is not None and hija.down_revision == REVISION
