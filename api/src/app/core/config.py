"""Configuración del api desde `.env`, validada al arrancar (US-011).

Única puerta al entorno: fuera de este archivo nadie lee `os.environ`
(`tests/architecture/test_no_os_environ.py`). Los secretos son `SecretStr`,
ninguno tiene valor por defecto, y un error de configuración nombra la variable
sin mostrar jamás su valor.

El `.env` compartido con Compose y el CLI trae variables que no son del api
(`POSTGRES_*`, puertos, admin inicial). Para que `extra="forbid"` no rompa el
arranque, esas claves se quitan del origen dotenv antes de validar: están en
`NON_API_ENV_VARS`. Cualquier otra clave desconocida sigue fallando.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import (
    Field,
    PostgresDsn,
    SecretStr,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from app.core import config_origin as _origin
from app.core.config_non_api import NON_API_ENV_VARS
from app.core.config_ops import ops_secret_names
from app.core.config_portal import vapid_problems
from app.core.config_signing import DEFAULT_SIGNING_KEY_PATH, signing_path_problems
from app.core.config_storage import S3_REQUIRED, domain_problems, s3_problems

_DSN = TypeAdapter(PostgresDsn)
TELEGRAM_OFFICIAL_API: Final[str] = "https://api.telegram.org"
# S5-D17: hosts a los que `OPENBAO_ADDR` puede apuntar con `http` (red interna `custody`).
OPENBAO_HTTP_HOSTS: Final[frozenset[str]] = frozenset({"openbao", "localhost", "127.0.0.1"})
_MINISIGN_PUBKEY = re.compile(r"RW[A-Za-z0-9+/]{54}")
# Piso de la política N-10 en producción (M5 de la revisión general). `core/security.py` lo
# expone como `PASSWORD_MIN_LENGTH` y los schemas de contraseña nueva lo usan como `min_length`.
PASSWORD_MIN_LENGTH_FLOOR: Final[int] = 12
# Máximo de `lock_timeout`, `statement_timeout` e `idle_in_transaction_session_timeout` en
# PostgreSQL (INT_MAX, en ms); un valor mayor haría fallar cada conexión (S3-W0-2).
DB_TIMEOUT_MAX_MS: Final[int] = 2_147_483_647
# Piso de los tres tiempos con `ENV=production` (S3-D79): un `.env` con `0` o pocos ms apagaría
# la defensa de H-3 en todo el api. El CLI los apaga con `model_copy`, sin revalidar.
DB_TIMEOUT_FLOOR_MS: Final[int] = 1_000
_ESQUEMA = "postgresql+asyncpg"


class ConfigError(Exception):
    """Configuración inválida. Lleva los nombres de las variables, nunca sus valores."""

    def __init__(self, missing: list[str], invalid: list[str]) -> None:
        self.missing = sorted(set(missing))
        self.invalid = sorted(set(invalid))
        partes: list[str] = []
        if self.missing:
            partes.append("faltan: " + ", ".join(self.missing))
        if self.invalid:
            partes.append("inválidas o desconocidas: " + ", ".join(self.invalid))
        detalle = "; ".join(partes) or "sin detalle"
        super().__init__(f"Configuración inválida ({detalle}). Revisa .env y .env.example.")


def validate_crypto_provider(provider: str, kek_path: Path | None) -> None:
    """Función pura: el proveedor local exige la ruta de la KEK."""
    if provider == "local" and kek_path is None:
        raise ValueError("CRYPTO_LOCAL_KEK_PATH es obligatoria cuando CRYPTO_PROVIDER=local")


class _DotEnvSinAjenas(DotEnvSettingsSource):
    """Origen dotenv que ignora `NON_API_ENV_VARS` y rechaza cualquier otra clave desconocida."""

    def _load_env_vars(self) -> Any:
        datos = super()._load_env_vars()
        conocidas = {nombre.lower() for nombre in self.settings_cls.model_fields}
        ajenas = {nombre.lower() for nombre in NON_API_ENV_VARS}
        desconocidas = [
            clave.upper()
            for clave in datos
            if clave.lower() not in conocidas and clave.lower() not in ajenas
        ]
        if desconocidas:
            raise ConfigError(missing=[], invalid=desconocidas)
        return {clave: valor for clave, valor in datos.items() if clave.lower() not in ajenas}


def _anidadas(a: Path, b: Path) -> bool:
    """Una ruta es la otra o está dentro de ella (comparación léxica, sin tocar el disco)."""
    pa = Path(os.path.normcase(os.path.normpath(a)))
    pb = Path(os.path.normcase(os.path.normpath(b)))
    return pa == pb or pa in pb.parents or pb in pa.parents


class Settings(BaseSettings):
    """Variables del api. Nombres en mayúsculas, iguales a los de `.env.example`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        case_sensitive=False,
        validate_default=True,
    )

    # Base de datos: lleva la contraseña, por eso es secreto.
    DATABASE_URL: SecretStr

    # Llaves (volumen keys). La existencia de los archivos se comprueba al cargarlos.
    JWT_PRIVATE_KEY_PATH: Path
    JWT_PUBLIC_KEY_PATH: Path | None = None
    CRYPTO_PROVIDER: Literal["local", "openbao"]
    CRYPTO_LOCAL_KEK_PATH: Path | None = None
    # Llave Ed25519 de firma del bus (semilla cruda de 32 bytes); la crea `init-keys`. Vive en
    # `sign/`, que solo montan el worker y tools; `.env` NO lleva la línea (S7-D23, ver validador).
    CRYPTO_LOCAL_SIGNING_KEY_PATH: Path = DEFAULT_SIGNING_KEY_PATH

    # Aplicación.
    ENV: Literal["dev", "production"] = "production"  # falla cerrado: /docs solo con ENV=dev
    TZ_DISPLAY: str = "America/Bogota"  # solo para mostrar; el "hoy" lo da core/clock.py (Q28)
    UPLOADS_DIR: Path
    # S4B-D90: única carpeta de la que `import-members` lee y en la que escribe su reporte.
    IMPORT_DIR: Path = Path("/data/imports")
    # S4B-B2 (S4B-D25): volumen `backups` (solo lectura en el worker); ahí está `latest.json`.
    BACKUP_DIR: Path = Path("/data/backups")
    # Orígenes exactos separados por coma (o lista JSON); vacío = sin CORS; nunca `*` (US-037).
    CORS_ORIGINS: Annotated[list[str], NoDecode] = []
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    TRUSTED_PROXIES: str = ""  # redes CIDR o IPs separadas por coma (US-036)
    RATE_LIMIT_MAX_KEYS: int = Field(default=10000, gt=0)
    # Riesgo aceptado P7 (LAN sin TLS): con ENV=production se exige COOKIE_SECURE=true salvo que
    # esta variable lo autorice de forma explícita (M-9). Va antes de COOKIE_SECURE porque el
    # validador de esa variable la lee.
    ALLOW_INSECURE_COOKIE: bool = False
    COOKIE_SECURE: bool = False
    FRONT_BASE_URL: str = "http://localhost"
    APP_VERSION: str = "dev"  # SHA corto de git en la imagen (ARG GIT_SHA)
    # S4B-D8: cerrado por defecto (el api de producción no migra: lo hace el servicio `migrate`
    # con el propietario). Desarrollo y pruebas lo ponen en true explícito (compose.dev.yml).
    MIGRATE_ON_STARTUP: bool = False

    # Contraseñas (US-032): argon2id con los valores por defecto de argon2-cffi; en producción
    # no se aceptan por debajo de ellos. Política N-10: longitud mínima y lista de comunes.
    ARGON2_TIME_COST: int = Field(default=3, gt=0)
    ARGON2_MEMORY_COST_KIB: int = Field(default=65536, gt=0)
    ARGON2_PARALLELISM: int = Field(default=4, gt=0)
    PASSWORD_MIN_LENGTH: int = Field(default=PASSWORD_MIN_LENGTH_FLOOR, gt=0)

    # Sesiones (US-033): access JWT EdDSA de 15 minutos con tolerancia de 30 s (N-14) y
    # refresh opaco de 7 días en cookie HttpOnly (N-13).
    ACCESS_TOKEN_TTL_S: int = Field(default=900, gt=0)
    REFRESH_TOKEN_TTL_DAYS: int = Field(default=7, gt=0)
    JWT_LEEWAY_S: int = Field(default=30, ge=0)

    # Límites de intentos (S2-B2; E5 y E9 del plan; S2-D10, H-4, L-12). Las rutas por IP usan
    # ventanas de 60 s; el límite por cuenta solo cuenta fallos y su clave es (correo, red /24 o
    # /64); el bloqueo persistente llega a los `LOGIN_LOCK_AFTER` fallos consecutivos.
    LOGIN_IP_LIMIT: int = Field(default=5, gt=0)
    LOGIN_IP_WINDOW_S: int = Field(default=60, gt=0)
    LOGIN_ACCOUNT_LIMIT: int = Field(default=10, gt=0)
    LOGIN_ACCOUNT_WINDOW_S: int = Field(default=900, gt=0)
    LOGIN_ACCOUNT_GLOBAL_LIMIT: int = Field(default=100, gt=0)
    LOGIN_ACCOUNT_GLOBAL_WINDOW_S: int = Field(default=3600, gt=0)
    LOGIN_LOCK_AFTER: int = Field(default=20, gt=0)
    REFRESH_IP_LIMIT: int = Field(default=60, gt=0)
    RESET_IP_LIMIT: int = Field(default=10, gt=0)
    FORGOT_IP_LIMIT: int = Field(default=5, gt=0)
    LOGOUT_IP_LIMIT: int = Field(default=30, gt=0)
    # Orígenes aceptados por `require_same_origin` en login, refresh y logout (M-1, S2-D38);
    # vacío = el origen de FRONT_BASE_URL.
    AUTH_ALLOWED_ORIGINS: Annotated[list[str], NoDecode] = []
    # Piso de duración de toda respuesta 401 de login y de todo forgot (M-6, S2-D39). Revisión de
    # seguridad V10 (N-7): 75 ms (1,5 veces la mediana de S2-B2) quedaba por debajo de la rama de
    # cuenta existente bajo contención del candado de auditoría; el piso es el p99, 150 ms.
    LOGIN_MIN_DURATION_MS: int = Field(default=150, gt=0)
    # Gracia del reuso de refresh (M-2) y tope absoluto de una familia de refresh (L-4).
    REFRESH_REUSE_GRACE_S: int = Field(default=10, gt=0)
    REFRESH_ABSOLUTE_TTL_DAYS: int = Field(default=30, gt=0)

    # Tiempos de espera de la base (S3-D43, H-3): pasan como `server_settings` de asyncpg en
    # `create_engine_from`. `0` desactiva (fuera de producción o el CLI con `--db-timeouts off`,
    # E7); con `ENV=production` el piso es `DB_TIMEOUT_FLOOR_MS` (S3-D79).
    # Techo: el máximo de un parámetro entero de PostgreSQL (fuera de él la conexión falla).
    DB_LOCK_TIMEOUT_MS: int = Field(default=10000, ge=0, le=DB_TIMEOUT_MAX_MS)
    DB_STATEMENT_TIMEOUT_MS: int = Field(default=30000, ge=0, le=DB_TIMEOUT_MAX_MS)
    DB_IDLE_IN_TX_TIMEOUT_MS: int = Field(default=60000, ge=0, le=DB_TIMEOUT_MAX_MS)

    # Topes por usuario autenticado (S3-D76, E10; correspondencia de E15 en
    # `ratelimit.user_limits_from`): `USER_WRITE_*` alimenta `memberships-write` y
    # `payments-write`; `USER_ADMIN_WRITE_*`, `admin-write`; las demás, una a una.
    USER_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_ADMIN_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_MEMBERS_WRITE_LIMIT_PER_MIN: int = Field(default=60, gt=0)
    USER_SEARCH_LIMIT_PER_MIN: int = Field(default=60, gt=0)
    USER_DETAIL_LIMIT_PER_MIN: int = Field(default=120, gt=0)
    USER_REVEAL_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_REVEAL_LIMIT_PER_HOUR: int = Field(default=200, gt=0)
    USER_REVEAL_LIMIT_PER_DAY: int = Field(default=600, gt=0)
    # S4A-B3 (S4A-D45, M-1): `staff-read`, lecturas caras de auditoría y tablero (rutas en B4, B5
    # y B8). S4A-D47 (M-3): `audit-verify` y `audit-verify-hour` en `POST /audit/verify`.
    USER_READ_LIMIT_PER_MIN: int = Field(default=120, gt=0)
    USER_AUDIT_VERIFY_LIMIT_PER_MIN: int = Field(default=3, gt=0)
    USER_AUDIT_VERIFY_LIMIT_PER_HOUR: int = Field(default=20, gt=0)

    # S5-W0-3 (S5-D17, S5-D44, S5-D81): OpenBao, SMTP, Telegram, exportación. Los secretos
    # (`SMTP_PASSWORD`, `TELEGRAM_BOT_TOKEN`) son `SecretStr` sin valor por defecto: el entorno
    # del servicio (`api`, `worker`) los trae de `.env.ops`, nunca de `.env`. Una variable en
    # blanco equivale a no definida (Compose interpola `${X:-}` como cadena vacía).
    # ORDEN (revisión de seguridad, L4): los validadores de `OPENBAO_TOKEN_FILE`, `SMTP_TLS_MODE` y
    # `TELEGRAM_API_BASE` leen `CRYPTO_PROVIDER` y `ENV` de `info.data`, así que esos dos campos
    # deben declararse antes que ellos; la regla todo-o-nada de SMTP es un `model_validator`.
    # Un error nunca lleva el valor: `load_settings` lo convierte con `_a_config_error` y
    # `tests/architecture/test_settings_single_door.py` impide construir `Settings(` fuera.
    OPENBAO_ADDR: str = "http://openbao:8200"
    # Ruta del archivo con el token del servicio (S5-D107, `OPENBAO_TOKEN_FILE`); el token
    # jamás viaja por el entorno. Obligatoria con `CRYPTO_PROVIDER=openbao`.
    OPENBAO_TOKEN_FILE: Path | None = None
    OPENBAO_TIMEOUT_S: int = Field(default=5, gt=0)
    CRYPTO_RECOVERY_POLL_S: int = Field(default=20, gt=0)
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(default=587, gt=0, le=65535)
    SMTP_USER: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_FROM: str | None = None
    SMTP_TLS_MODE: Literal["starttls", "none"] = "starttls"
    TELEGRAM_BOT_TOKEN: SecretStr | None = None
    TELEGRAM_CHAT_ID: str | None = None
    TELEGRAM_API_BASE: str = TELEGRAM_OFFICIAL_API
    NOTIFY_MAX_ATTEMPTS: int = Field(default=3, gt=0)
    NOTIFY_NET_TIMEOUT_S: int = Field(default=10, gt=0)
    EXPORT_MAX_ROWS: int = Field(default=20000, gt=0)
    # Llave pública minisign (formato `RW` + base64, 56 caracteres) con que `restore` verifica el
    # manifiesto (S5-D44, D72). No es secreta: la privada (`BACKUP_SIGN_KEY_FILE`) nunca entra aquí.
    BACKUP_SIGN_PUBKEY: str | None = None
    # S5-D81 (cubetas nuevas de `USER_LIMITS`; rutas en B5 y B12).
    USER_NOTIFICATIONS_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_EXPORT_LIMIT_PER_MIN: int = Field(default=2, gt=0)
    USER_EXPORT_LIMIT_PER_HOUR: int = Field(default=6, gt=0)
    USER_EXPORT_LIMIT_PER_DAY: int = Field(default=20, gt=0)

    # S6-W0-5 (S6-D21, D47): almacén de adjuntos. `s3` está apagado por defecto; con `s3` las cinco
    # `S3_*` son todo o nada y en producción exige `S3_ENABLE_PRODUCTION=true`. El secreto va en
    # `.env.ops` y solo lo recibe el servicio `api`.
    STORAGE_PROVIDER: Literal["local", "s3"] = "local"
    S3_ENDPOINT_URL: str | None = None
    S3_BUCKET: str | None = None
    S3_REGION: str | None = None
    S3_ACCESS_KEY_ID: str | None = None
    S3_SECRET_ACCESS_KEY: SecretStr | None = None
    S3_ENABLE_PRODUCTION: bool = False
    # S6-D65, D77: dominio público `host[:puerto]` (puerto solo con ALLOW_DOMAIN_PORT y .localhost).
    APEX_DOMAIN: str | None = None
    ALLOW_DOMAIN_PORT: bool = False
    # S6-D57 (siete cubetas, rutas en B3, C2, C4 y R1) y S7-D19 (dos más: 25 cubetas, 24 variables).
    USER_ATTACHMENTS_UPLOAD_LIMIT_PER_MIN: int = Field(default=10, gt=0)
    USER_ATTACHMENTS_PHOTO_LIMIT_PER_MIN: int = Field(default=600, gt=0)
    USER_ATTACHMENTS_DOWNLOAD_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_ATTACHMENTS_DOWNLOAD_LIMIT_PER_HOUR: int = Field(default=200, gt=0)
    USER_KEYS_ROTATE_LIMIT_PER_MIN: int = Field(default=3, gt=0)
    USER_KEYS_ROTATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    USER_CBOM_EXPORT_LIMIT_PER_MIN: int = Field(default=2, gt=0)
    USER_CLASSES_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_ATTENDANCE_WRITE_LIMIT_PER_MIN: int = Field(default=60, gt=0)
    # S8-D22 (S8-W0-3): dos cubetas más, 27 en total y 26 variables `USER_*` (rutas en A1 y B1).
    USER_WODS_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    USER_RESULTS_WRITE_LIMIT_PER_MIN: int = Field(default=60, gt=0)
    # S9-D17 (S9-W0-2): una cubeta más, 28 en total y 27 variables `USER_*` (ruta en A1).
    USER_ATHLETES_WRITE_LIMIT_PER_MIN: int = Field(default=30, gt=0)
    # S10-D43 (ocho cubetas del portal) y S10-D38 (M-7: la privada VAPID solo en worker y tools).
    USER_PORTAL_READ_LIMIT_PER_MIN: int = Field(default=120, gt=0)
    USER_PORTAL_WRITE_LIMIT_PER_MIN: int = Field(default=20, gt=0)
    USER_PORTAL_WRITE_LIMIT_PER_DAY: int = Field(default=200, gt=0)
    USER_PORTAL_REVEAL_LIMIT_PER_MIN: int = Field(default=10, gt=0)
    USER_PORTAL_REVEAL_LIMIT_PER_DAY: int = Field(default=100, gt=0)
    USER_PORTAL_RECEIPT_LIMIT_PER_MIN: int = Field(default=10, gt=0)
    USER_PORTAL_RECEIPT_LIMIT_PER_DAY: int = Field(default=50, gt=0)
    USER_PASSWORD_CHANGE_LIMIT_PER_15MIN: int = Field(default=5, gt=0)
    VAPID_PUBLIC_KEY: str | None = None
    VAPID_PRIVATE_KEY: SecretStr | None = None
    VAPID_SUBJECT: str | None = None
    # S8-D33: `GET /tv/today` (v0.5). `tv-fail` cuenta por IP solo los intentos con token
    # inválido y `tv` por token válido, ambos por minuto; cota de 1 a 120 (un valor mayor es un
    # error de arranque, no un tope silencioso).
    TV_IP_LIMIT: int = Field(default=12, ge=1, le=120)
    TV_TOKEN_LIMIT: int = Field(default=30, ge=1, le=120)

    @field_validator(
        "OPENBAO_TOKEN_FILE",
        "SMTP_HOST",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "BACKUP_SIGN_PUBKEY",
        "S3_ENDPOINT_URL",
        "S3_BUCKET",
        "S3_REGION",
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "APEX_DOMAIN",
        "VAPID_PUBLIC_KEY",
        "VAPID_PRIVATE_KEY",
        "VAPID_SUBJECT",
        mode="before",
    )
    @classmethod
    def _en_blanco_es_ausente(cls, valor: object) -> object:
        if isinstance(valor, str) and not valor.strip():
            return None
        return valor

    @field_validator("OPENBAO_ADDR")
    @classmethod
    def _direccion_de_openbao(cls, valor: str) -> str:
        """S5-D17: `https` hacia cualquier host; `http` solo hacia el servicio `openbao` o el
        bucle local (la red `custody` es interna, S5-D77)."""
        url = urlsplit(valor)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("OPENBAO_ADDR debe ser una URL http(s) con host")
        if url.scheme == "http" and url.hostname not in OPENBAO_HTTP_HOSTS:
            raise ValueError("OPENBAO_ADDR con http solo hacia openbao, localhost o 127.0.0.1")
        return valor.rstrip("/")

    @field_validator("OPENBAO_TOKEN_FILE")
    @classmethod
    def _token_si_openbao(cls, valor: Path | None, info: ValidationInfo) -> Path | None:
        if valor is None and info.data.get("CRYPTO_PROVIDER") == "openbao":
            raise ValueError("OPENBAO_TOKEN_FILE es obligatoria cuando CRYPTO_PROVIDER=openbao")
        return valor

    @field_validator("SMTP_TLS_MODE")
    @classmethod
    def _smtp_sin_tls_solo_en_dev(cls, valor: str, info: ValidationInfo) -> str:
        if valor == "none" and info.data.get("ENV") != "dev":
            raise ValueError("SMTP_TLS_MODE=none solo se admite con ENV=dev")
        return valor

    @field_validator("TELEGRAM_API_BASE")
    @classmethod
    def _telegram_base_oficial_fuera_de_dev(cls, valor: str, info: ValidationInfo) -> str:
        base = valor.rstrip("/")
        url = urlsplit(base)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("TELEGRAM_API_BASE debe ser una URL http(s) con host")
        if base != TELEGRAM_OFFICIAL_API and info.data.get("ENV") != "dev":
            raise ValueError("TELEGRAM_API_BASE distinta de la oficial solo se admite con ENV=dev")
        return base

    @field_validator("BACKUP_SIGN_PUBKEY")
    @classmethod
    def _formato_minisign(cls, valor: str | None) -> str | None:
        if valor is not None and _MINISIGN_PUBKEY.fullmatch(valor) is None:
            raise ValueError("BACKUP_SIGN_PUBKEY no tiene el formato de una llave pública minisign")
        return valor

    @field_validator("DATABASE_URL")
    @classmethod
    def _dsn_asyncpg(cls, valor: SecretStr) -> SecretStr:
        try:
            dsn = _DSN.validate_python(valor.get_secret_value())
        except ValidationError:
            raise ValueError("DATABASE_URL no es un DSN de PostgreSQL válido") from None
        if dsn.scheme != _ESQUEMA:
            raise ValueError(f"DATABASE_URL debe usar el esquema {_ESQUEMA}://")
        return valor

    @field_validator("CRYPTO_LOCAL_KEK_PATH")
    @classmethod
    def _kek_si_local(cls, valor: Path | None, info: ValidationInfo) -> Path | None:
        proveedor = info.data.get("CRYPTO_PROVIDER")
        if isinstance(proveedor, str):
            validate_crypto_provider(proveedor, valor)
        return valor

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _origenes(cls, valor: object) -> list[str]:
        if isinstance(valor, list):
            return parse_origins(",".join(str(v) for v in valor))
        return parse_origins(str(valor) if valor is not None else "")

    @field_validator("AUTH_ALLOWED_ORIGINS", mode="before")
    @classmethod
    def _origenes_de_sesion(cls, valor: object) -> list[str]:
        if isinstance(valor, list):
            return parse_origins(",".join(str(v) for v in valor))
        return parse_origins(str(valor) if valor is not None else "")

    @field_validator("COOKIE_SECURE")
    @classmethod
    def _cookie_segura_en_produccion(cls, valor: bool, info: ValidationInfo) -> bool:
        entorno = info.data.get("ENV")
        if isinstance(entorno, str):
            validate_cookie_security(
                entorno, valor, bool(info.data.get("ALLOW_INSECURE_COOKIE", False))
            )
        return valor

    @field_validator("PASSWORD_MIN_LENGTH")
    @classmethod
    def _contrasena_minima_en_produccion(cls, valor: int, info: ValidationInfo) -> int:
        """M5 de la revisión general: en producción nunca por debajo de `PASSWORD_MIN_LENGTH`
        de `core/security.py` (12, N-10); en dev se admite menos para pruebas manuales."""
        if info.data.get("ENV") == "production" and valor < PASSWORD_MIN_LENGTH_FLOOR:
            raise ValueError(
                f"PASSWORD_MIN_LENGTH no puede ser menor que {PASSWORD_MIN_LENGTH_FLOOR} "
                "en producción"
            )
        return valor

    @field_validator("DB_LOCK_TIMEOUT_MS", "DB_STATEMENT_TIMEOUT_MS", "DB_IDLE_IN_TX_TIMEOUT_MS")
    @classmethod
    def _tiempos_de_espera_con_piso_en_produccion(cls, valor: int, info: ValidationInfo) -> int:
        """S3-D79: en producción ningún tiempo de espera baja de `DB_TIMEOUT_FLOOR_MS`; en dev se
        admite `0` (desactivado) para pruebas manuales."""
        if info.data.get("ENV") == "production" and valor < DB_TIMEOUT_FLOOR_MS:
            raise ValueError(
                f"{info.field_name} no puede ser menor que {DB_TIMEOUT_FLOOR_MS} ms en producción"
            )
        return valor

    @field_validator("TRUSTED_PROXIES")
    @classmethod
    def _redes_de_confianza(cls, valor: str) -> str:
        for parte in valor.split(","):
            if parte.strip():
                ip_network(parte.strip(), strict=False)  # ValueError si no es red ni IP
        return valor

    @field_validator("FRONT_BASE_URL")
    @classmethod
    def _url_http(cls, valor: str) -> str:
        if not valor.startswith(("http://", "https://")):
            raise ValueError("FRONT_BASE_URL debe empezar por http:// o https://")
        return valor.rstrip("/")

    @model_validator(mode="after")
    def _firma_fuera_del_alcance_del_api(self) -> Settings:
        """S7-D23 (1): la ruta de la semilla de firma no cuelga de `custody/` ni de `jwt/`."""
        invalidas = signing_path_problems(
            self.CRYPTO_LOCAL_SIGNING_KEY_PATH,
            self.CRYPTO_LOCAL_KEK_PATH,
            self.JWT_PRIVATE_KEY_PATH,
            self.JWT_PUBLIC_KEY_PATH,
        )
        if invalidas:
            raise ConfigError(missing=[], invalid=invalidas)
        return self

    @model_validator(mode="after")
    def _smtp_todo_o_nada(self) -> Settings:
        """S5-D44: o no hay ningún dato de correo, o están los cuatro (puerto y modo tienen
        defecto). Nombra lo que falta; nunca valores."""
        campos = {
            "SMTP_HOST": self.SMTP_HOST,
            "SMTP_USER": self.SMTP_USER,
            "SMTP_PASSWORD": self.SMTP_PASSWORD,
            "SMTP_FROM": self.SMTP_FROM,
        }
        faltan = [nombre for nombre, valor in campos.items() if valor is None]
        if faltan and len(faltan) < len(campos):
            raise ConfigError(missing=faltan, invalid=[])
        return self

    @model_validator(mode="after")
    def _vapid_con_forma(self) -> Settings:
        """S10-D38: lo presente tiene forma y la privada exige la pública. Las tres juntas solo se
        exigen al worker con el push encendido (`check_vapid_for_worker`). Solo nombres."""
        privada = self.VAPID_PRIVATE_KEY
        faltan, invalidas = vapid_problems(
            public=self.VAPID_PUBLIC_KEY,
            private=None if privada is None else privada.get_secret_value(),
            subject=self.VAPID_SUBJECT,
            require_all=False,
        )
        if faltan or invalidas:
            raise ConfigError(missing=faltan, invalid=invalidas)
        return self

    @model_validator(mode="after")
    def _s3_todo_o_nada(self) -> Settings:
        """S6-D21: con `s3` las cinco `S3_*` están completas, el endpoint es `https` (o `http` en
        dev) y producción exige `S3_ENABLE_PRODUCTION`. Con almacén local no se valida nada."""
        valores: dict[str, object | None] = {n: getattr(self, n) for n in S3_REQUIRED}
        faltan, invalidas = s3_problems(
            provider=self.STORAGE_PROVIDER,
            env=self.ENV,
            allow_production=self.S3_ENABLE_PRODUCTION,
            values=valores,
        )
        if faltan or invalidas:
            raise ConfigError(missing=faltan, invalid=invalidas)
        return self

    @model_validator(mode="after")
    def _dominio_publico(self) -> Settings:
        """S6-D77 final: forma de `APEX_DOMAIN` y tabla del puerto; nombra la variable."""
        invalidas = domain_problems(self.APEX_DOMAIN, self.ALLOW_DOMAIN_PORT)
        if invalidas:
            raise ConfigError(missing=[], invalid=invalidas)
        return self

    @model_validator(mode="after")
    def _origenes_coherentes(self) -> Settings:
        """S6-E1 (US-153): con `APEX_DOMAIN` el front, CORS y la cookie son del dominio https."""
        _origin.validate_origins(self)
        return self

    @model_validator(mode="after")
    def _sin_secretos_de_operacion_en_produccion(self) -> Settings:
        """M2 (S4B-D56): un `.env` mezclado con `.env.ops` no arranca en producción."""
        if self.ENV == "production":
            presentes = ops_secret_names(os.environ)
            if presentes:
                raise ConfigError(missing=[], invalid=presentes)
        return self

    @model_validator(mode="after")
    def _import_dir_aparte_de_los_datos_y_las_llaves(self) -> Settings:
        """S4B-B1 (revisión de seguridad, LOW): la carpeta de importación no puede ser, contener
        ni estar dentro de `UPLOADS_DIR` ni de la carpeta de la KEK; si no, un `--report` o un
        archivo de importación tocaría archivos del api o llaves. Solo se comprueba un
        `IMPORT_DIR` configurado: el valor por defecto (`/data/imports`) vive aparte en la
        imagen."""
        if "IMPORT_DIR" not in self.model_fields_set:
            return self
        ajenos = {"UPLOADS_DIR": self.UPLOADS_DIR}
        if self.CRYPTO_LOCAL_KEK_PATH is not None:
            ajenos["CRYPTO_LOCAL_KEK_PATH"] = self.CRYPTO_LOCAL_KEK_PATH.parent
        invalidas = [n for n, ruta in ajenos.items() if _anidadas(self.IMPORT_DIR, ruta)]
        if invalidas:
            raise ValueError(
                "IMPORT_DIR no puede ser, contener ni estar dentro de: " + ", ".join(invalidas)
            )
        return self

    @model_validator(mode="after")
    def _backup_dir_aparte_de_los_datos_las_llaves_y_la_importacion(self) -> Settings:
        """S4B-B2 (revisión de seguridad, LOW): el volumen de respaldos no puede ser, contener ni
        estar dentro de `UPLOADS_DIR`, `IMPORT_DIR` ni la carpeta de la KEK. Solo se comprueba un
        `BACKUP_DIR` configurado, como `IMPORT_DIR`."""
        if "BACKUP_DIR" not in self.model_fields_set:
            return self
        ajenos = {"UPLOADS_DIR": self.UPLOADS_DIR, "IMPORT_DIR": self.IMPORT_DIR}
        if self.CRYPTO_LOCAL_KEK_PATH is not None:
            ajenos["CRYPTO_LOCAL_KEK_PATH"] = self.CRYPTO_LOCAL_KEK_PATH.parent
        invalidas = [n for n, ruta in ajenos.items() if _anidadas(self.BACKUP_DIR, ruta)]
        if invalidas:
            raise ValueError(
                "BACKUP_DIR no puede ser, contener ni estar dentro de: " + ", ".join(invalidas)
            )
        return self

    @model_validator(mode="after")
    def _argon2_no_mas_debil_que_el_defecto_en_produccion(self) -> Settings:
        if self.ENV == "production" and (
            self.ARGON2_TIME_COST < 3
            or self.ARGON2_MEMORY_COST_KIB < 65536
            or self.ARGON2_PARALLELISM < 4
        ):
            raise ValueError(
                "ARGON2_* no puede estar por debajo de los valores por defecto en producción"
            )
        return self

    @property
    def trusted_proxies(self) -> list[IPv4Network | IPv6Network]:
        """Redes de confianza para `X-Forwarded-For` (US-036); una IP suelta es una red /32."""
        return [
            ip_network(parte.strip(), strict=False)
            for parte in self.TRUSTED_PROXIES.split(",")
            if parte.strip()
        ]

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        dotenv = _DotEnvSinAjenas(
            settings_cls,
            env_file=getattr(dotenv_settings, "env_file", None),
            env_file_encoding=settings_cls.model_config.get("env_file_encoding"),
            case_sensitive=settings_cls.model_config.get("case_sensitive"),
        )
        return (init_settings, env_settings, dotenv, file_secret_settings)


