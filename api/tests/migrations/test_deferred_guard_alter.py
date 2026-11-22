"""Sonda S10-W0-5 (S10-C18, S10-D58): `ALTER TABLE` tras un `UPDATE` con eventos diferidos.

Fija el supuesto de `0052`/`0054` del Sprint 10: la guarda vigente de `crypto.crypto_keys` es la de
`0025` y su trigger de cierre, `crypto_keys_guard_cierre`, es el `CONSTRAINT TRIGGER ... DEFERRABLE
INITIALLY DEFERRED` de `0024`. Tras un `UPDATE` quedan eventos pendientes y PostgreSQL rechaza un
`ALTER TABLE` en la misma transaccion (55006); `SET CONSTRAINTS ... IMMEDIATE` los dispara y deja
pasar. Todo corre en una transaccion que se revierte; no toca el estado de `apex_test`.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from tests.migrations._apoyo_notificaciones import consultar
from tests.migrations.test_db_grants import intentar

SYSTEM = "00000000-0000-0000-0000-000000000001"
PENDIENTES = "55006"  # object_in_use: cannot ALTER TABLE because it has pending trigger events
TRIGGER = "crypto.crypto_keys_guard_cierre"
ALTER = "ALTER TABLE crypto.crypto_keys ADD COLUMN sonda_w05 text"
MATERIAL = "'\\x6170787731'"


@pytest.fixture
def dsn(migrated_database: str) -> str:
    return migrated_database.replace("postgresql+asyncpg://", "postgresql://", 1)


def _fila(
    purpose: str, provider: str, clase: str, algoritmo: str, publica: str | None = None
) -> str:
    public = "NULL" if publica is None else f"'{publica}'"
    material = MATERIAL if provider == "local" else "'vault:v1:sonda'"  # forma de `0056`
    return (
        "INSERT INTO crypto.crypto_keys (id, created_by, purpose, data_class, algorithm, "  # noqa: S608 - valores fijos de la prueba
        "provider, version, state, wrapped_material, public_key) VALUES "
        f"('{uuid4()}', '{SYSTEM}', '{purpose}', '{clase}', '{algoritmo}', '{provider}', "
        f"1, 'active', {material}, {public})"
    )


def _siembra() -> tuple[str, ...]:
    return (
        _fila("encrypt", "local", "prueba.sonda_local", "A256GCM"),
        _fila("encrypt", "openbao", "prueba.sonda_openbao", "A256GCM"),
        _fila("sign", "local", "prueba.sonda_sign", "Ed25519", "pk-sonda"),
    )


UPDATE = (
    "UPDATE crypto.crypto_keys SET rotated_at = now() "
    "WHERE data_class IN ('prueba.sonda_local', 'prueba.sonda_openbao', 'prueba.sonda_sign')"
)


def test_el_trigger_de_cierre_es_diferido_y_la_guarda_es_la_vigente(dsn: str) -> None:
    filas = consultar(
        dsn,
        "SELECT c.condeferrable, c.condeferred, c.contype::text AS contype FROM pg_constraint c "
        "WHERE c.conname = 'crypto_keys_guard_cierre' "
        "AND c.conrelid = 'crypto.crypto_keys'::regclass",
    )
    assert len(filas) == 1
    assert (filas[0]["contype"], filas[0]["condeferrable"], filas[0]["condeferred"]) == (
        "t",
        True,
        True,
    )
    cuerpo = consultar(dsn, "SELECT pg_get_functiondef('crypto.guard_keys_update'::regproc) AS d")
    texto = cuerpo[0]["d"]
    assert "falta la llave nueva active de la clase" in texto  # pasada diferida de 0024
    assert "public_key" in texto  # regla (d) de 0025: public_key no nula es inmutable


def test_update_y_luego_alter_table_falla_con_eventos_diferidos_pendientes(dsn: str) -> None:
    error = intentar(dsn, *_siembra(), UPDATE, ALTER)

    assert error is not None
    assert error.sqlstate == PENDIENTES
    assert "pending trigger events" in str(error)


def test_set_constraints_immediate_dispara_los_eventos_y_deja_pasar_el_alter(dsn: str) -> None:
    error = intentar(dsn, *_siembra(), UPDATE, f"SET CONSTRAINTS {TRIGGER} IMMEDIATE", ALTER)

    assert error is None


def test_sin_update_previo_el_alter_pasa(dsn: str) -> None:
    assert intentar(dsn, *_siembra(), ALTER) is None


def test_el_alter_de_la_sonda_no_deja_rastro(dsn: str) -> None:
    intentar(dsn, *_siembra(), UPDATE, f"SET CONSTRAINTS {TRIGGER} IMMEDIATE", ALTER)

    columnas = consultar(
        dsn,
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'crypto' "
        "AND table_name = 'crypto_keys' AND column_name = 'sonda_w05'",
    )
    assert columnas == []
