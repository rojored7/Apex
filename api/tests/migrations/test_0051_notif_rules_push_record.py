"""`0051_notif_rules_push_record` (S10-D5, US-195 CA1, US-194 CA4; S10-D41). Rojo D5.

Padre `0050_channel_prefs_push`. Sobre `notifications.notification_rules`:
- `ck_notification_rules_trigger` admite `personal_record_set`;
- `ck_notification_rules_channel` admite `push`;
- `ck_notification_rules_offset_days_sign` gana la tercera rama (`personal_record_set` exige 0);
- `ck_notification_rules_record_channel` (nuevo): `personal_record_set` solo con `push`;
- el único parcial `uq_notification_rules_active_key` sigue igual;
- `downgrade` falla con un mensaje claro si hay una regla de récord o con canal `push` (la
  configuración se perdería) y, sin ellas, repone los tres CHECK de antes y quita el nuevo.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    UNIQUE_VIOLATION,
    _dsn,
    consultar,
    insert,
    plantilla,
    regla,
    resultados,
)

REVISION = "0051_notif_rules_push_record"
PADRE = "0050_channel_prefs_push"
TABLA = "notifications.notification_rules"
CK_TRIGGER = "ck_notification_rules_trigger"
CK_CHANNEL = "ck_notification_rules_channel"
CK_SIGNO = "ck_notification_rules_offset_days_sign"
CK_RECORD = "ck_notification_rules_record_channel"
UNICO_ACTIVA = "uq_notification_rules_active_key"
RECORD = "personal_record_set"


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> Iterator[str]:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    yield migrated_database


def _definicion(url: str, nombre: str) -> str:
    (fila,) = consultar(
        url,
        "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint "
        "WHERE conname = $1 AND conrelid = 'notifications.notification_rules'::regclass",
        nombre,
    )
    return str(fila["d"])


def _escenario(**cambios: Any) -> list[tuple[str, list[Any]]]:
    base_ = plantilla()
    return [
        insert("notification_templates", base_),
        insert("notification_rules", regla(base_["id"], **cambios)),
    ]


def test_cuelga_de_0050_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_los_checks_de_disparador_y_canal_admiten_los_valores_nuevos(base: str) -> None:
    assert RECORD in _definicion(base, CK_TRIGGER)
    for valor in ("membership_expiring", "membership_expired", RECORD):
        assert f"'{valor}'" in _definicion(base, CK_TRIGGER)
    for valor in ("email", "whatsapp_link", "push"):
        assert f"'{valor}'" in _definicion(base, CK_CHANNEL)
    assert "push" in _definicion(base, CK_RECORD)


@pytest.mark.parametrize(
    "cambios",
    [
        {"trigger": RECORD, "offset_days": 0, "channel": "push"},
        {"trigger": "membership_expiring", "offset_days": -3, "channel": "push"},
        {"trigger": "membership_expiring", "offset_days": 0, "channel": "push"},
        {"trigger": "membership_expired", "offset_days": 7, "channel": "push"},
        {"trigger": "membership_expiring", "offset_days": -3, "channel": "whatsapp_link"},
        {"trigger": "membership_expired", "offset_days": 1, "channel": "email"},
    ],
)
def test_las_combinaciones_validas_entran(base: str, cambios: dict[str, Any]) -> None:
    assert resultados(base, [_escenario(**cambios)]) == [("", None)]


@pytest.mark.parametrize(
    ("cambios", "restriccion"),
    [
        ({"trigger": RECORD, "offset_days": 0, "channel": "email"}, CK_RECORD),
        ({"trigger": RECORD, "offset_days": 0, "channel": "whatsapp_link"}, CK_RECORD),
        ({"trigger": RECORD, "offset_days": 1, "channel": "push"}, CK_SIGNO),
        ({"trigger": RECORD, "offset_days": -1, "channel": "push"}, CK_SIGNO),
        ({"trigger": RECORD, "offset_days": 30, "channel": "push"}, CK_SIGNO),
        ({"trigger": "membership_expiring", "offset_days": 1, "channel": "push"}, CK_SIGNO),
        ({"trigger": "membership_expired", "offset_days": 0, "channel": "push"}, CK_SIGNO),
        ({"trigger": "membership_started", "offset_days": 0, "channel": "push"}, CK_TRIGGER),
        ({"trigger": RECORD.upper(), "offset_days": 0, "channel": "push"}, CK_TRIGGER),
        ({"trigger": RECORD, "offset_days": 0, "channel": "sms"}, CK_CHANNEL),
        ({"trigger": RECORD, "offset_days": 0, "channel": "PUSH"}, CK_CHANNEL),
    ],
)
def test_las_combinaciones_invalidas_violan_el_check_que_les_toca(
    base: str, cambios: dict[str, Any], restriccion: str
) -> None:
    (salida,) = resultados(base, [_escenario(**cambios)])
    assert salida[0] == CHECK_VIOLATION
    # Cuando más de un CHECK falla, PostgreSQL informa uno solo; lo que importa es que sea de la
    # familia de la regla y no pase.
    assert salida[1] in {CK_TRIGGER, CK_CHANNEL, CK_SIGNO, CK_RECORD}
    if restriccion in (CK_RECORD, CK_SIGNO):
        assert salida[1] == restriccion


def test_el_unico_parcial_de_reglas_activas_sigue_vigente_para_record(base: str) -> None:
    plantilla_ = plantilla()
    pasos = [
        insert("notification_templates", plantilla_),
        insert(
            "notification_rules",
            regla(plantilla_["id"], trigger=RECORD, offset_days=0, channel="push"),
        ),
        insert(
            "notification_rules",
            regla(plantilla_["id"], trigger=RECORD, offset_days=0, channel="push"),
        ),
    ]
    assert resultados(base, [pasos]) == [(UNIQUE_VIOLATION, UNICO_ACTIVA)]


def _sembrar(url: str, **cambios: Any) -> tuple[UUID, UUID]:
    plantilla_ = plantilla()
    regla_ = regla(plantilla_["id"], **cambios)
    pasos = [
        insert("notification_templates", plantilla_),
        insert("notification_rules", regla_),
    ]

    async def correr() -> None:
        conexion = await asyncpg.connect(_dsn(url))
        try:
            for sql, args in pasos:
                await conexion.execute(sql, *args)
        finally:
            await conexion.close()

    asyncio.run(correr())
    return regla_["id"], plantilla_["id"]  # type: ignore[return-value]


def _borrar(url: str, regla_id: UUID, plantilla_id: UUID) -> None:
    consultar(url, "DELETE FROM notifications.notification_rules WHERE id = $1", regla_id)
    consultar(url, "DELETE FROM notifications.notification_templates WHERE id = $1", plantilla_id)


def _version(url: str) -> str:
    return str(consultar(url, "SELECT version_num FROM public.alembic_version")[0]["version_num"])


def test_ciclo_downgrade_upgrade_sin_reglas_nuevas_repone_los_checks(
    alembic_config: Config, base: str
) -> None:
    command.downgrade(alembic_config, PADRE)
    try:
        assert RECORD not in _definicion(base, CK_TRIGGER)
        assert "push" not in _definicion(base, CK_CHANNEL)
        assert "personal_record" not in _definicion(base, CK_SIGNO)
        assert (
            consultar(
                base,
                "SELECT 1 FROM pg_constraint WHERE conname = $1 "
                "AND conrelid = 'notifications.notification_rules'::regclass",
                CK_RECORD,
            )
            == []
        )
        (salida,) = resultados(base, [_escenario(trigger=RECORD, offset_days=0, channel="push")])
        assert salida[0] == CHECK_VIOLATION
        assert resultados(base, [_escenario()]) == [("", None)]
    finally:
        command.upgrade(alembic_config, "head")
    assert resultados(base, [_escenario(trigger=RECORD, offset_days=0, channel="push")]) == [
        ("", None)
    ]


@pytest.mark.parametrize(
    "cambios",
    [
        {"trigger": RECORD, "offset_days": 0, "channel": "push"},
        {"trigger": "membership_expiring", "offset_days": -3, "channel": "push"},
    ],
    ids=["regla_de_record", "regla_con_canal_push"],
)
def test_downgrade_con_reglas_de_record_o_push_falla_y_no_cambia_nada(
    alembic_config: Config, base: str, cambios: dict[str, Any]
) -> None:
    regla_id, plantilla_id = _sembrar(base, **cambios)
    try:
        command.downgrade(alembic_config, REVISION)  # desde 0052 (S10-D6): el head ya no es 0051
        with pytest.raises(Exception, match="0051"):
            command.downgrade(alembic_config, PADRE)
        assert _version(base) == REVISION
        assert RECORD in _definicion(base, CK_TRIGGER)
        quedan = consultar(
            base, "SELECT id FROM notifications.notification_rules WHERE id = $1", regla_id
        )
        assert len(quedan) == 1
    finally:
        _borrar(base, regla_id, plantilla_id)
        command.upgrade(alembic_config, "head")
