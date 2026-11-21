"""La limpieza de `db_test` deja los triggers inmutables en `ENABLE ALWAYS` (S3-B1; E1, S3-D49).

`ALTER TABLE ... ENABLE TRIGGER USER` deja `tgenabled = 'O'` y pisa el `'A'` que pone la
migración: bajo `session_replication_role = replica` el trigger dejaría de correr y las pruebas de
réplica de `test_0008` pasarían o fallarían según el orden de la corrida. Por eso
`LIMPIAR_MEMBERSHIPS` (en `LIMPIEZA_DE_SESION` y en el `finally` de `dos_sesiones`) apaga, borra y
vuelve a encender cada trigger por nombre con `ENABLE ALWAYS`.

Se comprueba:
- el texto de `LIMPIAR_MEMBERSHIPS`: un `ENABLE ALWAYS TRIGGER <nombre>` por trigger, ningún
  `ENABLE TRIGGER USER`, dentro de la guarda `to_regclass`; va en `LIMPIEZA_DE_SESION` antes de
  `LIMPIAR_MEMBERS`;
- tras ejecutar **solo** `LIMPIAR_MEMBERSHIPS` (no toda `LIMPIEZA_DE_SESION`, que borraría las
  llaves del bus de la corrida) y tras la limpieza de `dos_sesiones`
  (`limpiar_tras_dos_sesiones`), los tres triggers de `memberships.memberships` y los dos de
  `memberships.membership_freezes` (S3-B2) siguen en `'A'`; las congelaciones se borran en un
  bloque propio con su guarda `to_regclass` y antes que las membresías (FK).
S3-B3 (E1) agrega `LIMPIAR_PAYMENTS` (antes que `LIMPIAR_MEMBERSHIPS` en las dos limpiezas): apaga,
borra y enciende `payments_forbid_mutation` y `payments_forbid_truncate` con `ENABLE ALWAYS`, cada
uno bajo su guarda en `pg_trigger` (escrita cuando los triggers aún no existían).
S3-B4 (E1): con `0011_payments_immutability` los dos triggers de `payments.payments` son
obligatorios: tras las dos limpiezas existen y siguen en `'A'`, igual que los cinco de
`memberships` (la lista es exacta).
S4A-B3 (S4A-D70): `LIMPIAR_VERIFICATIONS` va antes de borrar `audit.audit_log` en las dos limpiezas
y deja `verifications_forbid_mutation` y `verifications_forbid_truncate` en `'A'` (obligatorios con
`0013`).
"""

from __future__ import annotations

import inspect

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.audit import AuditEntry
from tests.conftest import (
    LIMPIAR_ATHLETES,
    LIMPIAR_BACKUP_SIGNATURES,
    LIMPIAR_MEMBERS,
    LIMPIAR_MEMBERSHIPS,
    LIMPIAR_PAYMENTS,
    LIMPIAR_SIGNATURES,
    LIMPIAR_VERIFICATIONS,
    LIMPIAR_WOD_RESULTS,
    LIMPIEZA_DE_SESION,
    TRIGGERS_DE_BACKUP_SIGNATURES,
    TRIGGERS_DE_BODY_METRICS,
    TRIGGERS_DE_CONGELACIONES,
    TRIGGERS_DE_MEMBERSHIPS,
    TRIGGERS_DE_PAGOS,
    TRIGGERS_DE_PERSONAL_RECORDS,
    TRIGGERS_DE_SIGNATURES,
    TRIGGERS_DE_VERIFICATIONS,
    limpiar_tras_dos_sesiones,
)
from tests.factories.triggers import (
    ALWAYS_TRIGGERS,
    AUDIT_LOG_TRIGGERS,
    CRYPTO_TRIGGERS,
    rearm_always_sql,
)

