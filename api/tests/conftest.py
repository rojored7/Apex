"""Infraestructura de pruebas del api (US-012, T8; kit HTTP de S2-B1).

- `test_database_url`: `TEST_DATABASE_URL` (servicio `db_test`). Falla, no se salta,
  si no está definida (CRITICA-2 N-1).
- `migrated_database`: corre `alembic upgrade head` una vez por corrida.
- `engine`: engine async por prueba.
- `session`: una conexión en transacción externa y un savepoint por prueba; todo se
  revierte al terminar, así dos pruebas nunca ven las filas de la otra.

Kit de S2-B1 (plan del Sprint 2, sección 2; S2-D19 y E6):
- `proveedor_local`, `sin_llaves`, `bus_listo`: el bus listo dentro del savepoint (antes en
  `tests/crypto/conftest.py`).
- `reloj`: `FrozenClock` en `2026-10-21T15:00:00Z` vía `set_clock`; se restaura al salir.
- `argon2_rapido` y `seguridad`: argon2 con parámetros mínimos y llaves JWT de la sesión.
- `cargador_real`: registra `auth.service.load_active_principal` y al salir vuelve a
  `principal_double`.
- `app_http`: `httpx.AsyncClient` sobre `create_app(...)` sin lifespan; `get_session` cede la
  `session` de la prueba y hace commit (libera el savepoint) o rollback al salir. Una sola
  petición a la vez: todas comparten la misma sesión.
- `usuario_real` (fábrica) y `cabeceras(usuario)`: usuario real en `auth.users` con
  `hash_password` y access token real; cabeceras con `Bearer` y `Origin` del front.
- `dos_sesiones`: dos `AsyncSession` con commit real (concurrencia); al salir borra lo que
  dejaron en `settings.settings_sections`, `payments.payments` (S3-B3), `memberships.memberships`
  (S3-B1), `members.members` (S2-B7) y `plans.plans` (S2-B9), los usuarios `@test.apex` con
  sus refresh y tokens de un solo uso, y la cola que agregaron a `audit.audit_log`
  (`limpiar_tras_dos_sesiones`).

Kit de S2-B2 (plan del Sprint 2, sección 2, bloque B2; E7 y E9):
- Al importarse corre `load_module_services()` ANTES de importar y registrar
  `principal_double`: los services se suscriben al bus y el doble queda registrado al final.
- `restaurar_bus` (autouse): foto `{tipo: list(handlers)}` del bus y restauración al salir; la
  prueba que necesita un bus vacío lo vacía ella misma.
- `reset_rate_limit` (autouse): `ratelimit.reset_store()` antes y después de cada prueba.
- `capturar_eventos(*tipos)`: suscribe un capturador y al salir quita solo el suyo.
- `sleeper_nulo`: espía que reemplaza la espera del piso de login (S2-D39) sin dormir.
- `api_prueba` (la app de `app_http`) y `cliente_desde(ip)`: un cliente con otra IP de socket.

Kit de S3-B7 (plan del Sprint 3, sección 2, bloque B7):
- `contador_de_consultas`: un `ContadorDeConsultas` escuchando `before_cursor_execute` del
  motor de la prueba (`engine`: lo comparten `session`, `app_http` y `dos_sesiones`) durante
  toda la prueba; ignora `SAVEPOINT`, `RELEASE` y `ROLLBACK TO` (los de la fixture `session`).
  `with contador.midiendo():` vacía lo anotado al entrar; `contador.de("plans.plans")` cuenta las
  sentencias que nombran esa tabla (como palabra completa: `memberships.memberships` no cuenta
  `memberships.membership_freezes`). Lo usan las aserciones "una consulta por servicio vecino
  por página" de B7, B8, B9 y B11.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.cli import init_keys_files, key_paths_in
from app.core import db, events, ratelimit
from app.core.audit import AuditEntry, install_audit_listeners
from app.core.clock import FrozenClock, reset_clock, set_clock
from app.core.config import Settings, load_settings
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import envelope
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.oplog import install_oplog_listeners
from app.core.crypto.provider import configure_provider
from app.core.crypto.types import install_crypto_type_listeners
from app.core.events import DomainEvent
from app.core.security import (
    PrincipalLoader,
    configure_password_hasher,
    configure_security,
    create_access_token,
    register_principal_loader,
)
from app.main import load_module_services
from tests.factories.triggers import disable_user_sql, rearm_always_sql

# E7/E9: los services se importan (y suscriben sus handlers) antes de cualquier foto del bus y
# antes de registrar el doble; así `register_principal_loader(principal_double)` queda último.
load_module_services()

from tests.core._apoyo_conexion import barrer_roles_huerfanos  # noqa: E402
from tests.core._principal_double import principal_double  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]

# US-016: los listeners de auditoría viven en la clase Session; en el api los instala
# create_app y aquí se instalan una vez para toda la suite.
install_audit_listeners()
install_oplog_listeners()  # US-029: igual que create_app
install_crypto_type_listeners()  # US-028: igual que create_app
# US-034 (M-2): el arranque exige un PrincipalLoader; hasta que auth registre el real
# (US-041), las pruebas usan este doble, que cada prueba puebla con `principal_double`.
register_principal_loader(principal_double)

# Instante fijo de las pruebas (plan del Sprint 2, sección 2).
T0 = datetime(2026, 10, 21, 15, 0, 0, tzinfo=UTC)
# Contraseña de los usuarios de prueba: cumple la política (12+ y no común).
CLAVE_PRUEBA = "Zanahoria-Lunar-42x"
# Parámetros de argon2 por defecto de `Settings`: los restaura `argon2_rapido`.
ARGON2_PRODUCCION = (3, 65536, 4)


def alembic_config_for(url: str) -> Config:
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        pytest.fail(
            "TEST_DATABASE_URL no está definida: las pruebas exigen el PostgreSQL 16 de prueba "
            "(db_test de infra/compose.dev.yml); no se saltan."
        )
    assert url.startswith("postgresql+asyncpg://"), url
    if not es_base_de_prueba(url):
        # LOW L9 de la revisión Python: `LIMPIEZA_DE_SESION` y `dos_sesiones` borran tablas
        # enteras; nunca contra una base que no sea la de prueba.
        pytest.fail("TEST_DATABASE_URL debe apuntar a una base cuyo nombre contenga 'test'.")
    return url


def es_base_de_prueba(url: str) -> bool:
    """Pura: el nombre de la base (el camino del DSN) contiene `test`."""
    return "test" in urlsplit(url).path.lstrip("/").lower()


@pytest.fixture(scope="session")
def claves_prueba(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Directorio con KEK, llave de firma y par JWT creados por `init-keys` (US-023)."""
    directorio = tmp_path_factory.mktemp("keys")
    init_keys_files(key_paths_in(directorio))
    return directorio