def _a_config_error(exc: ValidationError) -> ConfigError:
    """Convierte un ValidationError usando solo `loc` y `type`, nunca `input`."""
    missing: list[str] = []
    invalid: list[str] = []
    for error in exc.errors(include_url=False, include_input=False, include_context=False):
        nombre = str(error["loc"][0]).upper() if error["loc"] else "SETTINGS"
        if error["type"] == "missing":
            missing.append(nombre)
        else:
            invalid.append(nombre)
    return ConfigError(missing=missing, invalid=invalid)


def validate_cookie_security(env: str, cookie_secure: bool, allow_insecure: bool) -> None:
    """Función pura (M-9): en producción la cookie lleva `Secure` salvo excepción explícita."""
    if env == "production" and not cookie_secure and not allow_insecure:
        raise ValueError(
            "COOKIE_SECURE debe ser true en producción "
            "(o ALLOW_INSECURE_COOKIE=true como riesgo aceptado P7)"
        )


class SeedSettings(BaseSettings):
    """Variables del primer admin, solo para `cli seed` (servicio `tools`; M-8, S2-D12, L-9).

    Lee `.env.seed` (si no existe, solo el entorno) con `extra="forbid"`.
    """

    model_config = SettingsConfigDict(
        env_file=".env.seed",
        env_file_encoding="utf-8",
        extra="forbid",
        case_sensitive=False,
    )

    ADMIN_EMAIL: str | None = None
    ADMIN_INITIAL_PASSWORD: SecretStr | None = None