TRIGGERS_MEMBRESIAS = (
    "memberships_guard_identity",
    "memberships_forbid_delete",
    "memberships_forbid_truncate",
)
TRIGGERS_CONGELACIONES = (
    "membership_freezes_append_only",
    "membership_freezes_forbid_truncate",
)
TRIGGERS = TRIGGERS_MEMBRESIAS + TRIGGERS_CONGELACIONES
TRIGGERS_PAGOS = ("payments_forbid_mutation", "payments_forbid_truncate")
ESTADO = text(
    "SELECT tgname, tgenabled::text AS estado FROM pg_trigger "
    "WHERE NOT tgisinternal AND tgname = ANY(:nombres)"
)


async def _estados(engine: AsyncEngine, nombres: tuple[str, ...] = TRIGGERS) -> dict[str, str]:
    async with engine.connect() as conexion:
        filas = await conexion.execute(ESTADO, {"nombres": list(nombres)})
        return {fila.tgname: fila.estado for fila in filas}


async def _pagos_en_always(engine: AsyncEngine) -> None:
    """S3-B4: los dos de `payments.payments` existen y siguen en `'A'` (obligatorios)."""
    assert await _estados(engine, TRIGGERS_PAGOS) == dict.fromkeys(TRIGGERS_PAGOS, "A")


def test_la_limpieza_enciende_cada_trigger_con_enable_always() -> None:
    assert tuple(TRIGGERS_DE_MEMBERSHIPS) == TRIGGERS_MEMBRESIAS
    assert tuple(TRIGGERS_DE_CONGELACIONES) == TRIGGERS_CONGELACIONES
    assert "to_regclass('memberships.memberships')" in LIMPIAR_MEMBERSHIPS
    assert "to_regclass('memberships.membership_freezes')" in LIMPIAR_MEMBERSHIPS
    assert "DISABLE TRIGGER USER" in LIMPIAR_MEMBERSHIPS
    for nombre in TRIGGERS:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_MEMBERSHIPS, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_MEMBERSHIPS


def test_las_congelaciones_se_borran_antes_que_las_membresias() -> None:
    """La FK de `membership_freezes` a `memberships` exige borrar primero las congelaciones."""
    borrar_congelaciones = LIMPIAR_MEMBERSHIPS.index("DELETE FROM memberships.membership_freezes;")
    borrar_membresias = LIMPIAR_MEMBERSHIPS.index("DELETE FROM memberships.memberships;")
    assert borrar_congelaciones < borrar_membresias
    for nombre in TRIGGERS_CONGELACIONES:
        assert f"membership_freezes ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_MEMBERSHIPS


def test_la_limpieza_de_membresias_va_antes_que_la_de_socios() -> None:
    orden = list(LIMPIEZA_DE_SESION)
    assert orden.index(LIMPIAR_MEMBERSHIPS) < orden.index(LIMPIAR_MEMBERS)


def test_la_limpieza_de_pagos_enciende_sus_triggers_con_enable_always_sin_guarda() -> None:
    """S3-B3 (E1): `to_regclass` de la tabla; `ENABLE ALWAYS` por nombre y nunca `ENABLE TRIGGER
    USER`. PL7 de la revisión de Fase 4 del Sprint 3: sin la guarda en `pg_trigger` por trigger
    (`0011` ya existe): si una migración no instalara un trigger, la limpieza falla en lugar de
    esconderlo."""
    assert tuple(TRIGGERS_DE_PAGOS) == TRIGGERS_PAGOS
    assert "to_regclass('payments.payments')" in LIMPIAR_PAYMENTS
    assert "ALTER TABLE payments.payments DISABLE TRIGGER USER;" in LIMPIAR_PAYMENTS
    assert "DELETE FROM payments.payments;" in LIMPIAR_PAYMENTS
    for nombre in TRIGGERS_PAGOS:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_PAYMENTS, nombre
    assert "pg_trigger" not in LIMPIAR_PAYMENTS
    assert "ENABLE TRIGGER USER" not in LIMPIAR_PAYMENTS