@pytest.fixture
def settings_prueba(tmp_path: Path, migrated_database: str, claves_prueba: Path) -> Settings:
    """`Settings` completa apuntando a `db_test` y a llaves reales, sin tocar el `.env` real."""
    rutas = key_paths_in(claves_prueba)
    test_database_url = migrated_database  # garantiza la base migrada y limpia de otras sesiones
    env = tmp_path / ".env"
    env.write_text(
        f"DATABASE_URL={test_database_url}\n"
        f"JWT_PRIVATE_KEY_PATH={rutas.jwt_private}\n"
        "CRYPTO_PROVIDER=local\n"
        f"CRYPTO_LOCAL_KEK_PATH={rutas.kek}\n"
        f"CRYPTO_LOCAL_SIGNING_KEY_PATH={rutas.signing_key}\n"
        "UPLOADS_DIR=/data/uploads\n"
        'CORS_ORIGINS=["http://localhost"]\n'
        "LOG_LEVEL=INFO\n"
        "ENV=dev\n"
        "MIGRATE_ON_STARTUP=true\n",
        encoding="utf-8",
    )
    return load_settings(env_file=env)


# S6-E1 (US-153): los dos modos de despliegue. `settings_lan()` y `settings_dominio()` devuelven una
# `Settings` ya coherente con su modo a partir de una base (por omisión una sin base de datos); se
# arman con `model_copy(update=...)`, que no valida: sirven también para probar los valores malos.
DOMINIO_PRUEBA = "apex.example.com"
ORIGEN_DOMINIO_PRUEBA = f"https://{DOMINIO_PRUEBA}"


@pytest.fixture
def settings_sin_base(tmp_path: Path, claves_prueba: Path) -> Settings:
    """`Settings` de desarrollo que no toca la base de datos (para pruebas puras de origen)."""
    rutas = key_paths_in(claves_prueba)
    env = tmp_path / ".env.origen"
    env.write_text(
        "DATABASE_URL=postgresql+asyncpg://apex:clave-secreta@db:5432/apex\n"
        f"JWT_PRIVATE_KEY_PATH={rutas.jwt_private}\nCRYPTO_PROVIDER=local\n"
        f"CRYPTO_LOCAL_KEK_PATH={rutas.kek}\nCRYPTO_LOCAL_SIGNING_KEY_PATH={rutas.signing_key}\n"
        'UPLOADS_DIR=/data/uploads\nCORS_ORIGINS=["http://localhost"]\nENV=dev\n',
        encoding="utf-8",
    )
    return load_settings(env_file=env)


SettingsDeModo = Callable[..., Settings]


@pytest.fixture
def settings_lan(settings_sin_base: Settings) -> SettingsDeModo:
    """`settings_lan(base=None, **cambios)`: sin `APEX_DOMAIN`, `FRONT_BASE_URL` en http, la
    cookie sin `Secure` y `CORS_ORIGINS` con el origen del front."""

    def crear(base: Settings | None = None, **cambios: Any) -> Settings:
        valores: dict[str, Any] = {
            "APEX_DOMAIN": None,
            "ALLOW_DOMAIN_PORT": False,
            "FRONT_BASE_URL": "http://localhost",
            "CORS_ORIGINS": ["http://localhost"],
            "COOKIE_SECURE": False,
            "ALLOW_INSECURE_COOKIE": False,
            **cambios,
        }
        return (base or settings_sin_base).model_copy(update=valores)

    return crear


@pytest.fixture
def settings_dominio(settings_sin_base: Settings) -> SettingsDeModo:
    """`settings_dominio(base=None, **cambios)`: `APEX_DOMAIN=apex.example.com`, front en https,
    cookie `Secure`, sin `CORS_ORIGINS` ni `ALLOW_INSECURE_COOKIE`."""

    def crear(base: Settings | None = None, **cambios: Any) -> Settings:
        valores: dict[str, Any] = {
            "APEX_DOMAIN": DOMINIO_PRUEBA,
            "ALLOW_DOMAIN_PORT": False,
            "FRONT_BASE_URL": ORIGEN_DOMINIO_PRUEBA,
            "CORS_ORIGINS": [],
            "COOKIE_SECURE": True,
            "ALLOW_INSECURE_COOKIE": False,
            **cambios,
        }
        return (base or settings_sin_base).model_copy(update=valores)

    return crear


@pytest.fixture(scope="session")
def alembic_config(test_database_url: str) -> Config:
    return alembic_config_for(test_database_url)


# Llaves `retired` que crea `tests/attachments/_apoyo.py::llave_retirada` (la FK de `0025` las
# exige);
# van después de los adjuntos (FK RESTRICT). Solo la clase de prueba: no toca las llaves del bus.
LIMPIAR_LLAVES_DE_ADJUNTO = (
    disable_user_sql("crypto.crypto_keys"),
    "DELETE FROM crypto.crypto_keys WHERE data_class = 'prueba.adjunto'",
    rearm_always_sql("crypto.crypto_keys"),
)

LIMPIAR_LLAVES = (
    disable_user_sql("crypto.crypto_keys"),
    "DELETE FROM crypto.crypto_keys",
    rearm_always_sql("crypto.crypto_keys"),
)

# `settings.settings_sections` nace en `0005_settings` (S2-B1). Mientras no exista (Rojo de
# B1) la limpieza no la toca, para no romper el resto de la suite.
LIMPIAR_SETTINGS = (
    "DO $$ BEGIN IF to_regclass('settings.settings_sections') IS NOT NULL THEN "
    "DELETE FROM settings.settings_sections; END IF; END $$"
)

# S2-B2: lo que una prueba con commit real (`dos_sesiones`, CLI) o una corrida cortada haya
# dejado en `auth`. Nunca toca al usuario técnico ni a cuentas fuera del dominio de prueba.
LIMPIAR_AUTH = (
    "DELETE FROM auth.refresh_tokens",
    "DELETE FROM auth.one_time_tokens",
    "DELETE FROM auth.users WHERE (email LIKE '%@test.apex' OR role = 'member') AND id <> "
    "'00000000-0000-0000-0000-000000000001'",
)

# S5-B6 (D24): avisos, reglas y plantillas que una prueba con commit real o una corrida cortada
# hayan dejado, EN ESE ORDEN (los avisos apuntan a reglas y a membresías por FK; las reglas, a
# plantillas) y antes de pagos y membresías. `notifications.notifications` nace en B7: la
# limpieza tolera que no exista (`to_regclass`) y no hace falta tocarla de nuevo entonces.


def _borrar_si_existe(tabla: str) -> str:
    return (
        f"DO $$ BEGIN IF to_regclass('notifications.{tabla}') IS NOT NULL THEN "  # noqa: S608
        f"DELETE FROM notifications.{tabla}; END IF; END $$"
    )


LIMPIAR_NOTIFICATIONS = tuple(
    _borrar_si_existe(t) for t in ("notifications", "notification_rules", "notification_templates")
)

