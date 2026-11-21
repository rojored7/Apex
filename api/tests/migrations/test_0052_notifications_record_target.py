"""`0052_notifications_record_target` (S10-D6, US-194, US-195; S10-D38). Rojo D6.

Padre `0051_notif_rules_push_record`. Sobre `notifications.notifications`:
- `membership_id` pasa a admitir nulo y nace `record_id UUID NULL` (sin FK: N-37);
- la restricción única de `0019` se reemplaza por el índice único PARCIAL del mismo nombre
  `uq_notifications_rule_membership_target (rule_id, membership_id, target_date)` donde
  `membership_id` no es nulo, y nace `uq_notifications_rule_record (rule_id, record_id)` donde
  `record_id` no es nulo;
- `ck_notifications_target`: exactamente uno de los dos objetivos;
- `ck_notifications_channel` admite `push`;
- `downgrade` falla con un mensaje claro si existe un aviso de récord o con canal `push`.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    UNIQUE_VIOLATION,
    Paso,
    aviso,
    columnas,
    consultar,
    insert,
    plantilla,
    regla,
    resultados,
)

REVISION = "0052_notifications_record_target"
PADRE = "0051_notif_rules_push_record"
TABLA = "notifications.notifications"
UNICO_MEMBRESIA = "uq_notifications_rule_membership_target"
UNICO_RECORD = "uq_notifications_rule_record"
CK_TARGET = "ck_notifications_target"
CK_CANAL = "ck_notifications_channel"


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    yield migrated_database


def _con_regla(*avisos: dict[str, object], canal: str = "push") -> list[Paso]:
    plant = plantilla()
    base_ = regla(plant["id"], channel=canal)
    pasos = [insert("notification_templates", plant), insert("notification_rules", base_)]
    pasos += [insert("notifications", {**a, "rule_id": base_["id"]}) for a in avisos]
    return pasos


def _def(url: str, nombre: str) -> str:
    (fila,) = consultar(
        url,
        "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint "
        "WHERE conname = $1 AND conrelid = 'notifications.notifications'::regclass",
        nombre,
    )
    return str(fila["d"])


def _indice(url: str, nombre: str) -> str:
    (fila,) = consultar(
        url,
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'notifications' "
        "AND tablename = 'notifications' AND indexname = $1",
        nombre,
    )
    return str(fila["indexdef"])


def _version(url: str) -> str:
    return str(consultar(url, "SELECT version_num FROM public.alembic_version")[0]["version_num"])


def test_cuelga_de_0051_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_membership_id_admite_nulo_y_record_id_es_una_columna_uuid_sin_fk(base: str) -> None:
    cols = columnas(base, TABLA)
    assert cols["membership_id"] == ("uuid", "YES")
    assert cols["record_id"] == ("uuid", "YES")
    destinos = consultar(
        base,
        "SELECT confrelid::regclass::text AS destino FROM pg_constraint "
        "WHERE conrelid = to_regclass($1) AND contype = 'f'",
        TABLA,
    )
    assert [f["destino"] for f in destinos] == ["notifications.notification_rules"]


def test_la_unica_de_membresia_es_un_indice_parcial_con_el_mismo_nombre(base: str) -> None:
    definicion = _indice(base, UNICO_MEMBRESIA)
    assert "UNIQUE" in definicion
    assert "(rule_id, membership_id, target_date)" in definicion
    assert "membership_id IS NOT NULL" in definicion
    constraints = consultar(
        base,
        "SELECT 1 FROM pg_constraint WHERE conname = $1 AND conrelid = to_regclass($2)",
        UNICO_MEMBRESIA,
        TABLA,
    )
    assert constraints == []  # ya no es una restricción: es el índice


def test_la_unica_de_record_es_un_indice_parcial(base: str) -> None:
    definicion = _indice(base, UNICO_RECORD)
    assert "UNIQUE" in definicion
    assert "(rule_id, record_id)" in definicion
    assert "record_id IS NOT NULL" in definicion


def test_los_checks_de_destino_y_de_canal(base: str) -> None:
    assert "membership_id" in _def(base, CK_TARGET) and "record_id" in _def(base, CK_TARGET)
    for valor in ("email", "whatsapp_link", "push"):
        assert f"'{valor}'" in _def(base, CK_CANAL)


@pytest.mark.parametrize(
    ("canal", "cambios"),
    [
        ("email", {}),
        ("whatsapp_link", {}),
        ("push", {}),
        ("push", {"membership_id": None, "record_id": uuid4()}),  # aviso de récord
    ],
    ids=["email", "whatsapp", "push_de_membresia", "push_de_record"],
)
def test_los_avisos_validos_entran(base: str, canal: str, cambios: dict[str, Any]) -> None:
    pasos = _con_regla(aviso(None, channel=canal, **cambios), canal=canal)
    assert resultados(base, [pasos]) == [("", None)]


@pytest.mark.parametrize(
    "cambios",
    [
        {"membership_id": None, "record_id": None},
        {"membership_id": uuid4(), "record_id": uuid4()},
    ],
    ids=["ninguno", "los_dos"],
)
def test_ninguno_o_los_dos_destinos_violan_el_check_target(
    base: str, cambios: dict[str, Any]
) -> None:
    (salida,) = resultados(base, [_con_regla(aviso(None, channel="push", **cambios))])
    assert salida == (CHECK_VIOLATION, CK_TARGET)


def test_un_canal_fuera_de_la_lista_viola_el_check_de_canal(base: str) -> None:
    (salida,) = resultados(base, [_con_regla(aviso(None, channel="sms"), canal="push")])
    assert salida == (CHECK_VIOLATION, CK_CANAL)


def test_el_mismo_aviso_de_membresia_viola_el_indice_parcial(base: str) -> None:
    membresia, fecha = uuid4(), date(2026, 11, 5)
    pasos = _con_regla(
        aviso(None, membership_id=membresia, target_date=fecha),
        aviso(None, membership_id=membresia, target_date=fecha),
    )
    assert resultados(base, [pasos]) == [(UNIQUE_VIOLATION, UNICO_MEMBRESIA)]


def test_el_mismo_record_para_la_misma_regla_viola_el_indice_de_record(base: str) -> None:
    record = uuid4()
    nuevo = {"membership_id": None, "record_id": record, "channel": "push"}
    pasos = _con_regla(aviso(None, **nuevo), aviso(None, **nuevo))
    assert resultados(base, [pasos]) == [(UNIQUE_VIOLATION, UNICO_RECORD)]


def test_el_mismo_record_con_otra_regla_o_otro_record_con_la_misma_regla_entra(base: str) -> None:
    nuevo = {"membership_id": None, "channel": "push"}
    uno = _con_regla(
        aviso(None, record_id=uuid4(), **nuevo), aviso(None, record_id=uuid4(), **nuevo)
    )
    assert resultados(base, [uno]) == [("", None)]


def _sembrar(url: str, **cambios: Any) -> tuple[UUID, UUID, UUID]:
    import asyncio

    import asyncpg

    from tests.migrations._apoyo_notificaciones import _dsn

    plant = plantilla()
    regla_ = regla(plant["id"], channel="push")
    aviso_ = aviso(regla_["id"], channel="push", **cambios)
    pasos = [
        insert("notification_templates", plant),
        insert("notification_rules", regla_),
        insert("notifications", aviso_),
    ]

    async def correr() -> None:
        conexion = await asyncpg.connect(_dsn(url))
        try:
            for sql, args in pasos:
                await conexion.execute(sql, *args)
        finally:
            await conexion.close()

    asyncio.run(correr())
    return aviso_["id"], regla_["id"], plant["id"]  # type: ignore[return-value]


def _borrar(url: str, aviso_id: UUID, regla_id: UUID, plantilla_id: UUID) -> None:
    consultar(url, "DELETE FROM notifications.notifications WHERE id = $1", aviso_id)
    consultar(url, "DELETE FROM notifications.notification_rules WHERE id = $1", regla_id)
    consultar(url, "DELETE FROM notifications.notification_templates WHERE id = $1", plantilla_id)


def test_ciclo_downgrade_upgrade_sin_avisos_nuevos_repone_el_esquema_de_0019(
    alembic_config: Config, base: str
) -> None:
    command.downgrade(alembic_config, PADRE)
    try:
        cols = columnas(base, TABLA)
        assert cols["membership_id"] == ("uuid", "NO") and "record_id" not in cols
        tipos = [
            f["t"]
            for f in consultar(
                base,
                "SELECT contype::text AS t FROM pg_constraint WHERE conname = $1 "
                "AND conrelid = to_regclass($2)",
                UNICO_MEMBRESIA,
                TABLA,
            )
        ]
        assert tipos == ["u"]
        assert "'push'" not in _def(base, CK_CANAL)
        assert (
            consultar(
                base,
                "SELECT 1 FROM pg_constraint WHERE conname = $1 AND conrelid = to_regclass($2)",
                CK_TARGET,
                TABLA,
            )
            == []
        )
    finally:
        command.upgrade(alembic_config, "head")
    assert columnas(base, TABLA)["membership_id"] == ("uuid", "YES")


@pytest.mark.parametrize(
    "cambios",
    [
        {"membership_id": None, "record_id": uuid4()},
        {},
    ],
    ids=["aviso_de_record", "aviso_con_canal_push"],
)
def test_downgrade_con_avisos_de_record_o_push_falla_y_no_cambia_nada(
    alembic_config: Config, base: str, cambios: dict[str, Any]
) -> None:
    ids = _sembrar(base, **cambios)
    try:
        command.downgrade(alembic_config, REVISION)  # S10-G2: el head ya es 0053
        with pytest.raises(Exception, match="0052"):
            command.downgrade(alembic_config, PADRE)
        assert _version(base) == REVISION
        assert columnas(base, TABLA)["membership_id"] == ("uuid", "YES")
        assert (
            len(consultar(base, "SELECT id FROM notifications.notifications WHERE id = $1", ids[0]))
            == 1
        )
    finally:
        _borrar(base, *ids)
        command.upgrade(alembic_config, "head")