def test_los_pagos_se_borran_antes_que_las_membresias_en_las_dos_limpiezas() -> None:
    orden = list(LIMPIEZA_DE_SESION)
    assert orden.index(LIMPIAR_PAYMENTS) < orden.index(LIMPIAR_MEMBERSHIPS)
    fuente = inspect.getsource(limpiar_tras_dos_sesiones)
    assert "text(LIMPIAR_PAYMENTS)" in fuente
    assert fuente.index("text(LIMPIAR_PAYMENTS)") < fuente.index("text(LIMPIAR_MEMBERSHIPS)")


async def test_tras_limpiar_pagos_y_membresias_los_triggers_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Solo `LIMPIAR_PAYMENTS` y `LIMPIAR_MEMBERSHIPS` (no toda `LIMPIEZA_DE_SESION`, que borraría
    las llaves del bus de la corrida); los siete triggers quedan en `'A'`."""
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_PAYMENTS))
        await conexion.execute(text(LIMPIAR_MEMBERSHIPS))
    assert await _estados(engine) == dict.fromkeys(TRIGGERS, "A")
    await _pagos_en_always(engine)


# S4A-B3 (S4A-D70) · `audit.verifications` ------------------------------------------------------

TRIGGERS_VERIFICACIONES = ("verifications_forbid_mutation", "verifications_forbid_truncate")


def test_la_limpieza_de_verificaciones_enciende_sus_triggers_con_enable_always() -> None:
    """`to_regclass` de la tabla; `ENABLE ALWAYS` por nombre bajo su guarda en `pg_trigger` (escrita
    cuando `0013` aún no existía); nunca `ENABLE TRIGGER USER`."""
    assert tuple(TRIGGERS_DE_VERIFICATIONS) == TRIGGERS_VERIFICACIONES
    assert "to_regclass('audit.verifications')" in LIMPIAR_VERIFICATIONS
    assert "ALTER TABLE audit.verifications DISABLE TRIGGER USER;" in LIMPIAR_VERIFICATIONS
    assert "DELETE FROM audit.verifications;" in LIMPIAR_VERIFICATIONS
    for nombre in TRIGGERS_VERIFICACIONES:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_VERIFICATIONS, nombre
        assert f"tgname = '{nombre}'" in LIMPIAR_VERIFICATIONS, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_VERIFICATIONS


def test_las_verificaciones_se_borran_antes_que_la_auditoria_en_las_dos_limpiezas() -> None:
    orden = list(LIMPIEZA_DE_SESION)
    assert orden.index(LIMPIAR_VERIFICATIONS) < orden.index(
        "ALTER TABLE audit.audit_log DISABLE TRIGGER USER"
    )
    fuente = inspect.getsource(limpiar_tras_dos_sesiones)
    assert "text(LIMPIAR_VERIFICATIONS)" in fuente
    assert fuente.index("text(LIMPIAR_VERIFICATIONS)") < fuente.index("DELETE FROM audit.audit_log")


async def test_tras_limpiar_verificaciones_sus_dos_triggers_existen_y_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Con `0013` los dos triggers de `audit.verifications` son obligatorios y quedan en `'A'`
    tras `LIMPIAR_VERIFICATIONS` y tras la limpieza de `dos_sesiones`."""
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_VERIFICATIONS))
    esperados = dict.fromkeys(TRIGGERS_VERIFICACIONES, "A")
    assert await _estados(engine, TRIGGERS_VERIFICACIONES) == esperados
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine, TRIGGERS_VERIFICACIONES) == esperados


@pytest.mark.usefixtures("migrated_database")
async def test_tras_la_limpieza_de_dos_sesiones_los_triggers_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine) == dict.fromkeys(TRIGGERS, "A")
    await _pagos_en_always(engine)


# S4B-W0-2 (S4B-D4, S4B-D6) · `audit.audit_log` y `crypto.*` -------------------------------------

TRIGGERS_DE_AUDIT_LOG = AUDIT_LOG_TRIGGERS
TRIGGERS_DE_CRYPTO = tuple(n for nombres in CRYPTO_TRIGGERS.values() for n in nombres)
LOS_DIEZ = tuple(n for nombres in ALWAYS_TRIGGERS.values() for n in nombres)