# S5-B5 (D31): las preferencias de canal que una prueba con commit real o una corrida cortada hayan
# dejado; se borran ANTES que los socios (FK `ON DELETE RESTRICT`). `members.member_channel_
# preferences` nace en `0016`; sin triggers: un `DELETE` directo basta.
LIMPIAR_CHANNEL_PREFS = (
    "DO $$ BEGIN IF to_regclass('members.member_channel_preferences') IS NOT NULL THEN "
    "DELETE FROM members.member_channel_preferences; END IF; END $$"
)

# S10-D2 (US-194): las suscripciones push que una prueba con commit real o una corrida cortada hayan
# dejado; se borran ANTES que los socios (FK `ON DELETE RESTRICT`). `members.push_subscriptions`
# nace en `0049`; sin triggers: un `DELETE` directo basta (la baja de la aplicación es lógica).
LIMPIAR_PUSH_SUBSCRIPTIONS = (
    "DO $$ BEGIN IF to_regclass('members.push_subscriptions') IS NOT NULL THEN "
    "DELETE FROM members.push_subscriptions; END IF; END $$"
)

# S2-B7: los socios que una prueba con commit real (`dos_sesiones`) o una corrida cortada hayan
# dejado. `members.members` nace en `0006_members`: mientras no exista (Rojo de B7) no se toca.
LIMPIAR_MEMBERS = (
    "DO $$ BEGIN IF to_regclass('members.members') IS NOT NULL THEN "
    "DELETE FROM members.members; END IF; END $$"
)

# S2-B9: los planes que una prueba con commit real (`dos_sesiones`) o una corrida cortada hayan
# dejado. `plans.plans` nace en `0007_plans`: mientras no exista (Rojo de B9) no se toca.
LIMPIAR_PLANS = (
    "DO $$ BEGIN IF to_regclass('plans.plans') IS NOT NULL THEN "
    "DELETE FROM plans.plans; END IF; END $$"
)

# S3-B1 (D30, S3-D48, E1): las membresías que una prueba con commit real (`dos_sesiones`) o una
# corrida cortada hayan dejado. `memberships.memberships` nace en `0008_memberships`: mientras no
# exista (Rojo de B1) no se toca. Sus triggers rechazan `DELETE` (S3-D48): se apagan, se borra y se
# vuelven a encender UNO POR UNO con `ENABLE ALWAYS` (S3-D49). Nunca `ENABLE TRIGGER USER`: dejaría
# `tgenabled = 'O'` y `session_replication_role = replica` los saltaría
# (`tests/migrations/test_triggers_siempre_activos.py`).
# S3-B2 (E1, S3-D48): las congelaciones se borran PRIMERO (FK a la membresía), con la misma regla:
# apagar, borrar y encender por nombre con `ENABLE ALWAYS`. `membership_freezes` nace en
# `0009_membership_freezes`: mientras no exista (Rojo de B2) no se toca.
TRIGGERS_DE_MEMBERSHIPS = (
    "memberships_guard_identity",
    "memberships_forbid_delete",
    "memberships_forbid_truncate",
)
TRIGGERS_DE_CONGELACIONES = (
    "membership_freezes_append_only",
    "membership_freezes_forbid_truncate",
)
LIMPIAR_MEMBERSHIPS = (
    "DO $$ BEGIN IF to_regclass('memberships.membership_freezes') IS NOT NULL THEN "
    "ALTER TABLE memberships.membership_freezes DISABLE TRIGGER USER; "
    "DELETE FROM memberships.membership_freezes; "
    "ALTER TABLE memberships.membership_freezes "
    "ENABLE ALWAYS TRIGGER membership_freezes_append_only; "
    "ALTER TABLE memberships.membership_freezes "
    "ENABLE ALWAYS TRIGGER membership_freezes_forbid_truncate; "
    "END IF; "
    "IF to_regclass('memberships.memberships') IS NOT NULL THEN "
    "ALTER TABLE memberships.memberships DISABLE TRIGGER USER; "
    "DELETE FROM memberships.memberships; "
    "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_guard_identity; "
    "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_forbid_delete; "
    "ALTER TABLE memberships.memberships ENABLE ALWAYS TRIGGER memberships_forbid_truncate; "
    "END IF; END $$"
)

# S3-B3 (D30, E1): los pagos que una prueba con commit real (`dos_sesiones`) o una corrida cortada
# hayan dejado; se borran ANTES que las membresías. `payments.payments` nace en `0010_payments`:
# mientras no exista (Rojo de B3) no se toca. Sus triggers de inmutabilidad llegan en
# `0011_payments_immutability` (B4): mientras no existan, cada `ENABLE ALWAYS` va bajo su propia
# guarda en `pg_trigger` (si no, el `ALTER TABLE` fallaría por trigger inexistente). Nunca
# `ENABLE TRIGGER USER` (S3-D49, `tests/migrations/test_triggers_siempre_activos.py`).
TRIGGERS_DE_PAGOS = ("payments_forbid_mutation", "payments_forbid_truncate")
LIMPIAR_PAYMENTS = (
    "DO $$ BEGIN IF to_regclass('payments.payments') IS NOT NULL THEN "
    "ALTER TABLE payments.payments DISABLE TRIGGER USER; "
    "DELETE FROM payments.payments; "
    # PL7 de la revisión de Fase 4 del Sprint 3: sin guarda por trigger; si `0011` no los
    # instalara, el `ALTER` falla y lo deja a la vista.
    "ALTER TABLE payments.payments ENABLE ALWAYS TRIGGER payments_forbid_mutation; "
    "ALTER TABLE payments.payments ENABLE ALWAYS TRIGGER payments_forbid_truncate; "
    "END IF; END $$"
)

# S4A-B1 (S4A-D70): las corridas que el worker, la CLI o una prueba con commit real hayan dejado en
# `worker.job_runs`. La tabla nace en `0012_worker_job_runs`: mientras no exista (Rojo de B1) no se
# toca. No tiene triggers (S4A-D38): un `DELETE` directo basta.
LIMPIAR_JOB_RUNS = (
    "DO $$ BEGIN IF to_regclass('worker.job_runs') IS NOT NULL THEN "
    "DELETE FROM worker.job_runs; END IF; END $$"
)

# S4A-B3 (S4A-D70): las verificaciones que una prueba con commit real, la CLI o una tarea 202 hayan
# dejado en `audit.verifications`; se borran ANTES que `audit.audit_log` en las tres limpiezas. La
# tabla nace en `0013_audit_verifications`: mientras no exista (Rojo de B3) no se toca. Sus triggers
# rechazan `DELETE`: se apagan, se borra y se vuelven a encender UNO POR UNO con `ENABLE ALWAYS`
# (S3-D49), cada uno bajo su guarda en `pg_trigger` mientras `0013` no exista. Nunca
# `ENABLE TRIGGER USER` (`tests/migrations/test_triggers_siempre_activos.py`).
TRIGGERS_DE_VERIFICATIONS = ("verifications_forbid_mutation", "verifications_forbid_truncate")
LIMPIAR_VERIFICATIONS = (
    "DO $$ BEGIN IF to_regclass('audit.verifications') IS NOT NULL THEN "
    "ALTER TABLE audit.verifications DISABLE TRIGGER USER; "
    "DELETE FROM audit.verifications; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'verifications_forbid_mutation') THEN "
    "ALTER TABLE audit.verifications ENABLE ALWAYS TRIGGER verifications_forbid_mutation; "
    "END IF; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'verifications_forbid_truncate') THEN "
    "ALTER TABLE audit.verifications ENABLE ALWAYS TRIGGER verifications_forbid_truncate; "
    "END IF; "
    "END IF; END $$"
)

