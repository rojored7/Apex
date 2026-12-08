"""`0049_members_push_subscriptions` (S10-D2, US-194; S10-D36; M-6, L-2). Rojo D2.

Padre `0048_results_reject`. Tabla `members.push_subscriptions`:
- comunes, `member_id` con FK a `members.members` `ON DELETE RESTRICT`, `endpoint`, `p256dh`,
  `auth` obligatorias, `user_agent`, `disabled_at` y `disabled_reason` opcionales;
- CHECK de forma del `endpoint` (la misma expresión que `valid_push_endpoint`), de las llaves, del
  motivo y `(disabled_at IS NULL) = (disabled_reason IS NULL)`;
- único parcial `uq_push_subscriptions_endpoint_live` e `ix_push_subscriptions_member_live`;
- sin triggers (datos vivos; la baja es lógica) y sin borrado desde la aplicación (grants).
`downgrade` borra la tabla.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.migrations._apoyo_notificaciones import (
    CHECK_VIOLATION,
    FOREIGN_KEY_VIOLATION,
    NOT_NULL_VIOLATION,
    SYSTEM_USER_ID,
    TIMESTAMPTZ,
    UNIQUE_VIOLATION,
    columnas,
    consultar,
    existe,
    insert,
    resultados,
)

REVISION = "0049_members_push_subscriptions"
PADRE = "0048_results_reject"
TABLA = "members.push_subscriptions"
COLUMNAS = {
    "id": ("uuid", "NO"),
    "created_at": (TIMESTAMPTZ, "NO"),
    "updated_at": (TIMESTAMPTZ, "NO"),
    "created_by": ("uuid", "NO"),
    "member_id": ("uuid", "NO"),
    "endpoint": ("text", "NO"),
    "p256dh": ("text", "NO"),
    "auth": ("text", "NO"),
    "user_agent": ("text", "YES"),
    "disabled_at": (TIMESTAMPTZ, "YES"),
    "disabled_reason": ("text", "YES"),
}
BUENO = "https://fcm.googleapis.com/fcm/send/abc"
P256DH = "B" + "p" * 86
AUTH = "a" * 22
UNICO = "uq_push_subscriptions_endpoint_live"


def _socio() -> dict[str, object]:
    return {
        "id": uuid4(),
        "created_by": SYSTEM_USER_ID,
        "first_name": "Ana",
        "last_name": "Prueba",
        "document": "apx1.k.A256GCM.n.c",
        "document_idx": uuid4().hex,
    }


def _suscripcion(member_id: object, **cambios: object) -> dict[str, object]:
    fila: dict[str, object] = {
        "id": uuid4(),
        "created_by": SYSTEM_USER_ID,
        "member_id": member_id,
        "endpoint": BUENO,
        "p256dh": P256DH,
        "auth": AUTH,
    }
    fila.update(cambios)
    return fila


def _escenario(*filas: dict[str, object]):  # type: ignore[no-untyped-def]
    socio = _socio()
    pasos = [insert_members(socio)]
    for f in filas:
        pasos.append(insert_push({**f, "member_id": socio["id"]}))
    return pasos


def insert_members(fila: dict[str, object]):  # type: ignore[no-untyped-def]
    sql, args = insert("x", fila)
    return sql.replace("notifications.x", "members.members"), args


def insert_push(fila: dict[str, object]):  # type: ignore[no-untyped-def]
    sql, args = insert("x", fila)
    return sql.replace("notifications.x", TABLA), args


@pytest.fixture
def base(alembic_config: Config, migrated_database: str) -> str:
    scripts = ScriptDirectory.from_config(alembic_config)
    if scripts.get_revision(REVISION) is None:
        pytest.fail(f"no existe la revisión {REVISION}")
    return migrated_database


def test_cuelga_de_0048_y_esta_en_la_cadena_de_head(alembic_config: Config) -> None:
    assert len(REVISION) <= 32
    scripts = ScriptDirectory.from_config(alembic_config)
    revision = scripts.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PADRE
    (head,) = scripts.get_heads()
    assert REVISION in {r.revision for r in scripts.iterate_revisions(head, "base")}


def test_columnas_exactas(base: str) -> None:
    assert columnas(base, TABLA) == COLUMNAS


def test_fk_a_members_con_restrict_e_indices(base: str) -> None:
    (fk,) = consultar(
        base,
        "SELECT confrelid::regclass::text AS destino, confdeltype::text AS borrado "
        "FROM pg_constraint WHERE conrelid = to_regclass($1) AND contype = 'f'",
        TABLA,
    )
    assert fk["destino"] == "members.members" and fk["borrado"] == "r"
    indices = {
        r["indexname"]: r["indexdef"]
        for r in consultar(
            base,
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'members' "
            "AND tablename = 'push_subscriptions'",
        )
    }
    assert "UNIQUE" in indices[UNICO] and "(endpoint)" in indices[UNICO]
    assert "disabled_at IS NULL" in indices[UNICO]
    vivo = indices["ix_push_subscriptions_member_live"]
    assert "(member_id)" in vivo and "disabled_at IS NULL" in vivo


def test_solo_tiene_el_trigger_de_no_revivir_de_0059(base: str) -> None:
    """`0049` no creó triggers; `0059` (DB-M3) suma `push_subscriptions_no_revive` y nada más."""
    filas = consultar(
        base,
        "SELECT tgname FROM pg_trigger WHERE tgrelid = to_regclass($1) AND NOT tgisinternal",
        TABLA,
    )
    assert [f["tgname"] for f in filas] == ["push_subscriptions_no_revive"]


def test_una_suscripcion_valida_entra(base: str) -> None:
    assert resultados(base, [_escenario(_suscripcion(None))]) == [("", None)]


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://fcm.googleapis.com@x/",
        "https://x\\@fcm.googleapis.com/y",
        "https://fcm.googleapis.com./x",
        "https://.fcm.googleapis.com/x",
        "https://a..push.apple.com/x",
        "https://fcm.googleapis.com:443/x",
        "https://fcm.googleapis.cóm/x",
        "https://fcm.googleapis.com/a b",
        "https://FCM.googleapis.com/x",
        "https://fcm.googleapis.com/",
        "https://fcm.googleapis.com/x\n",
        "https://fcm.googleapis.com/" + "a" * 2048,
    ],
)
def test_el_check_rechaza_la_forma_del_endpoint(base: str, endpoint: str) -> None:
    salida = resultados(base, [_escenario(_suscripcion(None, endpoint=endpoint))])
    assert salida == [(CHECK_VIOLATION, "ck_push_subscriptions_endpoint_form")]


@pytest.mark.parametrize(
    ("campo", "valor", "check"),
    [
        ("p256dh", "corta", "ck_push_subscriptions_p256dh_form"),
        ("p256dh", "B" * 85 + "+/", "ck_push_subscriptions_p256dh_form"),
        ("p256dh", "B" * 101, "ck_push_subscriptions_p256dh_form"),
        ("auth", "a" * 15, "ck_push_subscriptions_auth_form"),
        ("auth", "a" * 21 + "=", "ck_push_subscriptions_auth_form"),
        ("user_agent", "u" * 201, "ck_push_subscriptions_user_agent"),
        ("disabled_reason", "otro", "ck_push_subscriptions_disabled_reason"),
    ],
)
def test_el_check_rechaza_llaves_agente_y_motivo(
    base: str, campo: str, valor: str, check: str
) -> None:
    extra: dict[str, object] = {campo: valor}
    salida = resultados(base, [_escenario(_suscripcion(None, **extra))])
    assert salida[0][0] == CHECK_VIOLATION and salida[0][1] in {
        check,
        "ck_push_subscriptions_disabled_pair",
    }


def test_disabled_at_y_disabled_reason_van_juntos(base: str) -> None:
    solo_motivo = _suscripcion(None, disabled_reason="member")
    ahora = consultar(base, "SELECT now() AS t")[0]["t"]
    solo_fecha = _suscripcion(None, disabled_at=ahora)
    ambos = _suscripcion(None, disabled_at=ahora, disabled_reason="gone")
    salida = resultados(base, [_escenario(solo_motivo), _escenario(solo_fecha), _escenario(ambos)])
    assert salida == [
        (CHECK_VIOLATION, "ck_push_subscriptions_disabled_pair"),
        (CHECK_VIOLATION, "ck_push_subscriptions_disabled_pair"),
        ("", None),
    ]


def test_el_unico_parcial_impide_dos_vivas_pero_admite_bajas(base: str) -> None:
    ahora = consultar(base, "SELECT now() AS t")[0]["t"]
    socio = _socio()
    dos_vivas = [
        insert_members(socio),
        insert_push(_suscripcion(socio["id"])),
        insert_push(_suscripcion(socio["id"])),
    ]
    con_bajas = [
        insert_members(socio),
        insert_push(_suscripcion(socio["id"], disabled_at=ahora, disabled_reason="replaced")),
        insert_push(_suscripcion(socio["id"], disabled_at=ahora, disabled_reason="gone")),
        insert_push(_suscripcion(socio["id"])),
    ]
    assert resultados(base, [dos_vivas, con_bajas]) == [(UNIQUE_VIOLATION, UNICO), ("", None)]


def test_obligatorias_y_fk(base: str) -> None:
    sin_auth = _suscripcion(None)
    del sin_auth["auth"]
    huerfana = [insert_push(_suscripcion(uuid4()))]
    salida = resultados(base, [_escenario(sin_auth), huerfana])
    assert salida[0][0] == NOT_NULL_VIOLATION and salida[1][0] == FOREIGN_KEY_VIOLATION


def test_ciclo_downgrade_upgrade(alembic_config: Config, base: str) -> None:
    try:
        command.downgrade(alembic_config, PADRE)
        assert not existe(base, TABLA)
    finally:
        command.upgrade(alembic_config, "head")
    assert existe(base, TABLA)