async def test_los_dos_triggers_de_audit_log_estan_en_always(engine: AsyncEngine) -> None:
    assert await _estados(engine, TRIGGERS_DE_AUDIT_LOG) == dict.fromkeys(
        TRIGGERS_DE_AUDIT_LOG, "A"
    )


async def test_los_seis_triggers_de_crypto_estan_en_always(engine: AsyncEngine) -> None:
    assert len(TRIGGERS_DE_CRYPTO) == 6
    assert await _estados(engine, TRIGGERS_DE_CRYPTO) == dict.fromkeys(TRIGGERS_DE_CRYPTO, "A")


@pytest.mark.parametrize("tabla", list(ALWAYS_TRIGGERS), ids=list(ALWAYS_TRIGGERS))
async def test_bajo_replica_el_truncate_sigue_rechazado(engine: AsyncEngine, tabla: str) -> None:
    """`TRUNCATE` no necesita filas: si el trigger no estuviera en `'A'`, `replica` lo saltaría."""
    async with engine.connect() as conexion:
        try:
            await conexion.execute(text("SET LOCAL session_replication_role = replica"))
            with pytest.raises(
                DBAPIError, match=r"append-only|nunca se borran|cannot truncate a table referenced"
            ):
                await conexion.execute(text(f"TRUNCATE {tabla}"))
        finally:
            await conexion.rollback()  # nunca confirma un TRUNCATE, aunque el trigger falte


def test_el_ayudante_de_rearmado_enciende_cada_trigger_por_nombre() -> None:
    for tabla, nombres in ALWAYS_TRIGGERS.items():
        sql = rearm_always_sql(tabla)
        assert "ENABLE TRIGGER USER" not in sql
        for nombre in nombres:
            assert f"ALTER TABLE {tabla} ENABLE ALWAYS TRIGGER {nombre};" in sql


async def test_tras_la_limpieza_de_sesion_los_diez_triggers_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Ejecuta `LIMPIEZA_DE_SESION` y la de `dos_sesiones`; después consulta `pg_trigger`."""
    async with engine.begin() as conexion:
        for sentencia in LIMPIEZA_DE_SESION:
            await conexion.execute(text(sentencia))
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine, LOS_DIEZ) == dict.fromkeys(LOS_DIEZ, "A")


# S6-A1 (S6-D7) · `audit.signatures` -------------------------------------------------------------

TRIGGERS_FIRMAS = ("signatures_forbid_mutation", "signatures_forbid_truncate")


def test_la_limpieza_de_firmas_enciende_sus_triggers_con_enable_always() -> None:
    assert tuple(TRIGGERS_DE_SIGNATURES) == TRIGGERS_FIRMAS
    assert "to_regclass('audit.signatures')" in LIMPIAR_SIGNATURES
    assert "ALTER TABLE audit.signatures DISABLE TRIGGER USER;" in LIMPIAR_SIGNATURES
    assert "DELETE FROM audit.signatures;" in LIMPIAR_SIGNATURES
    for nombre in TRIGGERS_FIRMAS:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_SIGNATURES, nombre
        assert f"tgname = '{nombre}'" in LIMPIAR_SIGNATURES, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_SIGNATURES


def test_las_firmas_se_borran_antes_que_la_auditoria_en_las_dos_limpiezas() -> None:
    orden = list(LIMPIEZA_DE_SESION)
    assert orden.index(LIMPIAR_SIGNATURES) < orden.index(
        "ALTER TABLE audit.audit_log DISABLE TRIGGER USER"
    )
    fuente = inspect.getsource(limpiar_tras_dos_sesiones)
    assert "text(LIMPIAR_SIGNATURES)" in fuente
    assert fuente.index("text(LIMPIAR_SIGNATURES)") < fuente.index("DELETE FROM audit.audit_log")


async def test_con_0021_los_dos_triggers_de_firmas_existen_y_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Obligatorios (no se saltan como la guarda de la limpieza): existen en `'A'` antes y después
    de `LIMPIAR_SIGNATURES` y de la limpieza de `dos_sesiones`."""
    esperados = dict.fromkeys(TRIGGERS_FIRMAS, "A")
    assert await _estados(engine, TRIGGERS_FIRMAS) == esperados
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_SIGNATURES))
    assert await _estados(engine, TRIGGERS_FIRMAS) == esperados
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine, TRIGGERS_FIRMAS) == esperados