# S6-A1 (S6-D7): las firmas que una prueba con commit real, `sign_audit` o una corrida cortada hayan
# dejado en `audit.signatures`; se borran ANTES que `audit.audit_log` y que `crypto.crypto_keys`.
# La tabla nace en `0021_audit_signatures`: mientras no exista (Rojo de A1) no se toca. Sus triggers
# rechazan `DELETE`: se apagan, se borra y se vuelven a encender UNO POR UNO con `ENABLE ALWAYS`.
TRIGGERS_DE_SIGNATURES = ("signatures_forbid_mutation", "signatures_forbid_truncate")
LIMPIAR_SIGNATURES = (
    "DO $$ BEGIN IF to_regclass('audit.signatures') IS NOT NULL THEN "
    "ALTER TABLE audit.signatures DISABLE TRIGGER USER; "
    "DELETE FROM audit.signatures; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'signatures_forbid_mutation') THEN "
    "ALTER TABLE audit.signatures ENABLE ALWAYS TRIGGER signatures_forbid_mutation; "
    "END IF; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'signatures_forbid_truncate') THEN "
    "ALTER TABLE audit.signatures ENABLE ALWAYS TRIGGER signatures_forbid_truncate; "
    "END IF; "
    "END IF; END $$"
)

# S10-G2 (S10-D56): las firmas de respaldo que una prueba con commit real o `backup_sign` hayan
# dejado en `crypto.backup_signatures`; se borran ANTES que las llaves (FK `key_id`). La tabla nace
# en `0053_crypto_backup_signatures`: sin ella no se toca. Sus triggers rechazan `DELETE`: se apagan
# con `DISABLE TRIGGER USER`, se borra y se rearman UNO POR UNO con `ENABLE ALWAYS`.
TRIGGERS_DE_BACKUP_SIGNATURES = (
    "backup_signatures_forbid_mutation",
    "backup_signatures_forbid_truncate",
)
LIMPIAR_BACKUP_SIGNATURES = (
    "DO $$ BEGIN IF to_regclass('crypto.backup_signatures') IS NOT NULL THEN "
    "ALTER TABLE crypto.backup_signatures DISABLE TRIGGER USER; "
    "DELETE FROM crypto.backup_signatures; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'backup_signatures_forbid_mutation') THEN "
    "ALTER TABLE crypto.backup_signatures ENABLE ALWAYS TRIGGER "
    "backup_signatures_forbid_mutation; "
    "END IF; "
    "IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'backup_signatures_forbid_truncate') THEN "
    "ALTER TABLE crypto.backup_signatures ENABLE ALWAYS TRIGGER "
    "backup_signatures_forbid_truncate; "
    "END IF; "
    "END IF; END $$"
)

# `audit.signatures.key_id` es FK a `crypto_keys` (S6-A1): las firmas van antes que las llaves.
LIMPIAR_LLAVES = (LIMPIAR_SIGNATURES, LIMPIAR_BACKUP_SIGNATURES, *LIMPIAR_LLAVES)

# S6-C1 (S6-D25): los adjuntos que una prueba con commit real (`dos_sesiones`), la CLI o una corrida
# cortada hayan dejado en `attachments.attachments`. La tabla nace en `0023_attachments`: mientras
# no exista (Rojo de C1) no se toca. Sus tres triggers rechazan `UPDATE` ajeno, `DELETE` y
# `TRUNCATE`: se apagan, se borra y se vuelven a encender UNO POR UNO con `ENABLE ALWAYS`
# (S3-D49). Nunca `ENABLE TRIGGER USER` (`tests/migrations/test_triggers_siempre_activos.py`).
TRIGGERS_DE_ATTACHMENTS = (
    "attachments_guard_update",
    "attachments_forbid_delete",
    "attachments_forbid_truncate",
)
LIMPIAR_ATTACHMENTS = (
    "DO $$ BEGIN IF to_regclass('attachments.attachments') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE attachments.attachments DISABLE TRIGGER USER; "
    "DELETE FROM attachments.attachments; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE attachments.attachments ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_ATTACHMENTS
    )
    + " END IF; END $$"
)

# S7-A2 (S7-D9): las franjas que una prueba con commit real (`dos_sesiones`), la CLI o una corrida
# cortada hayan dejado en `classes.class_slots`. La tabla nace en `0026_class_slots`: mientras no
# exista no se toca. Sus triggers rechazan `DELETE` y `TRUNCATE`: se apagan, se borra y se vuelven a
# encender UNO POR UNO con `ENABLE ALWAYS` (S3-D49). Nunca `ENABLE TRIGGER USER`.
TRIGGERS_DE_CLASS_SLOTS = ("class_slots_forbid_delete", "class_slots_forbid_truncate")
LIMPIAR_CLASS_SLOTS = (
    "DO $$ BEGIN IF to_regclass('classes.class_slots') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE classes.class_slots DISABLE TRIGGER USER; "
    "DELETE FROM classes.class_slots; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE classes.class_slots ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_CLASS_SLOTS
    )
    + " END IF; END $$"
)

# S7-B1 (S7-D10, hallazgo 6): las sesiones que una prueba con commit real, la CLI, el job o una
# corrida cortada hayan dejado en `classes.class_sessions`. La tabla nace en `0027_class_sessions`:
# mientras no exista no se toca. Hace FK a `class_slots` (RESTRICT): se borra ANTES. Su guarda
# (UPDATE) y sus dos triggers de borrado se apagan, se borra y se vuelven a encender UNO POR UNO
# con `ENABLE ALWAYS` (S3-D49). Nunca `ENABLE TRIGGER USER`.
TRIGGERS_DE_CLASS_SESSIONS = (
    "class_sessions_guard_update",
    "class_sessions_forbid_delete",
    "class_sessions_forbid_truncate",
)
# S7-C1 (hallazgo 6): `classes.attendance` (migración `0028_attendance`) hace FK RESTRICT a las
# sesiones: se borra PRIMERO, dentro del mismo bloque que las sesiones (un solo statement), con sus
# tres triggers apagados y vueltos a `ENABLE ALWAYS` UNO POR UNO. Mientras no exista, no se toca.
TRIGGERS_DE_ATTENDANCE = (
    "attendance_guard_update",
    "attendance_forbid_delete",
    "attendance_forbid_truncate",
)
_BORRAR_ATTENDANCE = (
    "IF to_regclass('classes.attendance') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE classes.attendance DISABLE TRIGGER USER; "
    "DELETE FROM classes.attendance; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE classes.attendance ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_ATTENDANCE
    )
    + " END IF; "
)
LIMPIAR_ATTENDANCE = "DO $$ BEGIN " + _BORRAR_ATTENDANCE + "END $$"
LIMPIAR_CLASS_SESSIONS = (
    "DO $$ BEGIN "  # noqa: S608
    + _BORRAR_ATTENDANCE
    + "IF to_regclass('classes.class_sessions') IS NOT NULL THEN "
    "ALTER TABLE classes.class_sessions DISABLE TRIGGER USER; "
    "DELETE FROM classes.class_sessions; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE classes.class_sessions ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_CLASS_SESSIONS
    )
    + " END IF; END $$"
)

