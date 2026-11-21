"""Canal web push (US-194; S10-D6, S10-D1, S10-D38; M-6, M-7, M-8, L-3) sobre `pywebpush`.

Único importador de `pywebpush` y de `requests` en `app` (`test_third_party_confinement.py`);
`aiohttp` llega como transitiva y nadie lo importa. La llave privada VAPID entra como cadena
(`VAPID_PRIVATE_KEY`, solo en el worker y en `tools`); ningún import de `cryptography` aquí.

Qué hace `WebPushChannel.send(payload)` (un destino por envío; `payload.to` es el `endpoint`):
1. sin las tres `VAPID_*` no sale: `auth`;
2. REVALIDA el destino con `members.valid_push_endpoint` justo antes de enviar (S10-D85: la lista
   de anfitriones pudo cambiar desde que se guardó) y exige las llaves: si no, `refused` sin
   salir de la máquina;
3. arma `{"title", "body", "url"}` (JSON, tope de `PUSH_MAX_BYTES`): la `url` sale SIEMPRE de la
   lista fija `PUSH_URLS`, nunca de la plantilla (L-3);
4. llama a `pywebpush.webpush` en `asyncio.to_thread` con `timeout` de 10 s y `ttl` de 12 h, sobre
   una `requests.Session` con `max_redirects = 0` y `trust_env = False` (M-6): una redirección no
   se sigue (`refused`) y ni proxies ni `.netrc` ni variables de entorno influyen;
5. traduce con `map_push_status`. Cualquier excepción se captura y se relanza `from None` sin
   `exc_info` (M-8): `WebPushException` y los errores de `requests` llevan la URL (cuya ruta ES el
   secreto) y el cuerpo de la respuesta en su texto, y nunca se registran. `verbose=False`.
Nunca lanza: todo fallo es un `ChannelResult` con código cerrado.

El emisor (`sender`) es inyectable para las pruebas: nada sale a internet.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

import requests

from app.core.config import Settings
from app.modules.members.service import valid_push_endpoint
from app.modules.notifications.channels.base import ChannelPayload, ChannelResult

logger = logging.getLogger("app.notifications")

PUSH_URLS: Final[tuple[str, ...]] = ("/mi", "/mi/progreso", "/mi/avisos")
"""Las únicas rutas a las que un push puede llevar al socio (L-3)."""
DEFAULT_PUSH_URL: Final = "/mi"
PUSH_MAX_BYTES: Final = 3_000
"""Tope del JSON en claro (el servicio push admite unos 4 KB cifrados)."""
PUSH_TITLE_MAX_CHARS: Final = 120
PUSH_TTL_S: Final = 12 * 3600
PUSH_TIMEOUT_S: Final = 10
_ELLIPSIS: Final = "…"


def map_push_status(status: int) -> ChannelResult:
    """El código HTTP del servicio push a un resultado del conjunto cerrado de S5-D24."""
    if 200 <= status < 300:
        return ChannelResult(ok=True)
    if status in (404, 410):
        return ChannelResult(ok=False, error_code="invalid_recipient")
    if status in (401, 403):
        return ChannelResult(ok=False, error_code="auth")
    if status in (400, 413, 429) or 300 <= status < 400 or 500 <= status < 600:
        return ChannelResult(ok=False, error_code="refused")
    return ChannelResult(ok=False, error_code="unknown")


def make_session() -> requests.Session:
    """Sesión sin redirecciones y sin entorno (M-6): `max_redirects = 0` hace que `requests`
    lance antes de pedir el destino de una redirección; `trust_env = False` ignora proxies,
    `.netrc` y `REQUESTS_CA_BUNDLE`."""
    sesion = requests.Session()
    sesion.max_redirects = 0
    sesion.trust_env = False
    return sesion


@dataclass(frozen=True, slots=True)
class PushRequest:
    """Lo que recibe el emisor. Todo secreto o dato del socio va fuera del `repr`."""

    endpoint: str = field(repr=False)
    p256dh: str = field(repr=False)
    auth: str = field(repr=False)
    data: str = field(repr=False)
    vapid_private_key: str = field(repr=False)
    vapid_subject: str
    ttl: int
    timeout_s: int


Sender = Callable[[PushRequest], int]
"""Un emisor devuelve el código HTTP (bloqueante: corre en un hilo) o lanza."""


class _PushOutcome(Exception):
    """Resultado ya traducido que el emisor real saca de una excepción de terceros (M-8)."""

    def __init__(self, result: ChannelResult) -> None:
        super().__init__("push")
        self.result = result


class _PywebpushSender:
    """El emisor real: `pywebpush.webpush` sobre una sesión de `make_session`."""

    def __init__(self, session_factory: Callable[[], requests.Session]) -> None:
        self._session_factory = session_factory

    def __call__(self, pedido: PushRequest) -> int:
        # aiohttp es pesado: import perezoso; `pywebpush` no trae `py.typed`.
        from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]

        sesion = self._session_factory()
        try:
            try:
                respuesta = webpush(
                    subscription_info={
                        "endpoint": pedido.endpoint,
                        "keys": {"p256dh": pedido.p256dh, "auth": pedido.auth},
                    },
                    data=pedido.data,
                    vapid_private_key=pedido.vapid_private_key,
                    vapid_claims={"sub": pedido.vapid_subject},  # `webpush` lo muta: uno por envío
                    ttl=pedido.ttl,
                    timeout=(pedido.timeout_s / 2, pedido.timeout_s),  # (conexión, lectura)
                    verbose=False,
                    requests_session=sesion,
                )
                return int(getattr(respuesta, "status_code", 0))
            except WebPushException as error:
                estado = getattr(error.response, "status_code", None)
                resultado = (
                    map_push_status(estado)
                    if isinstance(estado, int)
                    else ChannelResult(ok=False, error_code="unknown")
                )
                raise _PushOutcome(resultado) from None
            except requests.TooManyRedirects:
                raise _PushOutcome(ChannelResult(ok=False, error_code="refused")) from None
            except (requests.Timeout, requests.ConnectionError):
                raise _PushOutcome(ChannelResult(ok=False, error_code="timeout")) from None
        finally:
            sesion.close()


def _push_url(url: str | None) -> str:
    return url if url in PUSH_URLS else DEFAULT_PUSH_URL


def _dump(title: str, body: str, url: str) -> str:
    return json.dumps(
        {"title": title, "body": body, "url": url}, ensure_ascii=False, separators=(",", ":")
    )


def build_push_data(title: str, body: str, url: str | None) -> str:
    """El JSON del push: la `url` de la lista fija y el cuerpo recortado (con «…») hasta que el
    total no pase de `PUSH_MAX_BYTES`. El título se acota a `PUSH_TITLE_MAX_CHARS`."""
    destino = _push_url(url)
    titulo = title[:PUSH_TITLE_MAX_CHARS]
    datos = _dump(titulo, body, destino)
    if len(datos.encode("utf-8")) <= PUSH_MAX_BYTES:
        return datos
    bajo, alto = 0, len(body)  # el mayor prefijo que cabe (los caracteres miden de 1 a 4 bytes)
    while bajo < alto:
        medio = (bajo + alto + 1) // 2
        candidato = _dump(titulo, body[:medio].rstrip() + _ELLIPSIS, destino)
        if len(candidato.encode("utf-8")) <= PUSH_MAX_BYTES:
            bajo = medio
        else:
            alto = medio - 1
    return _dump(titulo, body[:bajo].rstrip() + _ELLIPSIS, destino)


class WebPushChannel:
    name: str = "push"

    def __init__(
        self,
        settings: Settings,
        *,
        sender: Sender | None = None,
        session_factory: Callable[[], requests.Session] = make_session,
    ) -> None:
        self._settings = settings
        self._sender: Sender = sender if sender is not None else _PywebpushSender(session_factory)

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool(s.VAPID_PUBLIC_KEY and s.VAPID_PRIVATE_KEY and s.VAPID_SUBJECT)

    async def send(self, payload: ChannelPayload) -> ChannelResult:
        privada = self._settings.VAPID_PRIVATE_KEY
        sujeto = self._settings.VAPID_SUBJECT
        if not self.configured or privada is None or sujeto is None:
            return ChannelResult(ok=False, error_code="auth")
        if payload.keys is None or not valid_push_endpoint(payload.to):
            return ChannelResult(ok=False, error_code="refused")
        pedido = PushRequest(
            endpoint=payload.to,
            p256dh=payload.keys.p256dh,
            auth=payload.keys.auth,
            data=build_push_data(payload.subject, payload.body, payload.url),
            vapid_private_key=privada.get_secret_value(),
            vapid_subject=sujeto,
            ttl=PUSH_TTL_S,
            timeout_s=PUSH_TIMEOUT_S,
        )
        try:
            estado = await asyncio.to_thread(self._sender, pedido)
        except _PushOutcome as salida:
            return salida.result
        except TimeoutError:
            return ChannelResult(ok=False, error_code="timeout")
        except Exception as error:
            # Nunca `str(error)` ni `exc_info`: el texto lleva la URL (el secreto) y el cuerpo.
            logger.warning(
                "notifications: el canal push falló", extra={"error_type": type(error).__name__}
            )
            return ChannelResult(ok=False, error_code="unknown")
        return map_push_status(estado)