def test_always_triggers_incluye_los_dos_de_firmas() -> None:
    assert ALWAYS_TRIGGERS["audit.signatures"] == TRIGGERS_FIRMAS


# S10-G2 (S10-D56) · `crypto.backup_signatures` ---------------------------------------------------

TRIGGERS_FIRMAS_RESPALDO = (
    "backup_signatures_forbid_mutation",
    "backup_signatures_forbid_truncate",
)


def test_la_limpieza_de_firmas_de_respaldo_enciende_sus_triggers_con_enable_always() -> None:
    assert tuple(TRIGGERS_DE_BACKUP_SIGNATURES) == TRIGGERS_FIRMAS_RESPALDO
    assert "to_regclass('crypto.backup_signatures')" in LIMPIAR_BACKUP_SIGNATURES
    assert "ALTER TABLE crypto.backup_signatures DISABLE TRIGGER USER;" in LIMPIAR_BACKUP_SIGNATURES
    assert "DELETE FROM crypto.backup_signatures;" in LIMPIAR_BACKUP_SIGNATURES
    for nombre in TRIGGERS_FIRMAS_RESPALDO:
        assert f"TRIGGER {nombre};" in LIMPIAR_BACKUP_SIGNATURES, nombre
        assert f"tgname = '{nombre}'" in LIMPIAR_BACKUP_SIGNATURES, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_BACKUP_SIGNATURES


def test_las_firmas_de_respaldo_se_borran_antes_que_las_llaves() -> None:
    from tests.conftest import LIMPIAR_LLAVES

    assert LIMPIAR_LLAVES.index(LIMPIAR_BACKUP_SIGNATURES) < LIMPIAR_LLAVES.index(
        "DELETE FROM crypto.crypto_keys"
    )


async def test_con_0053_los_dos_triggers_de_firmas_de_respaldo_existen_y_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Obligatoria (no se salta): existen en `'A'` antes y después de la limpieza."""
    esperados = dict.fromkeys(TRIGGERS_FIRMAS_RESPALDO, "A")
    assert await _estados(engine, TRIGGERS_FIRMAS_RESPALDO) == esperados
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_BACKUP_SIGNATURES))
    assert await _estados(engine, TRIGGERS_FIRMAS_RESPALDO) == esperados


def test_always_triggers_incluye_los_dos_de_firmas_de_respaldo() -> None:
    assert ALWAYS_TRIGGERS["crypto.backup_signatures"] == TRIGGERS_FIRMAS_RESPALDO


# S9-A1 (S9-D18, P-CAT 4) · `athletes.body_metrics` ---------------------------------------------

TRIGGERS_DE_MEDIDAS = (
    "body_metrics_guard_insert",
    "body_metrics_guard_update",
    "body_metrics_forbid_delete",
    "body_metrics_forbid_truncate",
)


def test_la_limpieza_de_medidas_enciende_sus_triggers_con_enable_always() -> None:
    assert tuple(TRIGGERS_DE_BODY_METRICS) == TRIGGERS_DE_MEDIDAS
    assert "to_regclass('athletes.body_metrics')" in LIMPIAR_ATHLETES
    assert "ALTER TABLE athletes.body_metrics DISABLE TRIGGER USER;" in LIMPIAR_ATHLETES
    assert "DELETE FROM athletes.body_metrics;" in LIMPIAR_ATHLETES
    for nombre in TRIGGERS_DE_MEDIDAS:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_ATHLETES, nombre
        assert f"tgname = '{nombre}'" in LIMPIAR_ATHLETES, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_ATHLETES


def test_las_medidas_se_borran_antes_que_las_llaves_y_los_resultados_en_las_dos_limpiezas() -> None:
    """P-CAT 4: `LIMPIAR_ATHLETES` va ANTES de la limpieza de llaves (el primer elemento de la
    limpieza de sesión) y de `LIMPIAR_WOD_RESULTS`, en `LIMPIEZA_DE_SESION` y en `dos_sesiones`."""
    orden = list(LIMPIEZA_DE_SESION)
    assert LIMPIAR_ATHLETES in orden
    assert orden.index(LIMPIAR_ATHLETES) < orden.index("DELETE FROM crypto.crypto_keys")
    assert orden.index(LIMPIAR_ATHLETES) < orden.index(LIMPIAR_WOD_RESULTS)
    fuente = inspect.getsource(limpiar_tras_dos_sesiones)
    assert "text(LIMPIAR_ATHLETES)" in fuente
    assert fuente.index("text(LIMPIAR_ATHLETES)") < fuente.index("text(LIMPIAR_WOD_RESULTS)")


async def test_con_0042_los_cuatro_triggers_de_medidas_existen_y_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Obligatorios: existen en `'A'` antes y después de `LIMPIAR_ATHLETES` y de la limpieza de
    `dos_sesiones` (apagar, borrar y rearmar por nombre no deja `'O'`)."""
    esperados = dict.fromkeys(TRIGGERS_DE_MEDIDAS, "A")
    assert await _estados(engine, TRIGGERS_DE_MEDIDAS) == esperados
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_ATHLETES))
    assert await _estados(engine, TRIGGERS_DE_MEDIDAS) == esperados
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine, TRIGGERS_DE_MEDIDAS) == esperados