# S8-A1 (S8-D5): los movimientos que una prueba con commit real (`dos_sesiones`), la CLI o una
# corrida cortada hayan dejado en `wods.movements`. La tabla nace en `0032_wods_movements`: mientras
# no exista no se toca. Sin FK: va ANTES que `classes.*`, que auth y que los socios (orden de FK de
# las tablas de `wods` y `results` que llegan en A2 a B1: `results.wod_results` primero, luego
# `wods.wod_movements`, `wods.wods`, `wods.benchmarks` y por último `wods.movements`). Sus triggers
# rechazan `DELETE` y `TRUNCATE`: se apagan, se borra y se vuelven a encender UNO POR UNO con
# `ENABLE ALWAYS` (S3-D49). Nunca `ENABLE TRIGGER USER`.
TRIGGERS_DE_MOVEMENTS = ("movements_forbid_delete", "movements_forbid_truncate")
LIMPIAR_MOVEMENTS = (
    "DO $$ BEGIN IF to_regclass('wods.movements') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE wods.movements DISABLE TRIGGER USER; "
    "DELETE FROM wods.movements; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE wods.movements ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_MOVEMENTS
    )
    + " END IF; END $$"
)

# S8-A3 (S8-D7): los WODs y sus movimientos que una prueba con commit real haya dejado. Nacen en
# `0034` y `0035`. `wod_movements` (sin triggers de guarda) va primero; `wods.wods` apaga sus
# triggers y los rearma UNO POR UNO con `ENABLE ALWAYS` (S3-D49). Ambos, antes que benchmarks,
# movimientos y `classes.*` (las FK apuntan a ellos).
TRIGGERS_DE_WODS = ("wods_forbid_delete", "wods_forbid_truncate")
LIMPIAR_WODS = (
    "DO $$ BEGIN IF to_regclass('wods.wod_movements') IS NOT NULL THEN "  # noqa: S608
    "DELETE FROM wods.wod_movements; END IF; "
    "IF to_regclass('wods.wods') IS NOT NULL THEN "
    "ALTER TABLE wods.wods DISABLE TRIGGER USER; "
    "DELETE FROM wods.wods; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE wods.wods ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_WODS
    )
    + " END IF; END $$"
)

# S8-A2 (S8-D6): los benchmarks que una prueba con commit real o la CLI (`seed-benchmarks`) hayan
# dejado en `wods.benchmarks`. La tabla nace en `0033_wods_benchmarks`. Sin FK todavía (A3 la
# referencia desde `wods.wods`, que se limpia ANTES): va antes que `wods.movements` y que
# `classes.*`. Mismo patrón que los movimientos: triggers apagados y rearmados UNO POR UNO con
# `ENABLE ALWAYS` (S3-D49).
TRIGGERS_DE_BENCHMARKS = ("benchmarks_forbid_delete", "benchmarks_forbid_truncate")
LIMPIAR_BENCHMARKS = (
    "DO $$ BEGIN IF to_regclass('wods.benchmarks') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE wods.benchmarks DISABLE TRIGGER USER; "
    "DELETE FROM wods.benchmarks; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE wods.benchmarks ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_BENCHMARKS
    )
    + " END IF; END $$"
)

# S8-B1 (US-169, S8-D35): los resultados que una prueba con commit real haya dejado en
# `results.wod_results`. La tabla nace en `0036` y sus guardas en `0037`. Sin FK entre esquemas: va
# ANTES que los WODs, las sesiones, los socios y `auth`. Sus cinco triggers (incluido el diferido)
# se apagan, se borra y se rearman UNO POR UNO con `ENABLE ALWAYS` (S3-D49).
TRIGGERS_DE_WOD_RESULTS = (
    "wod_results_guard_insert",
    "wod_results_guard_update",
    "wod_results_forbid_delete",
    "wod_results_forbid_truncate",
    "wod_results_require_successor",
)
LIMPIAR_WOD_RESULTS = (
    "DO $$ BEGIN IF to_regclass('results.wod_results') IS NOT NULL THEN "  # noqa: S608
    "ALTER TABLE results.wod_results DISABLE TRIGGER USER; "
    "DELETE FROM results.wod_results; "
    + " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}') THEN "  # noqa: S608
        f"ALTER TABLE results.wod_results ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in TRIGGERS_DE_WOD_RESULTS
    )
    + " END IF; END $$"
)

# S9-A1 (US-178, S9-D18, P-CAT 4): las medidas que una prueba con commit real haya dejado en
# `athletes.body_metrics` (migración `0042`). Sin FK entre esquemas: va ANTES de la limpieza de las
# llaves y de los resultados. Sus cuatro triggers se apagan, se borra y se rearman UNO POR UNO con
# `ENABLE ALWAYS` (S3-D49).
TRIGGERS_DE_BODY_METRICS = (
    "body_metrics_guard_insert",
    "body_metrics_guard_update",
    "body_metrics_forbid_delete",
    "body_metrics_forbid_truncate",
)
TRIGGERS_DE_PERSONAL_RECORDS = (  # S9-B1 (0043)
    "personal_records_guard_insert",
    "personal_records_guard_update",
    "personal_records_forbid_delete",
    "personal_records_forbid_truncate",
)


def _limpiar_tabla_athletes(tabla: str, triggers: tuple[str, ...]) -> str:
    """Apaga los triggers de usuario de `tabla`, la vacía y los rearma UNO POR UNO con
    `ENABLE ALWAYS`. Si la tabla no existe (la prueba bajó la base) no hace nada."""
    rearmar = " ".join(
        f"IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = '{nombre}' "  # noqa: S608
        f"AND tgrelid = '{tabla}'::regclass) THEN "
        f"ALTER TABLE {tabla} ENABLE ALWAYS TRIGGER {nombre}; END IF;"
        for nombre in triggers
    )
    return (
        f"IF to_regclass('{tabla}') IS NOT NULL THEN "  # noqa: S608
        f"ALTER TABLE {tabla} DISABLE TRIGGER USER; DELETE FROM {tabla}; {rearmar} END IF;"
    )


