# ruff: noqa: S608
"""`0056_crypto_keys_purpose_kem` (S10-K2, US-198; S10-D49, S10-D50, S10-D52; H-1, L-10). # Rojo K2

Padre `0055_crypto_keys_wrap_alg_nn`. Sobre `crypto.crypto_keys`:
- el propósito `kem` (fila de la semilla ML-KEM-768 de la clase `key.wrap`) y el algoritmo
  `ML-KEM-768` entran a los CHECK `purpose`, `algorithm` y `purpose_algorithm`; `public_key` es
  obligatoria para `sign` y `kem` (`ck_crypto_keys_sign_iff_public_key`) y mide 1.580 caracteres
  (1.184 bytes en base64) en la `kem`;
- `ck_crypto_keys_wrap_shape` ata `wrap_algorithm` a la forma del material (L-10): `A256GCMKW`
  empieza por `apxw1`, `transit-aes256-gcm96` por `vault:v`, `ML-KEM-768` mide 1.173 bytes, empieza
  por `apxk1` y exige `wrap_key_id`, `reference` solo vale para `sign`;
- llave foránea `wrap_key_id` -> `crypto_keys(id)` y un trigger de referencia (la fila apuntada debe
  ser una `kem` no retirada);
- la guarda impide pasar una `kem` a `retired` mientras tenga DEK dependientes no retiradas;
- `downgrade`: aborta si hay filas `kem`, restaura la guarda de `0054` y quita todo lo anterior.
"""

from __future__ import annotations

import asyncio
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
    consultar,
    resultados,
)

REVISION = "0056_crypto_keys_purpose_kem"
PADRE = "0055_crypto_keys_wrap_alg_nn"
VERSIONES = Path(__file__).resolve().parents[2] / "migrations" / "versions"
CLASE = "test.cero_cincuenta_y_seis"
TABLA = "crypto.crypto_keys"
APXW1 = "convert_to('apxw1' || repeat('a', 40), 'UTF8')"
VAULT = "convert_to('vault:v1:' || repeat('b', 40), 'UTF8')"
APXK1 = "(convert_to('apxk1', 'UTF8') || decode(repeat('00', 1168), 'hex'))"
APXK1_CORTA = "(convert_to('apxk1', 'UTF8') || decode(repeat('00', 1167), 'hex'))"
APXK2 = "(convert_to('apxk2', 'UTF8') || decode(repeat('00', 1168), 'hex'))"
PUBLICA = "repeat('A', 1580)"
KEM_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee1"
DEK_ID = "bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeee2"


def _insert(
    *,
    id_: str | None = None,
    purpose: str = "encrypt",
    provider: str = "local",
    clase: str | None = None,
    version: int = 1,
    state: str = "active",
    material: str = APXW1,
    wrap_algorithm: str | None = "A256GCMKW",
    wrap_key_id: str | None = None,
    publica: str | None = None,
    algoritmo: str | None = None,
) -> str:
    algoritmo = (
        algoritmo
        or {
            "encrypt": "A256GCM",
            "index": "HMAC-SHA256",
            "sign": "Ed25519",
            "kem": "ML-KEM-768",
        }[purpose]
    )
    columnas = [
        "id", "created_by", "purpose", "data_class", "algorithm", "provider", "version", "state",
        "wrapped_material",
    ]  # fmt: skip
    valores = [
        f"'{id_ or uuid4()}'", f"'{SYSTEM_USER_ID}'", f"'{purpose}'",
        f"'{clase or CLASE + '_' + purpose}'", f"'{algoritmo}'", f"'{provider}'", str(version),
        f"'{state}'", material,
    ]  # fmt: skip
    if wrap_algorithm is not None:
        columnas.append("wrap_algorithm")
        valores.append(f"'{wrap_algorithm}'")
    if wrap_key_id is not None:
        columnas.append("wrap_key_id")
        valores.append(f"'{wrap_key_id}'")
    if publica is not None:
        columnas.append("public_key")
        valores.append(publica)
    return f"INSERT INTO {TABLA} ({', '.join(columnas)}) VALUES ({', '.join(valores)})"


