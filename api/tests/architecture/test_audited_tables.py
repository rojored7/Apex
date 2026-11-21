"""Toda tabla de negocio declara `__audited__ = True` (US-024 T8; la completa US-107 en S2-B6).

Exclusiones explícitas: `audit.audit_log` (es la cadena), las tres tablas de `crypto`
(bitácora propia en `crypto_ops`), `auth.refresh_tokens` y `worker.job_runs` (bitácora operativa del
worker, S4A-D3; `_cargar_modelos` importa `app.core.jobs`) y `audit.verifications` (su resultado
entra a la cadena como fila `verify`, S4A-D12; `_cargar_modelos` importa `app.core.audit_verify`).
Los modelos de prueba (esquema `worker`, fuera de `app.`) no cuentan.

S2-B6 (decisión 21, riesgo 6.10): un módulo puede no tener `models.py` (`audit`, `dashboard`,
`tv`, `portal`), así que `_cargar_modelos()` importa `models` solo si `find_spec` lo encuentra.
`REQUIRED_AUDITED_TABLES_V01` deben existir y estar auditadas; las de `PENDING_AUDITED` todavía
pueden no existir, pero si ya existen y no declaran `__audited__ = True` la prueba falla. B7 y
B9 mueven su entrada de `PENDING_AUDITED` a `REQUIRED_AUDITED_TABLES_V01` (S2-B7: `members.members`,
con `members` en `MODULES`; S2-B9: `plans.plans`, con `plans` en `MODULES`). S3-B1 mueve
`memberships.memberships` (con `__audit_subject__ = "member_id"`, G-05); S3-B2 mueve
`memberships.membership_freezes` (sin `__audit_subject__`: la tabla no tiene `member_id`; la fila
`update` de la membresía lleva el socio; anotado para US-106) y S3-B3 mueve `payments.payments`
(con `__audit_subject__ = "member_id"`, G-05).
`PENDING_AUDITED` conserva entradas futuras (`results.results`) para no dejar vacía la
parametrización; S5-B7 mueve `notifications.notifications` a las requeridas (con sujeto de socio).

S4A-B8 (S4A-D61 b, L-10): todo modelo con `__audited__ = True` está en la constante única
`audit/queries.py::AUDITABLE_TABLES`, y toda tabla de esa constante está en
`RECENT_TABLES_ALLOWED` (lo que lee el tablero) o en `AUDIT_TABLES_EXCLUDED_FROM_RECENT` con un
motivo, nunca en las dos. La prueba inversa no exige `__audited__` a `audit.verifications`
(observación de la crítica 1: su resultado entra a la cadena como fila `verify`).
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from importlib.util import find_spec

import pytest

from app.core.db import Base
from app.main import MODULES
from app.modules.audit.queries import (
    AUDIT_TABLES_EXCLUDED_FROM_RECENT,
    AUDITABLE_TABLES,
    RECENT_TABLES_ALLOWED,
)

EXCLUIDAS: dict[str, str] = {
    "audit.audit_log": "es la cadena de auditoría",
    "crypto.backup_signatures": "auditaría la auditoría; la firma queda en crypto_ops(sign)",
    "crypto.crypto_keys": "bitácora propia en crypto_ops",
    "crypto.crypto_ops": "bitácora propia",
    "crypto.crypto_jobs": "bitácora propia en crypto_ops",
    "auth.refresh_tokens": "rota cada 15 minutos; su ciclo lo registran los timestamps (US-041)",
    "worker.job_runs": "bitácora operativa del worker; no se audita (US-113, S4A-D3)",
    "audit.verifications": "su resultado entra a la cadena como fila verify (N-30, S4A-D12)",
    "audit.signatures": "auditaría la auditoría; la firma queda en crypto_ops(sign) (S6-D7)",
}

REQUIRED_AUDITED_TABLES_V01: frozenset[str] = frozenset(
    {
        "auth.users",
        "auth.one_time_tokens",
        "settings.settings_sections",
        "members.members",
        "members.member_channel_preferences",
        "attachments.attachments",  # S6-C1 (S6-D25)
        "classes.class_slots",  # S7-A2 (US-155)
        "classes.class_sessions",  # S7-B1 (US-156)
        "classes.attendance",  # S7-C1 (US-159)
        "wods.movements",  # S8-A1 (US-165)
        "wods.benchmarks",  # S8-A2 (US-166)
        "wods.wods",  # S8-A3 (US-166)
        "wods.wod_movements",  # S8-A3 (US-166)
        "results.wod_results",  # S8-B1 (US-169)
        "athletes.body_metrics",  # S9-A1 (US-178)
        "athletes.personal_records",  # S9-B1 (US-180; E4)
        "members.push_subscriptions",  # S10-D2 (US-194; M-6)
        "notifications.notification_templates",
        "notifications.notification_rules",
        "notifications.notifications",
        "plans.plans",
        "memberships.memberships",
        "memberships.membership_freezes",
        "payments.payments",
    }
)
PENDING_AUDITED: dict[str, str] = {
    # S8-W0-3 (E3): las tablas de cada versión se declaran antes de existir; cada slice la mueve a
    # las requeridas. S10-D2 movió `members.push_subscriptions` (la última de v1.0): queda vacía.
}


def _cargar_modelos(modulos: Iterable[str] = MODULES) -> None:
    importlib.import_module("app.core.audit")
    importlib.import_module("app.core.crypto.models")
    importlib.import_module("app.core.jobs")  # S4A-B1: `worker.job_runs` (S4A-D3)
    importlib.import_module("app.core.audit_verify")  # S4A-B3: `audit.verifications` (S4A-D12)
    importlib.import_module("app.core.audit_sign")  # S6-A1: `audit.signatures` (S6-D7)
    importlib.import_module("app.core.backup_sign")  # S10-G2: `crypto.backup_signatures`
    for nombre in modulos:
        ruta = f"app.modules.{nombre}.models"
        if find_spec(ruta) is not None:
            importlib.import_module(ruta)


def _tablas_de_la_app() -> dict[str, type]:
    _cargar_modelos()
    salida: dict[str, type] = {}
    for mapper in Base.registry.mappers:
        clase = mapper.class_
        if not clase.__module__.startswith("app."):
            continue
        tabla = mapper.local_table
        nombre = f"{tabla.schema}.{tabla.name}" if tabla.schema else str(tabla.name)
        salida[nombre] = clase
    return salida


def _incumplidas(tablas: Mapping[str, type]) -> list[str]:
    """Requeridas ausentes o sin auditar, y pendientes que ya existen sin auditar."""
    faltan = [f"{n}: no existe" for n in sorted(REQUIRED_AUDITED_TABLES_V01 - set(tablas))]
    sin_auditar = [
        f"{n}: sin __audited__ = True"
        for n in sorted(REQUIRED_AUDITED_TABLES_V01 | set(PENDING_AUDITED))
        if n in tablas and not getattr(tablas[n], "__audited__", False)
    ]
    return faltan + sin_auditar


def test_las_exclusiones_existen() -> None:
    tablas = _tablas_de_la_app()
    assert set(EXCLUIDAS) <= set(tablas), sorted(set(EXCLUIDAS) - set(tablas))


def test_toda_tabla_no_excluida_esta_auditada() -> None:
    sin_auditar = sorted(
        nombre
        for nombre, clase in _tablas_de_la_app().items()
        if nombre not in EXCLUIDAS and not getattr(clase, "__audited__", False)
    )
    assert sin_auditar == []


def test_las_excluidas_no_declaran_audited() -> None:
    tablas = _tablas_de_la_app()
    con_audited = [n for n in EXCLUIDAS if getattr(tablas[n], "__audited__", False)]
    assert con_audited == []


def test_las_requeridas_de_v01_existen_y_las_pendientes_presentes_estan_auditadas() -> None:
    assert _incumplidas(_tablas_de_la_app()) == []


def test_requeridas_y_pendientes_no_se_solapan_ni_estan_excluidas() -> None:
    assert not REQUIRED_AUDITED_TABLES_V01 & set(PENDING_AUDITED)
    assert not (REQUIRED_AUDITED_TABLES_V01 | set(PENDING_AUDITED)) & set(EXCLUIDAS)


class _Auditada:
    __audited__ = True


class _SinAuditar:
    pass


def _requeridas_auditadas() -> dict[str, type]:
    return dict.fromkeys(REQUIRED_AUDITED_TABLES_V01, _Auditada)


def test_una_pendiente_que_ya_existe_sin_audited_falla(monkeypatch: pytest.MonkeyPatch) -> None:
    """Desde S10-D2 no quedan pendientes reales: la regla se prueba con una pendiente sintética,
    en vez de parametrizar sobre una lista vacía (que pytest omite)."""
    pendiente = "members.pendiente_sintetica"
    monkeypatch.setitem(PENDING_AUDITED, pendiente, "S10-D2: prueba de la regla")
    tablas = {**_requeridas_auditadas(), pendiente: _SinAuditar}
    assert _incumplidas(tablas) == [f"{pendiente}: sin __audited__ = True"]


def test_una_pendiente_que_no_existe_no_falla() -> None:
    assert _incumplidas(_requeridas_auditadas()) == []


def test_una_pendiente_que_existe_auditada_no_falla() -> None:
    tablas = {**_requeridas_auditadas(), "members.futura": _Auditada}
    assert _incumplidas(tablas) == []


def test_members_es_requerida_y_declara_su_sujeto() -> None:
    """S2-B7: `members.members` es requerida y declara `__audit_subject__ = "id"` (llena
    `subject_member_id`). Que `members` esté en `MODULES` lo exige `test_audit_module.py`."""
    assert "members.members" in REQUIRED_AUDITED_TABLES_V01
    _cargar_modelos(("members",))
    tablas = _tablas_de_la_app()
    assert "members.members" in tablas
    assert getattr(tablas["members.members"], "__audit_subject__", None) == "id"


def test_plans_es_requerida_y_su_modulo_esta_en_modules() -> None:
    """S2-B9: `plans.plans` es requerida y se descubre desde `MODULES` (no por el import de una
    prueba): con `plans` fuera de `MODULES` la tabla no existiría en una corrida aislada."""
    assert "plans.plans" in REQUIRED_AUDITED_TABLES_V01
    assert "plans.plans" not in PENDING_AUDITED
    assert "plans" in MODULES
    _cargar_modelos(("plans",))
    tablas = _tablas_de_la_app()
    assert getattr(tablas["plans.plans"], "__audited__", False) is True


def test_membership_y_payment_declaran_sujeto() -> None:
    """S3-B1 y S3-B3 (G-05): `memberships.memberships` y `payments.payments` son requeridas, sus
    módulos están en `MODULES` y declaran `__audit_subject__ = "member_id"` (la fila de auditoría
    lleva el socio)."""
    tablas = _tablas_de_la_app()
    for tabla, modulo in (
        ("memberships.memberships", "memberships"),
        ("payments.payments", "payments"),
    ):
        assert tabla in REQUIRED_AUDITED_TABLES_V01
        assert tabla not in PENDING_AUDITED
        assert modulo in MODULES
        clase = tablas[tabla]
        assert getattr(clase, "__audited__", False) is True, tabla
        assert getattr(clase, "__audit_subject__", None) == "member_id", tabla


def test_member_channel_preferences_es_requerida_y_declara_sujeto() -> None:
    """S5-B5 (US-123): `members.member_channel_preferences` es requerida, auditada y declara
    `__audit_subject__ = "member_id"` (la fila de auditoría lleva el socio)."""
    tabla = "members.member_channel_preferences"
    assert tabla in REQUIRED_AUDITED_TABLES_V01
    assert tabla not in PENDING_AUDITED
    clase = _tablas_de_la_app()[tabla]
    assert getattr(clase, "__audited__", False) is True
    assert getattr(clase, "__audit_subject__", None) == "member_id"


def test_membership_freezes_es_requerida_y_no_declara_sujeto_por_decision_s4a_d20() -> None:
    """S3-B2 (D14): `memberships.membership_freezes` es requerida y auditada. S4A-D20 (US-106):
    no declara `__audit_subject__` y no se le agrega, porque necesitaría `member_id`, una columna
    nueva en una tabla append-only con trigger (el relleno con `UPDATE` está bloqueado). La
    congelación aparece en el historial del socio por la fila `update` de
    `memberships.memberships` (`end_date` y `status`), que sí lleva el socio."""
    assert "memberships.membership_freezes" in REQUIRED_AUDITED_TABLES_V01
    assert "memberships.membership_freezes" not in PENDING_AUDITED
    tablas = _tablas_de_la_app()
    congelacion = tablas["memberships.membership_freezes"]
    assert getattr(congelacion, "__audited__", False) is True
    assert getattr(congelacion, "__audit_subject__", None) is None


def test_una_requerida_ausente_o_sin_audited_falla() -> None:
    tablas: dict[str, type] = {**_requeridas_auditadas(), "auth.users": _SinAuditar}
    del tablas["settings.settings_sections"]
    assert _incumplidas(tablas) == [
        "settings.settings_sections: no existe",
        "auth.users: sin __audited__ = True",
    ]


def test_cargar_modelos_tolera_un_modulo_sin_models() -> None:
    """Decisión 21: `audit` no tiene `models.py` (sus models viven en `core/audit.py`)."""
    assert find_spec("app.modules.audit.models") is None
    _cargar_modelos(("auth", "settings", "audit"))


# S4A-B8 (S4A-D61 b): una sola lista de tablas auditables ------------------------------------

RECIENTES_ESPERADAS: frozenset[str] = frozenset(
    {
        "members.members",
        "memberships.memberships",
        "payments.payments",
        "plans.plans",
        "auth.users",
        "settings.settings_sections",
        "wods.wods",  # S8-A3 (S8-D23): el WOD programado entra en lo reciente
    }
)
"""S4A-D28: la lista blanca de `recent` (nombres reales `esquema.tabla`): seis y, desde S8-A3,
`wods.wods`."""


def auditadas_fuera_de_la_lista(tablas: Mapping[str, type], lista: frozenset[str]) -> list[str]:
    """Modelos con `__audited__ = True` que no están en `lista`."""
    return sorted(
        nombre
        for nombre, clase in tablas.items()
        if getattr(clase, "__audited__", False) and nombre not in lista
    )


def sin_destino_en_recent(
    auditables: frozenset[str], recientes: frozenset[str], excluidas: Mapping[str, str]
) -> list[str]:
    """Tablas auditables sin destino único: ni en `recientes` ni excluidas con motivo, en las
    dos, o excluidas con un motivo vacío."""
    malas = [f"{t}: sin destino" for t in sorted(auditables - recientes - set(excluidas))]
    malas += [f"{t}: en las dos" for t in sorted(recientes & set(excluidas))]
    malas += [f"{t}: sin motivo" for t, motivo in sorted(excluidas.items()) if not motivo.strip()]
    malas += [f"{t}: no es auditable" for t in sorted((recientes | set(excluidas)) - auditables)]
    return malas


def test_todo_modelo_auditado_esta_en_auditable_tables() -> None:
    assert auditadas_fuera_de_la_lista(_tablas_de_la_app(), AUDITABLE_TABLES) == []


def test_toda_tabla_auditable_va_a_recent_o_esta_excluida_con_motivo() -> None:
    assert (
        sin_destino_en_recent(
            AUDITABLE_TABLES, RECENT_TABLES_ALLOWED, AUDIT_TABLES_EXCLUDED_FROM_RECENT
        )
        == []
    )
    assert RECENT_TABLES_ALLOWED == AUDITABLE_TABLES - set(AUDIT_TABLES_EXCLUDED_FROM_RECENT)


def test_recent_permite_las_seis_tablas_de_s4a_d28_y_excluye_tres_con_motivo() -> None:
    assert RECENT_TABLES_ALLOWED == RECIENTES_ESPERADAS
    assert len(RECENT_TABLES_ALLOWED) <= 7  # seis de S4A-D28 y `wods.wods` (S8-D23)
    assert set(AUDIT_TABLES_EXCLUDED_FROM_RECENT) == {
        "memberships.membership_freezes",
        "auth.one_time_tokens",
        "audit.verifications",
        "members.member_channel_preferences",  # S5-B5
        "attachments.attachments",  # S6-C1: adjuntos y foto no son actividad reciente
        "classes.class_slots",  # S7-A2: configuración del horario (S7-D17)
        "classes.class_sessions",  # S7-B1: las crea el job cada día (S7-D17)
        "classes.attendance",  # S7-C1: ruido para el tablero; la ve la ficha (S7-D17)
        "wods.movements",  # S8-A1: catálogo (S8-D23)
        "wods.benchmarks",  # S8-A2: catálogo (S8-D23)
        "wods.wod_movements",  # S8-A3: detalle del WOD (S8-D23)
        "results.wod_results",  # S8-B1: volumen de la clase (S8-D23)
        "athletes.body_metrics",  # S9-A1 (S9-D19): se ve en la ficha; el blob no es legible
        "athletes.personal_records",  # S9-B1 (S9-D19): se ve en la ficha del socio
        "members.push_subscriptions",  # S10-D2: secretos de la suscripción; se ve en la ficha
        "notifications.notification_templates",  # S5-B6
        "notifications.notification_rules",  # S5-B6
        "notifications.notifications",  # S5-B7
        "crypto.crypto_keys",  # S6-R1: auditable por la puerta del router, no es actividad reciente
    }
    assert not any(t.startswith("crypto.") for t in RECENT_TABLES_ALLOWED)


def test_control_un_modelo_auditado_nuevo_fuera_de_la_lista_falla() -> None:
    tablas = {"members.members": _Auditada, "clases.nueva": _Auditada, "x.y": _SinAuditar}
    assert auditadas_fuera_de_la_lista(tablas, frozenset({"members.members"})) == ["clases.nueva"]


def test_control_una_tabla_sin_destino_o_sin_motivo_falla() -> None:
    malas = sin_destino_en_recent(
        frozenset({"a.a", "b.b", "c.c", "d.d"}),
        frozenset({"a.a", "c.c", "z.z"}),
        {"c.c": "doble", "d.d": " "},
    )
    assert malas == [
        "b.b: sin destino",
        "c.c: en las dos",
        "d.d: sin motivo",
        "z.z: no es auditable",
    ]


def test_notifications_declara_plantillas_y_reglas_auditadas_y_su_modulo_esta_en_modules() -> None:
    """S5-B6 (S5-D24): las dos tablas son requeridas, su módulo está en `MODULES` y no declaran
    sujeto de socio (son configuración); `notifications.notifications` (B7) sí lo lleva."""
    tablas = _tablas_de_la_app()
    assert "notifications" in MODULES
    for tabla in ("notifications.notification_templates", "notifications.notification_rules"):
        assert tabla in REQUIRED_AUDITED_TABLES_V01 and tabla not in PENDING_AUDITED
        assert getattr(tablas[tabla], "__audited__", False) is True, tabla
        assert getattr(tablas[tabla], "__audit_subject__", None) is None, tabla
    assert "notifications.notifications" in REQUIRED_AUDITED_TABLES_V01
    assert "notifications.notifications" not in PENDING_AUDITED
    assert getattr(tablas["notifications.notifications"], "__audited__", False) is True
    assert tablas["notifications.notifications"].__audit_subject__ == "member_id"  # type: ignore[attr-defined]


def test_audit_signatures_esta_excluida_con_motivo_y_no_es_auditable() -> None:
    """S6-D7: `audit.signatures` no es `__audited__` (auditaría la auditoría) y `GET /audit?table=`
    no la lista; el motivo nombra la razón."""
    tablas = _tablas_de_la_app()
    assert "audit.signatures" in tablas
    assert "audit.signatures" in EXCLUIDAS
    assert "auditaría la auditoría" in EXCLUIDAS["audit.signatures"]
    assert not getattr(tablas["audit.signatures"], "__audited__", False)
    assert "audit.signatures" not in AUDITABLE_TABLES


def test_attachments_es_requerida_declara_sujeto_y_excluye_columnas_que_existen() -> None:
    """S6-C1 (S6-D25, S6-D75): `attachments.attachments` es requerida, auditada, con sujeto
    `owner_id`; `__audit_exclude__` nombra `filename_random` y `key_id`, y todo nombre excluido
    es una columna mapeada del modelo (un nombre inexistente ocultaría un dato por error)."""
    from sqlalchemy.orm import class_mapper

    tabla = "attachments.attachments"
    assert tabla in REQUIRED_AUDITED_TABLES_V01 and tabla not in PENDING_AUDITED
    assert "attachments" in MODULES
    clase = _tablas_de_la_app()[tabla]
    assert getattr(clase, "__audited__", False) is True
    assert getattr(clase, "__audit_subject__", None) == "owner_id"
    assert tuple(clase.__audit_exclude__) == ("filename_random", "key_id")  # type: ignore[attr-defined]
    columnas = {a.key for a in class_mapper(clase).column_attrs}
    assert set(clase.__audit_exclude__) <= columnas  # type: ignore[attr-defined]
    assert tabla in AUDITABLE_TABLES


def test_ningun_modelo_declara_audit_exclude_con_columnas_inexistentes() -> None:
    """S6-D75: `__audit_exclude__` solo admite columnas existentes (en cualquier modelo)."""
    from sqlalchemy.orm import class_mapper

    malas = []
    for nombre, clase in _tablas_de_la_app().items():
        excluidas = getattr(clase, "__audit_exclude__", ())
        columnas = {a.key for a in class_mapper(clase).column_attrs}
        malas += [f"{nombre}.{c}" for c in excluidas if c not in columnas]
    assert malas == []


def test_crypto_keys_es_auditable_sin_ser_audited_y_el_tablero_no_la_lee() -> None:
    """S6-R1 (S6-D61, E5): `crypto.crypto_keys` entra en `AUDITABLE_TABLES` para que `GET /audit`
    liste la fila `update` de la rotación, pero el modelo NO es `__audited__` (la bitácora propia
    es `crypto_ops`; una rotación deja exactamente una fila, escrita por la puerta del router) y
    el tablero (`recent`) no la lee."""
    tablas = _tablas_de_la_app()
    assert "crypto.crypto_keys" in AUDITABLE_TABLES
    assert "crypto.crypto_keys" in EXCLUIDAS
    assert not getattr(tablas["crypto.crypto_keys"], "__audited__", False)
    assert "crypto.crypto_keys" in AUDIT_TABLES_EXCLUDED_FROM_RECENT
    assert "crypto.crypto_keys" not in RECENT_TABLES_ALLOWED


def test_push_subscriptions_es_requerida_declara_sujeto_y_excluye_endpoint_y_llaves() -> None:
    """S10-D2 (US-194; M-6): `members.push_subscriptions` es requerida y auditada con el socio como
    sujeto, y `__audit_exclude__` deja `endpoint`, `p256dh` y `auth` fuera de `before` y `after`
    (llaves en claro por N-09: nunca viajan a la auditoría)."""
    tabla = "members.push_subscriptions"
    assert tabla in REQUIRED_AUDITED_TABLES_V01 and tabla not in PENDING_AUDITED
    clase = _tablas_de_la_app()[tabla]
    assert getattr(clase, "__audited__", False) is True
    assert getattr(clase, "__audit_subject__", None) == "member_id"
    assert frozenset(clase.__audit_exclude__) == {"endpoint", "p256dh", "auth"}