# `personal_records` (S9-B1, P-CAT 4) y `body_metrics` (S9-A1): sin FK entre esquemas.
LIMPIAR_ATHLETES = (
    "DO $$ BEGIN "
    + _limpiar_tabla_athletes("athletes.personal_records", TRIGGERS_DE_PERSONAL_RECORDS)
    + " "
    + _limpiar_tabla_athletes("athletes.body_metrics", TRIGGERS_DE_BODY_METRICS)
    + " END $$"
)

LIMPIEZA_DE_SESION = (
    LIMPIAR_ATHLETES,  # S9-A1: antes que las llaves (sin FK)
    # Las llaves se envuelven con la KEK temporal de esta sesión: las de sesiones previas
    # no se abren. Solo en db_test y con los triggers apagados.
    *LIMPIAR_LLAVES,
    disable_user_sql("crypto.crypto_ops"),
    "DELETE FROM crypto.crypto_ops",
    rearm_always_sql("crypto.crypto_ops"),
    LIMPIAR_SIGNATURES,  # S6-A1: antes que audit_log
    LIMPIAR_VERIFICATIONS,  # S4A-D70 (plan del Sprint 4A, sección 2, B3): antes que audit_log
    disable_user_sql("audit.audit_log"),
    "DELETE FROM audit.audit_log",
    rearm_always_sql("audit.audit_log"),
    LIMPIAR_SETTINGS,  # E6: lo que `dos_sesiones` o una corrida cortada hayan confirmado
    LIMPIAR_WOD_RESULTS,  # S8-B1: resultados, antes que los WODs y las sesiones
    LIMPIAR_WODS,  # S8-A3: WODs y sus movimientos, antes que los catálogos a los que apuntan
    LIMPIAR_BENCHMARKS,  # S8-A2: catálogo de benchmarks (tras `wods.wods`)
    LIMPIAR_MOVEMENTS,  # S8-A1: catálogo de movimientos (sin FK), antes que `classes.*`
    LIMPIAR_CLASS_SESSIONS,  # S7-B1: sesiones, antes que las franjas (FK RESTRICT)
    LIMPIAR_CLASS_SLOTS,  # S7-A2: franjas, antes que auth (sin FK)
    *LIMPIAR_AUTH,
    *LIMPIAR_NOTIFICATIONS,  # S5-B6: antes que pagos y membresías (FK de B7)
    LIMPIAR_PAYMENTS,  # S3-B3 (sección 0 del plan del Sprint 3): antes que las membresías
    LIMPIAR_MEMBERSHIPS,  # S3-B1 (sección 0 del plan del Sprint 3): antes que socios y planes
    LIMPIAR_PUSH_SUBSCRIPTIONS,  # S10-D2: antes que los socios (FK RESTRICT)
    LIMPIAR_CHANNEL_PREFS,  # S5-B5: antes que los socios (FK RESTRICT)
    LIMPIAR_ATTACHMENTS,  # S6-C1 (S6-D25)
    LIMPIAR_MEMBERS,  # E6 y plan, sección 2 (B7)
    LIMPIAR_PLANS,  # E6 y plan, sección 2 (B9)
    LIMPIAR_JOB_RUNS,  # S4A-D70 (plan del Sprint 4A, sección 2, B1)
)


@pytest.fixture(scope="session")
def migrated_database(alembic_config: Config, test_database_url: str) -> str:
    command.upgrade(alembic_config, "head")

    async def limpiar() -> None:
        motor = create_async_engine(test_database_url, hide_parameters=True)
        try:
            async with motor.begin() as conn:
                for sql in LIMPIEZA_DE_SESION:
                    await conn.execute(text(sql))
            await barrer_roles_huerfanos(motor)  # S9-D47: roles de prueba de una corrida muerta
        finally:
            await motor.dispose()

    asyncio.run(limpiar())
    return test_database_url


@pytest.fixture
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    motor = create_async_engine(migrated_database, hide_parameters=True, echo=False)
    try:
        yield motor
    finally:
        await motor.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with engine.connect() as conexion:
        transaccion = await conexion.begin()
        fabrica = async_sessionmaker(
            bind=conexion, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        async with fabrica() as sesion:
            yield sesion
        await transaccion.rollback()


# Bus de criptografía (movidas desde tests/crypto/conftest.py; S2-D19) -----------------


@pytest.fixture
def proveedor_local(claves_prueba: Path) -> LocalFileProvider:
    rutas = key_paths_in(claves_prueba)
    return LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key)


@pytest.fixture
async def sin_llaves(session: AsyncSession) -> AsyncSession:
    """Tabla `crypto_keys` vacía dentro del savepoint de la prueba (se revierte)."""
    for sql in LIMPIAR_LLAVES:
        await session.execute(text(sql))
    configure_keyring(None)
    return session