def _kem(id_: str = KEM_ID, **cambios: object) -> str:
    base: dict[str, object] = {
        "id_": id_,
        "purpose": "kem",
        "publica": PUBLICA,
        "clase": "key.wrap",
    }
    return _insert(**(base | cambios))  # type: ignore[arg-type]


def _dek_kem(id_: str = DEK_ID, **cambios: object) -> str:
    base: dict[str, object] = {
        "id_": id_,
        "material": APXK1,
        "wrap_algorithm": "ML-KEM-768",
        "wrap_key_id": KEM_ID,
        "clase": CLASE,
    }
    return _insert(**(base | cambios))  # type: ignore[arg-type]


def _pasos(*sentencias: str) -> list[tuple[str, list[object]]]:
    return [(sql, []) for sql in sentencias]


def _ejecutar(url: str, *sentencias: str) -> None:
    async def correr() -> None:
        conexion = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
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
        f"DELETE FROM {TABLA} WHERE data_class LIKE '{CLASE}%' OR data_class = 'key.wrap'",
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


def _mensaje(url: str, *sentencias: str) -> str:
    """Mensaje del primer error de la secuencia (todo se revierte)."""

    async def correr() -> str:
        conexion = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
        tx = conexion.transaction()
        await tx.start()
        try:
            for sql in sentencias:
                await conexion.execute(sql)
        except asyncpg.PostgresError as error:
            return str(error)
        finally:
            await tx.rollback()
            await conexion.close()
        return ""

    return asyncio.run(correr())


def _estado(url: str, *sentencias: str) -> tuple[str, str | None]:
    return resultados(url, [_pasos(*sentencias)])[0]


def _prosrc(url: str) -> str:
    (fila,) = consultar(
        url,
        "SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'crypto' AND p.proname = 'guard_keys_update'",
    )
    return str(fila["prosrc"]).strip()


def _def_check(url: str, nombre: str) -> str:
    filas = consultar(
        url,
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conrelid = 'crypto.crypto_keys'::regclass AND conname = $1",
        nombre,
    )
    assert filas, f"falta {nombre}"
    return str(filas[0]["def"])


# Cadena y forma ---


def test_la_revision_cuelga_de_0055_y_esta_en_la_cadena_hasta_head(alembic_config: Config) -> None:
    _revision_existe(alembic_config)
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_los_check_de_proposito_y_algoritmo_admiten_la_kem(base: str) -> None:
    assert "'kem'" in _def_check(base, "ck_crypto_keys_purpose")
    assert "'ML-KEM-768'" in _def_check(base, "ck_crypto_keys_algorithm")
    assert "kem" in _def_check(base, "ck_crypto_keys_purpose_algorithm")
    assert "kem" in _def_check(base, "ck_crypto_keys_sign_iff_public_key")
    assert "wrap_key_id" in _def_check(base, "ck_crypto_keys_wrap_shape")


def test_la_fila_kem_valida_entra_y_las_malformadas_no(base: str) -> None:
    validas = _estado(base, _kem())
    assert validas == ("", None)
    r = resultados(
        base,
        [
            _pasos(_kem(publica=None)),  # sin pública
            _pasos(_kem(publica="repeat('A', 1579)")),  # pública corta
            _pasos(_kem(algoritmo="A256GCM")),  # algoritmo que no es de la kem
            _pasos(_kem(wrap_algorithm="ML-KEM-768", material=APXK1)),  # la semilla va con la KEK
            _pasos(_kem(wrap_algorithm="reference")),
            _pasos(_kem(material="convert_to('sin-prefijo', 'UTF8')")),
        ],
    )
    assert [e for e, _ in r] == [CHECK_VIOLATION] * 6