def load_seed_settings(env_file: Path | str | None = ".env.seed") -> SeedSettings:
    """Carga `SeedSettings` (el entorno manda sobre el archivo); `ConfigError` sin valores."""
    try:
        return SeedSettings(_env_file=env_file)
    except ValidationError as exc:
        raise _a_config_error(exc) from None


def load_settings(env_file: Path | str | None = ".env") -> Settings:
    """Carga y valida la configuración. Lanza `ConfigError` legible, sin valores."""
    try:
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        raise _a_config_error(exc) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings(".env")


class _JwtPathOnly(BaseSettings):
    """Solo `JWT_PRIVATE_KEY_PATH`; ignora todo lo demás del entorno y de `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )
    JWT_PRIVATE_KEY_PATH: Path | None = None


def read_jwt_private_key_path(env_file: Path | str | None = ".env") -> Path | None:
    """`JWT_PRIVATE_KEY_PATH` sin validar el resto de la configuración (S6-D92).

    `deploy.sh` corre `init-keys --migrate-layout` antes de `up -d`; si `Settings` completo falla
    (por ejemplo una KEK mal apuntada), el despliegue debe caer en el sondeo de `/health` con
    rollback y no aquí: la migración del layout solo necesita esta ruta, que no es secreta.
    """
    return _JwtPathOnly(_env_file=env_file).JWT_PRIVATE_KEY_PATH


def reset_settings_cache() -> None:
    """Solo para pruebas."""
    get_settings.cache_clear()


# US-037: orígenes CORS -----------------------------------------------------------------


def parse_origins(value: str) -> list[str]:
    """Orígenes exactos `esquema://host[:puerto]`, sin ruta ni barra final, sin duplicados.

    Acepta una lista separada por comas o una lista JSON. `*` y `null` fallan.
    """
    texto = value.strip()
    if not texto:
        return []
    partes: list[str]
    if texto.startswith("["):
        cargado = json.loads(texto)
        if not isinstance(cargado, list):
            raise ValueError("CORS_ORIGINS debe ser una lista de orígenes")
        partes = [str(p) for p in cargado]
    else:
        partes = texto.split(",")
    salida: list[str] = []
    for parte in partes:
        origen = parte.strip()
        if not origen:
            continue
        if origen in {"*", "null"}:
            raise ValueError("CORS_ORIGINS no admite '*' ni 'null'")
        url = urlsplit(origen)
        if url.scheme not in {"http", "https"} or not url.netloc:
            raise ValueError(f"CORS_ORIGINS: origen inválido: {origen}")
        if url.path not in {"", "/"} or url.query or url.fragment:
            raise ValueError(f"CORS_ORIGINS: un origen no lleva ruta ni query: {origen}")
        normalizado = f"{url.scheme}://{url.netloc}"
        if normalizado not in salida:
            salida.append(normalizado)
    return salida


# US-039: secretos obligatorios al arrancar ------------------------------------------


def missing_secrets(
    settings: Settings,
    exists: Callable[[Path], bool] = Path.is_file,
    *,
    signing_key: bool = False,
) -> list[str]:
    """Nombres de variable cuyo secreto o archivo falta (nunca valores), ordenados. La llave de
    firma solo se exige con `signing_key=True`: el api nunca lo pide (no la ve, S7-D23 (5)). Hoy
    nadie lo pasa en producción: worker y tools fallan al abrir el proveedor con
    `with_signing=True` si falta la semilla (S7-W0-3b, L-2)."""
    faltan: list[str] = []
    dsn = settings.DATABASE_URL.get_secret_value()
    if "@" not in dsn or ":" not in dsn.split("@", 1)[0].split("://", 1)[-1]:
        faltan.append("DATABASE_URL")
    if not exists(settings.JWT_PRIVATE_KEY_PATH):
        faltan.append("JWT_PRIVATE_KEY_PATH")
    if settings.CRYPTO_PROVIDER == "local":
        if settings.CRYPTO_LOCAL_KEK_PATH is None or not exists(settings.CRYPTO_LOCAL_KEK_PATH):
            faltan.append("CRYPTO_LOCAL_KEK_PATH")
        if signing_key and not exists(settings.CRYPTO_LOCAL_SIGNING_KEY_PATH):
            faltan.append("CRYPTO_LOCAL_SIGNING_KEY_PATH")
    if settings.CRYPTO_PROVIDER == "openbao":
        # S5-D17: con OpenBao no hay KEK ni llave de firma locales; el token es el secreto.
        if settings.OPENBAO_TOKEN_FILE is None or not exists(settings.OPENBAO_TOKEN_FILE):
            faltan.append("OPENBAO_TOKEN_FILE")
    if settings.STORAGE_PROVIDER == "s3":
        clave = settings.S3_SECRET_ACCESS_KEY
        if clave is None or not clave.get_secret_value():
            faltan.append("S3_SECRET_ACCESS_KEY")
    return sorted(faltan)


def check_vapid_for_worker(settings: Settings, *, push_enabled: bool) -> None:
    """S10-D38 (M-7): con el push encendido el worker exige las tres `VAPID_*`; `ConfigError`
    con solo nombres. Apagado no exige ninguna."""
    if not push_enabled:
        return
    privada = settings.VAPID_PRIVATE_KEY
    faltan, invalidas = vapid_problems(
        public=settings.VAPID_PUBLIC_KEY,
        private=None if privada is None else privada.get_secret_value(),
        subject=settings.VAPID_SUBJECT,
        require_all=True,
    )
    if faltan or invalidas:
        raise ConfigError(missing=faltan, invalid=invalidas)


def check_secrets_or_exit(settings: Settings) -> None:
    """Lanza `StartupError("Faltan secretos: A, B")` con solo nombres de variable."""
    from app.core.security import StartupError  # import perezoso: security importa config

    faltan = missing_secrets(settings)
    if faltan:
        raise StartupError("Faltan secretos: " + ", ".join(faltan))


# S6-E1: puerta del origen público; la implementación vive en config_origin (como config_storage).
public_origin = _origin.public_origin
validate_origins = _origin.validate_origins
cookie_secure = _origin.cookie_secure