@pytest.fixture
async def bus_listo(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> AsyncIterator[Keyring]:
    """`ensure_keys` sobre base vacía: DEK y llaves de índice creadas y keyring cargado."""
    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
    try:
        yield keyring
    finally:
        configure_keyring(None)


# Bus de eventos y límite de intentos (S2-B2; E7, riesgo 6.6) --------------------------------


@pytest.fixture(autouse=True)
def restaurar_bus() -> Iterator[None]:
    """Foto del bus antes de la prueba y restauración al salir (E7)."""
    foto = {tipo: list(handlers) for tipo, handlers in events._subscribers.items()}
    try:
        yield
    finally:
        events._subscribers.clear()
        events._subscribers.update(foto)


@pytest.fixture(autouse=True)
def _entorno_dev_para_la_envoltura(monkeypatch: pytest.MonkeyPatch) -> None:
    """PY-L4 (V7): `configured_wrap_alg` falla en producción si `Settings` no carga, y sin `ENV`
    se asume producción. Las pruebas que no arman un entorno completo son de desarrollo: solo
    cuando la prueba fija `ENV` en el entorno manda el valor real (p. ej. `test_envelope_kem`)."""
    real = envelope.is_production_env
    monkeypatch.setattr(
        envelope, "is_production_env", lambda: real() if "ENV" in os.environ else False
    )


@pytest.fixture(autouse=True)
def reset_rate_limit() -> Iterator[None]:
    """Almacenes del límite vacíos antes y después de cada prueba."""
    ratelimit.reset_store()
    try:
        yield
    finally:
        ratelimit.reset_store()


CapturarEventos = Callable[..., list[Any]]


@pytest.fixture
def capturar_eventos() -> Iterator[CapturarEventos]:
    """`recibidos = capturar_eventos(LoginAttempted, SessionsRevoked)`; quita solo lo suyo."""
    suscritos: list[tuple[type[DomainEvent], Any]] = []

    def capturar(*tipos: type[DomainEvent]) -> list[Any]:
        recibidos: list[Any] = []

        async def capturador(evento: DomainEvent, sesion: AsyncSession) -> None:
            recibidos.append(evento)

        for tipo in tipos:
            events.subscribe(tipo, capturador)
            suscritos.append((tipo, capturador))
        return recibidos

    try:
        yield capturar
    finally:
        for tipo, capturador in suscritos:
            handlers = events._subscribers.get(tipo, [])
            if capturador in handlers:
                handlers.remove(capturador)


@dataclass
class SleeperEspia:
    """Registra cada espera pedida (segundos) sin dormir."""

    llamadas: list[float]

    async def __call__(self, segundos: float) -> None:
        self.llamadas.append(segundos)


@pytest.fixture
def sleeper_nulo() -> Iterator[SleeperEspia]:
    """Anula el piso de duración de login y forgot (S2-D39) y deja ver qué se pidió."""
    from app.modules.auth.service import configure_sleeper

    espia = SleeperEspia(llamadas=[])
    configure_sleeper(espia)
    try:
        yield espia
    finally:
        configure_sleeper(None)


# Reloj, argon2 y seguridad ---------------------------------------------------------------


@pytest.fixture
def reloj() -> Iterator[FrozenClock]:
    """Reloj congelado en `T0`; la prueba lo puede mover con `reloj.advance(...)`."""
    clock = FrozenClock(T0)
    token = set_clock(clock)
    try:
        yield clock
    finally:
        reset_clock(token)


def _argon2_minimo() -> None:
    configure_password_hasher(time_cost=1, memory_cost_kib=8, parallelism=1)


@pytest.fixture
def argon2_rapido() -> Iterator[None]:
    """argon2 con parámetros mínimos (solo pruebas); restaura los de `Settings` al salir."""
    _argon2_minimo()
    try:
        yield
    finally:
        configure_password_hasher(*ARGON2_PRODUCCION)


@pytest.fixture
def seguridad(settings_prueba: Settings, argon2_rapido: None) -> Settings:
    """Llaves JWT y política de `settings_prueba`; argon2 sigue en mínimos."""
    configure_security(settings_prueba)  # fija argon2 de `Settings`: se vuelve a bajar
    _argon2_minimo()
    return settings_prueba


@pytest.fixture
def cargador_real() -> Iterator[PrincipalLoader]:
    """El `PrincipalLoader` real de auth (lee `auth.users`); al salir vuelve el doble."""
    from app.modules.auth.service import load_active_principal

    register_principal_loader(load_active_principal)
    try:
        yield load_active_principal
    finally:
        register_principal_loader(principal_double)


# Cliente HTTP ------------------------------------------------------------------------------


@pytest.fixture
async def api_prueba(
    seguridad: Settings,
    session: AsyncSession,
    bus_listo: Keyring,
    proveedor_local: LocalFileProvider,
    cargador_real: PrincipalLoader,
    reloj: FrozenClock,
) -> AsyncIterator[FastAPI]:
    """La app real (sin lifespan) sobre la sesión de la prueba (S2-D19).

    El lifespan no corre: su `ensure_keys` confirmaría en otra conexión mientras el savepoint
    de la prueba tiene un `DELETE` abierto sobre `crypto_keys`. Seguridad, proveedor y
    keyring (`bus_listo`) se configuran aquí a mano. `app.state.settings` es la `Settings`
    que leen las rutas; una prueba puede reemplazarla con `model_copy(update=...)`.
    """
    from app.main import create_app

    aplicacion = create_app(seguridad, run_migrations_on_startup=False)
    register_principal_loader(cargador_real)  # create_app importa auth; manda el real
    configure_provider(proveedor_local)

    async def sesion_de_la_prueba() -> AsyncIterator[AsyncSession]:
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise
        else:
            await session.commit()  # libera el savepoint, como el commit de get_session

    aplicacion.dependency_overrides[db.get_session] = sesion_de_la_prueba
    try:
        yield aplicacion
    finally:
        aplicacion.dependency_overrides.clear()
        configure_provider(None)
        await db.dispose_engine()


@pytest.fixture
async def app_http(api_prueba: FastAPI) -> AsyncIterator[AsyncClient]:
    """Cliente HTTP de `api_prueba` (socket `127.0.0.1`)."""
    async with AsyncClient(transport=ASGITransport(app=api_prueba), base_url="http://t") as c:
        yield c


ClienteDesde = Callable[[str], AsyncClient]


@pytest.fixture
async def cliente_desde(api_prueba: FastAPI) -> AsyncIterator[ClienteDesde]:
    """`cliente_desde("2001:db8::1")`: cliente de `api_prueba` con esa IP de socket."""
    abiertos: list[AsyncClient] = []

    def crear(ip: str) -> AsyncClient:
        cliente = AsyncClient(
            transport=ASGITransport(app=api_prueba, client=(ip, 40000)), base_url="http://t"
        )
        abiertos.append(cliente)
        return cliente

    try:
        yield crear
    finally:
        for cliente in abiertos:
            await cliente.aclose()


# Usuarios reales y cabeceras ------------------------------------------------------------


@dataclass(frozen=True)
class UsuarioPrueba:
    """Usuario real en `auth.users`. `id`, `email` y `role` van aparte: tras un rollback de la
    sesión el `User` queda expirado y leer sus atributos dispararía una carga perezosa."""

    user: Any
    id: UUID
    email: str
    role: str
    password: str
    token: str


class CrearUsuario(Protocol):
    async def __call__(
        self,
        role: str = "coach",
        *,
        email: str | None = None,
        password: str | None = CLAVE_PRUEBA,
        member_id: UUID | None = None,
        activo: bool = True,
        bloqueado: bool = False,
        borrado: bool = False,
        debe_cambiar: bool = False,
    ) -> UsuarioPrueba: ...


@pytest.fixture
def usuario_real(session: AsyncSession, seguridad: Settings, reloj: FrozenClock) -> CrearUsuario:
    """Fábrica: `await usuario_real("admin")` crea el usuario (commit del savepoint) y su token.

    `password=None` deja la cuenta pendiente de activación (sin hash). `debe_cambiar` fija
    `must_change_password`, columna de `0005b_auth_security` (S2-B2): solo se envía cuando es
    verdadera, para que las pruebas que no la usan no dependan de la migración.
    """
    from tests.factories.users import make_user

    async def crear(
        role: str = "coach",
        *,
        email: str | None = None,
        password: str | None = CLAVE_PRUEBA,
        member_id: UUID | None = None,
        activo: bool = True,
        bloqueado: bool = False,
        borrado: bool = False,
        debe_cambiar: bool = False,
    ) -> UsuarioPrueba:
        extra: dict[str, Any] = {"must_change_password": True} if debe_cambiar else {}
        if borrado:
            extra["deleted_at"] = reloj.now_utc()
        usuario = await make_user(
            session,
            role=role,
            email=email,
            password=password,
            member_id=member_id,
            is_active=activo,
            locked_at=reloj.now_utc() if bloqueado else None,
            **extra,
        )
        token = create_access_token(usuario.id, role, usuario.member_id, reloj)  # type: ignore[arg-type]
        correo = usuario.email or getattr(usuario, "login_email_claro", None) or ""
        return UsuarioPrueba(usuario, usuario.id, correo, role, password or "", token)

    return crear


Cabeceras = Callable[[UsuarioPrueba], dict[str, str]]


@pytest.fixture
def cabeceras(settings_prueba: Settings) -> Cabeceras:
    """`cabeceras(usuario)`: `Authorization: Bearer <token>` y el `Origin` del front (S2-D38)."""
    partes = urlsplit(settings_prueba.FRONT_BASE_URL)
    origen = f"{partes.scheme}://{partes.netloc}"

    def armar(usuario: UsuarioPrueba) -> dict[str, str]:
        return {"Authorization": f"Bearer {usuario.token}", "Origin": origen}

    return armar


# Concurrencia con commit real (E6) -----------------------------------------------------------


@pytest.fixture
async def dos_sesiones(engine: AsyncEngine) -> AsyncIterator[tuple[AsyncSession, AsyncSession]]:
    """Dos sesiones independientes (dos conexiones) con commit real, para `asyncio.gather`.

    No se combina con `session`: la transacción externa de esa fixture retiene el candado de la
    cadena de auditoría. Al salir borra las filas de `settings.settings_sections`, los socios
    (S2-B7), los planes (S2-B9), los usuarios `@test.apex` (con sus refresh y tokens de un solo
    uso) y las filas de auditoría agregadas desde el inicio (la cola de la cadena; el prefijo sigue
    válido).
    """
    async with engine.connect() as conexion:
        ultima_seq = await conexion.scalar(select(func.coalesce(func.max(AuditEntry.seq), 0)))
    fabrica = async_sessionmaker(engine, expire_on_commit=False)
    primera, segunda = fabrica(), fabrica()
    try:
        yield primera, segunda
    finally:
        await primera.close()
        await segunda.close()
        await limpiar_tras_dos_sesiones(engine, ultima_seq or 0)


async def limpiar_tras_dos_sesiones(engine: AsyncEngine, ultima_seq: int) -> None:
    """Lo que borra el `finally` de `dos_sesiones` (en una función para que
    `tests/migrations/test_triggers_siempre_activos.py` pruebe exactamente esta limpieza).

    Orden (sección 0 del plan del Sprint 3): pagos, membresías (con sus congelaciones), socios y
    planes.
    """
    async with engine.begin() as conexion:
        await conexion.execute(text(LIMPIAR_SETTINGS))
        for sql in LIMPIAR_NOTIFICATIONS:  # S5-B6
            await conexion.execute(text(sql))
        await conexion.execute(text(LIMPIAR_PAYMENTS))
        await conexion.execute(text(LIMPIAR_MEMBERSHIPS))
        await conexion.execute(text(LIMPIAR_PUSH_SUBSCRIPTIONS))  # S10-D2: antes que los socios
        await conexion.execute(text(LIMPIAR_CHANNEL_PREFS))
        await conexion.execute(text(LIMPIAR_ATTACHMENTS))  # S6-C1
        for sql in LIMPIAR_LLAVES_DE_ADJUNTO:  # S7-W0-2b: las de `llave_retirada`
            await conexion.execute(text(sql))
        await conexion.execute(text(LIMPIAR_MEMBERS))
        await conexion.execute(text(LIMPIAR_PLANS))
        await conexion.execute(text(LIMPIAR_JOB_RUNS))  # S4A-D70
        await conexion.execute(text(LIMPIAR_ATHLETES))  # S9-A1: antes que los resultados
        await conexion.execute(text(LIMPIAR_WOD_RESULTS))  # S8-B1: antes que los WODs
        await conexion.execute(text(LIMPIAR_WODS))  # S8-A3: antes que los catálogos
        await conexion.execute(text(LIMPIAR_BENCHMARKS))  # S8-A2: catálogo, sin FK
        await conexion.execute(text(LIMPIAR_MOVEMENTS))  # S8-A1: catálogo, sin FK
        await conexion.execute(text(LIMPIAR_CLASS_SESSIONS))  # S7-B1: antes que las franjas
        await conexion.execute(text(LIMPIAR_CLASS_SLOTS))  # S7-A2
        for sql in LIMPIAR_AUTH:
            await conexion.execute(text(sql))
        await conexion.execute(text(LIMPIAR_SIGNATURES))  # S6-A1: antes que audit_log
        await conexion.execute(text(LIMPIAR_VERIFICATIONS))  # S4A-D70: antes que audit_log
        await conexion.execute(text(disable_user_sql("audit.audit_log")))
        await conexion.execute(
            text("DELETE FROM audit.audit_log WHERE seq > :seq"), {"seq": ultima_seq}
        )
        await conexion.execute(text(rearm_always_sql("audit.audit_log")))


# Contador de sentencias (S3-B7; plan del Sprint 3, sección 2) ---------------------------------

_SENTENCIAS_DE_SAVEPOINT = ("SAVEPOINT", "RELEASE", "ROLLBACK TO")


@dataclass
class ContadorDeConsultas:
    """Sentencias SQL enviadas por el motor de la prueba, sin las de savepoint."""

    sentencias: list[str] = field(default_factory=list)

    def anotar(self, _conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if not sql.lstrip().upper().startswith(_SENTENCIAS_DE_SAVEPOINT):
            self.sentencias.append(sql)

    @contextmanager
    def midiendo(self) -> Iterator[ContadorDeConsultas]:
        """Vacía lo anotado y deja medir el bloque (`with contador.midiendo(): ...`)."""
        self.sentencias.clear()
        yield self

    def de(self, tabla: str) -> int:
        """Sentencias que nombran `tabla` (`esquema.tabla`) como palabra completa."""
        patron = re.compile(rf"(?<![\w.]){re.escape(tabla)}(?![\w])")
        return sum(1 for sql in self.sentencias if patron.search(sql))

    def solo_de(self, tabla: str, *sin: str) -> int:
        """Sentencias que nombran `tabla` y ninguna de las tablas `sin`."""
        patron = re.compile(rf"(?<![\w.]){re.escape(tabla)}(?![\w])")
        otras = [re.compile(rf"(?<![\w.]){re.escape(t)}(?![\w])") for t in sin]
        return sum(
            1
            for sql in self.sentencias
            if patron.search(sql) and not any(o.search(sql) for o in otras)
        )


@pytest.fixture
def contador_de_consultas(engine: AsyncEngine) -> Iterator[ContadorDeConsultas]:
    """`ContadorDeConsultas` sobre `engine` durante toda la prueba (S3-B7)."""
    contador = ContadorDeConsultas()
    event.listen(engine.sync_engine, "before_cursor_execute", contador.anotar)
    try:
        yield contador
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", contador.anotar)