def test_forma_de_las_envolturas_clasicas_y_de_referencia(base: str) -> None:
    validas = resultados(
        base,
        [
            _pasos(_insert(clase=f"{CLASE}_a")),
            _pasos(
                _insert(
                    provider="openbao",
                    material=VAULT,
                    wrap_algorithm="transit-aes256-gcm96",
                    clase=f"{CLASE}_b",
                )
            ),
            _pasos(
                _insert(
                    purpose="sign",
                    material="convert_to('local:sign-ed25519', 'UTF8')",
                    wrap_algorithm="reference",
                    publica="'cGs='",
                    clase=f"{CLASE}_c",
                )
            ),
        ],
    )
    assert [e for e, _ in validas] == [""] * 3
    r = resultados(
        base,
        [
            _pasos(_insert(material="convert_to('x', 'UTF8')")),  # L-10: material sin prefijo
            _pasos(_insert(material=VAULT)),  # A256GCMKW con prefijo de Transit
            _pasos(_insert(material=APXW1, wrap_algorithm="transit-aes256-gcm96")),
            _pasos(_kem(), _insert(wrap_key_id=KEM_ID)),  # clásica con wrap_key_id
            _pasos(_insert(wrap_algorithm="reference")),  # `reference` solo para `sign`
            _pasos(_insert(purpose="sign", publica="'cGs='", clase=f"{CLASE}_d")),
        ],
    )
    assert [(e, c) for e, c in r] == [(CHECK_VIOLATION, "ck_crypto_keys_wrap_shape")] * 6


def test_forma_de_la_envoltura_ml_kem(base: str) -> None:
    previo = _kem()
    ok = _estado(base, previo, _dek_kem())
    assert ok == ("", None)
    r = resultados(
        base,
        [
            _pasos(previo, _dek_kem(material=APXK1_CORTA)),  # 1.172 bytes
            _pasos(previo, _dek_kem(material=APXK2)),  # otro prefijo
            _pasos(previo, _dek_kem(wrap_key_id=None)),  # sin la kem
            _pasos(previo, _dek_kem(material=APXW1)),  # prefijo clásico con algoritmo ML-KEM
        ],
    )
    assert [(e, c) for e, c in r] == [(CHECK_VIOLATION, "ck_crypto_keys_wrap_shape")] * 4


def test_la_llave_foranea_apunta_a_crypto_keys_y_el_trigger_corta_antes_una_inexistente(
    base: str,
) -> None:
    (fila,) = consultar(
        base,
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conname = 'fk_crypto_keys_wrap_key_id_crypto_keys'",
    )
    assert "FOREIGN KEY (wrap_key_id) REFERENCES crypto.crypto_keys(id)" in fila["def"]
    inexistente = _dek_kem(wrap_key_id="99999999-9999-4999-8999-999999999999")
    assert _estado(base, inexistente)[0] == CHECK_VIOLATION  # el trigger de referencia va primero


def test_el_trigger_de_referencia_exige_una_kem_no_retirada(base: str) -> None:
    otra = "cccccccc-bbbb-4ccc-8ddd-eeeeeeeeeee3"
    apunta_a_dek = _dek_kem(wrap_key_id=otra)
    r = resultados(
        base,
        [
            _pasos(_insert(id_=otra, clase=f"{CLASE}_z"), apunta_a_dek),  # no es una kem
            _pasos(_kem(state="retired"), _dek_kem()),  # kem retirada
        ],
    )
    assert [e for e, _ in r] == [CHECK_VIOLATION] * 2
    assert "kem" in _mensaje(base, _insert(id_=otra, clase=f"{CLASE}_z"), apunta_a_dek)


