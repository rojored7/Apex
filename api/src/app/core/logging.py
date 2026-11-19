"""Logs JSON a stdout sin datos sensibles (US-018).

- `redact`: por clave (`SENSITIVE_KEYS`, sin distinguir mayúsculas) y por forma del
  valor (blobs `apx1.` y JWT), recursiva, también dentro del texto del mensaje y
  de la traza.
- S2-B3 (blueprint 7.2): el token de un enlace `/restablecer/<token>` y el valor de la
  cookie `apex_refresh=<valor>` (los atributos de la cookie se conservan); las claves
  `activation_url`, `url` y `set-cookie` se redactan enteras.
- V10 del Sprint 3 (L-B): lo que sigue a `DETAIL:`, `Failing row contains` y `Key (` en un texto
  (el `__str__` de un error de asyncpg y del `DBAPIError` que lo envuelve, en el mensaje o en la
  traza de `logger.exception`) se reemplaza hasta el fin de la línea: el servidor copia ahí los
  valores de la fila (`reference`, `void_reason`, `cancel_reason`). El nombre de la restricción
  queda en la primera línea.
- `JsonFormatter`: una línea JSON por registro con `timestamp` UTC, `level`,
  `logger`, `message`, `request_id` y los extras.
- `configure_logging`: idempotente; apaga el log de acceso de Uvicorn (lo reemplaza
  el middleware) y deja `sqlalchemy.engine` en WARNING.
- `RequestLogMiddleware`: ASGI puro (no `BaseHTTPMiddleware`, para que el
  `ContextVar` llegue al endpoint); asigna `request_id`, lo devuelve en
  `X-Request-ID` y escribe una línea `http_request` sin cuerpo, query ni cabeceras.

Este módulo se llama `logging` dentro de `app.core`; los imports son absolutos,
así que `import logging` sigue siendo la biblioteca estándar.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.context import current_actor, request_id_var
from app.core.crypto.oplog import begin_unit_of_work

SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "refresh_token",
        "access_token",
        "authorization",
        "cookie",
        "document",
        "phone",
        "email",
        "birth_date",
        "emergency_contact",
        "kek",
        "dek",
        "secret",
        "database_url",
        "activation_url",
        "url",
        "set-cookie",
        # S5-W0-3 (S5-D58, M-8): OpenBao, correo y bot de Telegram.
        "x-vault-token",
        "smtp_password",
        "telegram_bot_token",
        "bot_token",
        # S6-W0-5 (S6-D21): clave secreta del almacén S3.
        "s3_secret_access_key",
        # S8-W0-2 (S8-D18, E2): token de dispositivo de la TV (cabecera `X-Device-Token`).
        "x-device-token",
        # S8-W0b (L1): los mismos tokens como kwargs de un log (`extra={"device_token": ...}`).
        "device_token",
        "x_device_token",
    }
)
REDACTED = "[redacted]"
_BLOB = re.compile(r"apx1\.[A-Za-z0-9._-]+")
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
_DSN = re.compile(r"://[^@/\s]+@")  # credenciales dentro de una URL: usuario:clave@
# Token del bot de Telegram en la URL de su API: `bot<id>:<token>` (S5-D58); `\b` evita `robot12:`.
_TELEGRAM_BOT = re.compile(r"\bbot\d+:[A-Za-z0-9_-]{20,}")
# El mismo token sin el prefijo `bot` (un cuerpo de error citado aparte): `<id>:<35 caracteres>`.
_TELEGRAM_TOKEN_SUELTO = re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}")
# Cabecera de OpenBao y token de la TV en texto libre (repr de un dict, JSON, `clave=valor`),
# S5-D58, S8-D18; también la tupla del scope ASGI `(b'x-device-token', b'valor')` y el guion bajo
# entre palabras (S8-W0b, L1). La coma solo vale tras la comilla de cierre (forma de tupla):
# `Access-Control-Allow-Headers: x-device-token, content-type` no se redacta (S8-A1b).
_VAULT_HEADER = re.compile(
    r"(x[-_](?:vault|device)[-_]token(?:[\"']\s*,|[\"']?\s*[:=])\s*b?[\"']?)[^\s\"',})\]]+",
    re.IGNORECASE,
)
# `token=` en una consulta o en un fragmento: el enlace antiguo `/tv?token=` y el nuevo
# `/tv#token=` (S8-D32) en texto libre (S8-W0b, L1).
_TOKEN_PARAM = re.compile(r"([?#&]token=)[^\s&#\"'<>]+", re.IGNORECASE)
# Enlace de un solo uso: el segmento que sigue a `/restablecer/` es el token (blueprint 7.2).
_RESET_LINK = re.compile(r"(/restablecer/|%2Frestablecer%2F)[^\s/?#\"'&<>%]+", re.IGNORECASE)
# Valor de la cookie del refresh, hasta el primer separador de atributos.
_REFRESH_COOKIE = re.compile(r"(apex_refresh=)[^;\s,\"']+")
# Valores de la fila en los errores de PostgreSQL (L-B de V10): hasta el fin de la línea.
_PG_DETAIL = re.compile(r"DETAIL:[^\n]*")
_PG_FAILING_ROW = re.compile(r"Failing row contains[^\n]*")
_PG_KEY = re.compile(r"\bKey \([^\n]*")
_ATRIBUTOS_ESTANDAR = set(vars(logging.LogRecord("x", 0, "", 0, "", (), None))) | {
    "message",
    "asctime",
    "taskName",
}
_MARCA = "_apex_json_handler"

access_logger = logging.getLogger("app.access")


def redact_text(text: str) -> str:
    """Reemplaza blobs `apx1.`, JWT, credenciales de URL, tokens de `/restablecer/`, el valor
    de `apex_refresh=` y los valores de fila de un error de PostgreSQL dentro de un texto libre."""
    limpio = _DSN.sub("://[redacted]@", _JWT.sub(REDACTED, _BLOB.sub(REDACTED, text)))
    limpio = _TELEGRAM_BOT.sub(REDACTED, limpio)
    limpio = _TELEGRAM_TOKEN_SUELTO.sub(REDACTED, limpio)
    limpio = _VAULT_HEADER.sub(rf"\g<1>{REDACTED}", limpio)
    limpio = _TOKEN_PARAM.sub(rf"\g<1>{REDACTED}", limpio)
    limpio = _RESET_LINK.sub(rf"\g<1>{REDACTED}", limpio)
    limpio = _REFRESH_COOKIE.sub(rf"\g<1>{REDACTED}", limpio)
    limpio = _PG_DETAIL.sub(f"DETAIL: {REDACTED}", limpio)
    limpio = _PG_FAILING_ROW.sub(f"Failing row contains {REDACTED}", limpio)
    return _PG_KEY.sub(f"Key {REDACTED}", limpio)


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact(value)
    if isinstance(value, list | tuple):
        return [_redact_value(v) for v in value]
    if isinstance(value, str):
        if value.startswith("apx1.") or _JWT.fullmatch(value):
            return REDACTED
        return redact_text(value)
    return value


def redact(record: Mapping[str, Any]) -> dict[str, Any]:
    """Función pura: copia redactada del registro, recursiva sobre dict y list."""
    return {
        str(clave): (REDACTED if str(clave).lower() in SENSITIVE_KEYS else _redact_value(valor))
        for clave, valor in record.items()
    }


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        datos: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        for clave, valor in record.__dict__.items():
            if clave not in _ATRIBUTOS_ESTANDAR and not clave.startswith("_"):
                datos[clave] = valor
        if record.exc_info:
            datos["exception"] = self.formatException(record.exc_info)
        elif record.exc_text:
            datos["exception"] = record.exc_text
        if record.stack_info:
            datos["stack"] = self.formatStack(record.stack_info)
        return json.dumps(redact(datos), ensure_ascii=False, default=str)


def configure_logging(settings: Settings) -> None:
    """Un handler JSON a stdout con el nivel de `LOG_LEVEL`. Idempotente."""
    raiz = logging.getLogger()
    for handler in list(raiz.handlers):
        if getattr(handler, _MARCA, False):
            raiz.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _MARCA, True)
    raiz.addHandler(handler)
    raiz.setLevel(settings.LOG_LEVEL)

    access_logger.disabled = False
    acceso = logging.getLogger("uvicorn.access")
    acceso.handlers.clear()
    acceso.propagate = False
    acceso.disabled = True
    for nombre in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(nombre)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    # httpx y httpcore registran la URL completa (query, tokens) en INFO: solo avisos.
    for nombre in ("httpx", "httpcore"):
        logging.getLogger(nombre).setLevel(logging.WARNING)
    # S10-D38 (M-8): `urllib3.connectionpool` registra anfitrión y ruta de cada petición en DEBUG, y
    # la ruta de un `endpoint` de suscripción push ES el secreto; `pywebpush` y `py_vapid` llevan
    # la URL en sus mensajes. Fijos en WARNING aunque `LOG_LEVEL` sea DEBUG.
    for nombre in ("urllib3", "requests", "pywebpush", "py_vapid"):
        logging.getLogger(nombre).setLevel(logging.WARNING)


class RequestLogMiddleware:
    """Una línea `http_request` por petición y `X-Request-ID` en la respuesta."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Nunca se reutiliza un X-Request-ID del cliente: evita inyectar texto en los logs.
        request_id = uuid4().hex
        token = request_id_var.set(request_id)
        # US-034: current_user fija el actor y no lo resetea (el commit de get_session corre
        # en su teardown y lo necesita); se limpia aquí, cuando la petición ya terminó.
        token_actor = current_actor.set(None)
        begin_unit_of_work()  # US-029: buffer de crypto_ops creado aquí, visible desde hilos
        inicio = time.perf_counter()
        estado = {"status": 500}

        async def send_con_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                estado["status"] = int(message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_con_id)
        finally:
            current_actor.reset(token_actor)
            duracion_ms = round((time.perf_counter() - inicio) * 1000, 2)
            ruta = scope.get("route")
            path = getattr(ruta, "path_format", None) or getattr(ruta, "path", None)
            access_logger.info(
                "http_request",
                extra={
                    "method": scope.get("method"),
                    "path": path or scope.get("path", ""),
                    "status": estado["status"],
                    "duration_ms": duracion_ms,
                },
            )
            request_id_var.reset(token)