def test_always_triggers_incluye_los_cuatro_de_medidas() -> None:
    assert ALWAYS_TRIGGERS["athletes.body_metrics"] == TRIGGERS_DE_MEDIDAS


# S9-B1 (US-180, P-CAT 4) · `athletes.personal_records` -----------------------------------------

TRIGGERS_DE_RECORDS = (
    "personal_records_guard_insert",
    "personal_records_guard_update",
    "personal_records_forbid_delete",
    "personal_records_forbid_truncate",
)


def test_la_limpieza_de_records_enciende_sus_triggers_con_enable_always() -> None:
    assert tuple(TRIGGERS_DE_PERSONAL_RECORDS) == TRIGGERS_DE_RECORDS
    assert "to_regclass('athletes.personal_records')" in LIMPIAR_ATHLETES
    assert "ALTER TABLE athletes.personal_records DISABLE TRIGGER USER;" in LIMPIAR_ATHLETES
    assert "DELETE FROM athletes.personal_records;" in LIMPIAR_ATHLETES
    for nombre in TRIGGERS_DE_RECORDS:
        assert f"ENABLE ALWAYS TRIGGER {nombre};" in LIMPIAR_ATHLETES, nombre
        assert f"tgname = '{nombre}'" in LIMPIAR_ATHLETES, nombre
    assert "ENABLE TRIGGER USER" not in LIMPIAR_ATHLETES


def test_always_triggers_incluye_los_cuatro_de_records() -> None:
    assert ALWAYS_TRIGGERS["athletes.personal_records"] == TRIGGERS_DE_RECORDS


async def test_con_0043_los_cuatro_triggers_de_records_existen_y_siguen_en_always(
    engine: AsyncEngine,
) -> None:
    """Existen en `'A'` antes y después de `LIMPIAR_ATHLETES` y de la limpieza de `dos_sesiones`."""
    esperados = dict.fromkeys(TRIGGERS_DE_RECORDS, "A")
    assert await _estados(engine, TRIGGERS_DE_RECORDS) == esperados
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_ATHLETES))
    assert await _estados(engine, TRIGGERS_DE_RECORDS) == esperados
    async with engine.connect() as conexion:
        ultima = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    await limpiar_tras_dos_sesiones(engine, int(ultima or 0))
    assert await _estados(engine, TRIGGERS_DE_RECORDS) == esperados