def test_una_kem_con_dependientes_no_pasa_a_retired(base: str) -> None:
    retirar = f"UPDATE {TABLA} SET state = 'retired' WHERE id = '{KEM_ID}'"
    retirar_dek = f"UPDATE {TABLA} SET state = 'retired' WHERE id = '{DEK_ID}'"
    r = resultados(
        base,
        [
            _pasos(_kem(), _dek_kem(), retirar),
            _pasos(_kem(), _dek_kem(), retirar_dek, retirar),  # sin dependientes vivos: pasa
            _pasos(_kem(), retirar),  # sin dependientes: pasa
        ],
    )
    assert [e for e, _ in r] == [CHECK_VIOLATION, "", ""]
    mensaje = _mensaje(base, _kem(), _dek_kem(), retirar)
    assert "kem" in mensaje and "dependiente" in mensaje, mensaje


def test_los_triggers_siguen_always_y_la_guarda_suma_la_regla_de_la_kem(base: str) -> None:
    cuerpo = _prosrc(base)
    assert "public_key no nula es inmutable" in cuerpo and "wrap_key_id" in cuerpo
    filas = consultar(
        base,
        "SELECT t.tgname, t.tgenabled::text AS estado FROM pg_trigger t "
        "WHERE t.tgrelid = 'crypto.crypto_keys'::regclass AND NOT t.tgisinternal",
    )
    nombres = {f["tgname"] for f in filas}
    esperados = {"crypto_keys_guard", "crypto_keys_guard_cierre", "crypto_keys_fill_wrap"}
    assert esperados | {"crypto_keys_check_wrap_ref"} <= nombres
    assert len(nombres) >= 5
    assert {f["estado"] for f in filas} == {"A"}


# Upgrade con datos y downgrade ---


def test_upgrade_aborta_nombrando_el_conteo_si_una_fila_no_cumple_la_forma(
    alembic_config: Config, base: str
) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        _ejecutar(base, _insert(material="convert_to('x', 'UTF8')", clase=f"{CLASE}_m"))
        with pytest.raises(Exception) as excepcion:
            command.upgrade(alembic_config, "head")
        assert "1" in str(excepcion.value) and "wrap_shape" in str(excepcion.value)
    finally:
        _limpiar(base)
        command.upgrade(alembic_config, "head")


def test_downgrade_aborta_con_filas_kem_y_no_cambia_nada(alembic_config: Config, base: str) -> None:
    antes = _prosrc(base)
    _ejecutar(base, _kem())
    with pytest.raises(Exception) as excepcion:
        command.downgrade(alembic_config, PADRE)
    assert "kem" in str(excepcion.value)
    assert _prosrc(base) == antes
    assert consultar(base, "SELECT version_num FROM alembic_version")[0]["version_num"] != PADRE


def test_downgrade_quita_checks_fk_y_trigger_y_el_ciclo_vuelve(
    alembic_config: Config, base: str
) -> None:
    cuerpo_nuevo = _prosrc(base)
    try:
        command.downgrade(alembic_config, PADRE)
        assert not consultar(
            base, "SELECT 1 FROM pg_constraint WHERE conname = 'ck_crypto_keys_wrap_shape'"
        )
        assert "'kem'" not in _def_check(base, "ck_crypto_keys_purpose")
        bajada = _prosrc(base)
        assert bajada != cuerpo_nuevo and "DEK dependientes" not in bajada
        assert "wrap_algorithm y wrap_key_id solo cambian" in bajada  # la guarda de 0054 queda
        assert not consultar(
            base, "SELECT 1 FROM pg_trigger WHERE tgname = 'crypto_keys_check_wrap_ref'"
        )
        assert not consultar(base, "SELECT 1 FROM pg_proc WHERE proname = 'check_wrap_ref'")
        assert not consultar(
            base, "SELECT 1 FROM pg_constraint WHERE conname = 'ck_crypto_keys_kem_public'"
        )
        assert not consultar(
            base,
            "SELECT 1 FROM pg_constraint WHERE conrelid = 'crypto.crypto_keys'::regclass "
            "AND contype = 'f'",
        )
    finally:
        command.upgrade(alembic_config, "head")
    assert _prosrc(base) == cuerpo_nuevo
