"""Límite de intentos por IP con ventana deslizante (US-036; N-14, N-31, N-44).

- `allow(history, now, limit, window_s)`: pura. Cuentan los intentos con `now - t < window_s`;
  si se rechaza, `Retry-After = ceil(history[0] + window_s - now)`, mínimo 1.
- `client_ip(request, trusted_proxies)`: si `request.client.host` está en una red de
  confianza, se recorre `X-Forwarded-For` de derecha a izquierda y se toma la primera IP que
  no sea de confianza; si no, la IP del socket y la cabecera se ignora. Con
  `TRUSTED_PROXIES` vacío todo cuenta contra la IP del proxy: más restrictivo, nunca más abierto.
- `SlidingWindowStore`: `deque` por (bucket, clave) en un `OrderedDict`, poda en cada acceso,
  tope de claves con expulsión O(1) de la usada hace más tiempo (L-11) y `asyncio.Lock`.
  Registra todo intento procesado; el rechazado no se registra, así la ventana se libera 60 s
  después del primero.
- Un almacén por tipo de clave (`ip`, `account`, `account-global`, `user`) con tope propio
  (`configure_store_limits`, desde `RATE_LIMIT_MAX_KEYS`): llenar el de cuentas con correos
  aleatorios no expulsa las claves por IP.
- `ip_bucket_key(ip, ipv4_prefix=24)`: red de la IP (IPv4 /24 por defecto, IPv6 siempre /64);
  `rate_limit` y el límite por cuenta la usan con `ipv4_prefix=32` (IPv4 exacta; el límite por
  cuenta pasó de /24 a /32 en la revisión de seguridad V10, N-3).
- `enforce` (comprueba y, con `count=True`, registra), `record` (registra sin comprobar),
  `reserve`/`release` (reserva atómica de un cupo y su devolución: el límite por cuenta del
  login, revisión Python M2) y `forget` (borra la clave y sus subclaves `clave|...`; unlock,
  S2-D10).
- `rate_limit(bucket, limit=5, window_s=60)`: dependencia por ruta (corre antes del handler,
  así el login no evalúa la contraseña con 429) que lanza `TooManyRequestsError` con
  `Retry-After` y mensaje genérico; lleva la marca `__apex_rate_limit__` que lee la prueba de
  arquitectura. Sus topes salen de `app.state.rate_limits` (`rate_limits_from(settings)`, E5).
  Un solo proceso (uvicorn sin `--workers`): los almacenes son de memoria y `up -d api` los
  vacía (docs/RUNBOOK.md).
El log del 429 de `rate_limit` registra bucket e IP; el de `enforce` solo el bucket (nunca el
correo ni la clave, salvo `log_key=True`).
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from typing import TYPE_CHECKING, Final, Literal
from uuid import UUID

from fastapi import Request

from app.core.alerts import alert
from app.core.clock import current_clock
from app.core.errors import TooManyRequestsError

if TYPE_CHECKING:
    from app.core.config import Settings

logger = logging.getLogger("app.ratelimit")

DEFAULT_LIMIT: Final = 5
DEFAULT_WINDOW_S: Final = 60
DEFAULT_MAX_KEYS: Final = 10000

KeyKind = Literal["ip", "account", "account-global", "user"]
KEY_KINDS: Final[tuple[KeyKind, ...]] = ("ip", "account", "account-global", "user")


def allow(
    history: Sequence[float],
    now: float,
    limit: int = DEFAULT_LIMIT,
    window_s: int = DEFAULT_WINDOW_S,
) -> tuple[bool, int]:
    """`(permitido, segundos de Retry-After)` para una historia de marcas de tiempo."""
    vigentes = [t for t in history if now - t < window_s]
    if len(vigentes) < limit:
        return True, 0
    espera = math.ceil(min(vigentes) + window_s - now)
    return False, max(1, espera)


def _es_de_confianza(ip: str, redes: Sequence[IPv4Network | IPv6Network]) -> bool:
    try:
        direccion = ip_address(ip)
    except ValueError:
        return False
    return any(direccion in red for red in redes)


def client_ip(request: Request, trusted_proxies: Sequence[IPv4Network | IPv6Network]) -> str:
    socket_ip = request.client.host if request.client else "0.0.0.0"  # noqa: S104 - sin cliente
    if not trusted_proxies or not _es_de_confianza(socket_ip, trusted_proxies):
        return socket_ip
    cabecera = request.headers.get("x-forwarded-for", "")
    for candidata in reversed([p.strip() for p in cabecera.split(",") if p.strip()]):
        try:
            ip_address(candidata)
        except ValueError:
            return socket_ip  # cabecera mal formada: no se confía en ella
        if not _es_de_confianza(candidata, trusted_proxies):
            return candidata
    return socket_ip


class SlidingWindowStore:
    def __init__(self, max_keys: int = DEFAULT_MAX_KEYS) -> None:
        self._max_keys = max_keys
        # Orden de uso: la primera clave es la usada hace más tiempo (expulsión O(1), L-11).
        self._marcas: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._lock = asyncio.Lock()

    def __len__(self) -> int:
        return len(self._marcas)

    def _historia(self, key: tuple[str, str], now: float, window_s: int) -> deque[float]:
        """La historia podada de la clave, creada si falta (expulsa la menos usada)."""
        historia = self._marcas.get(key)
        if historia is None:
            if len(self._marcas) >= self._max_keys:
                self._marcas.popitem(last=False)
            historia = deque()
            self._marcas[key] = historia
        else:
            self._marcas.move_to_end(key)
        while historia and now - historia[0] >= window_s:
            historia.popleft()
        return historia

    async def hit(
        self, key: tuple[str, str], now: float, limit: int, window_s: int
    ) -> tuple[bool, int]:
        async with self._lock:
            historia = self._historia(key, now, window_s)
            permitido, espera = allow(historia, now, limit, window_s)
            if permitido:
                historia.append(now)
            return permitido, espera

    async def peek(
        self, key: tuple[str, str], now: float, limit: int, window_s: int
    ) -> tuple[bool, int]:
        """Como `hit`, sin registrar el intento; una clave ausente no se crea."""
        async with self._lock:
            if key not in self._marcas:
                return allow((), now, limit, window_s)
            return allow(self._historia(key, now, window_s), now, limit, window_s)

    async def release(self, key: tuple[str, str], stamp: float) -> bool:
        """Quita una marca `stamp` de la clave (la de una reserva); `False` si ya no estaba."""
        async with self._lock:
            historia = self._marcas.get(key)
            if historia is None or stamp not in historia:
                return False
            historia.remove(stamp)
            return True

    async def add(self, key: tuple[str, str], now: float, window_s: int) -> None:
        """Registra una marca sin comprobar el tope (los fallos de login, H-4)."""
        async with self._lock:
            self._historia(key, now, window_s).append(now)

    async def count(self, key: tuple[str, str], now: float, window_s: int) -> int:
        """Marcas de la clave dentro de la ventana; una clave ausente no se crea (S3-D44)."""
        async with self._lock:
            historia = self._marcas.get(key)
            if historia is None:
                return 0
            return sum(1 for t in historia if now - t < window_s)

    async def forget(self, key: tuple[str, str]) -> int:
        """Borra la clave y sus subclaves `clave|...` del mismo bucket; devuelve cuántas."""
        bucket, clave = key
        prefijo = f"{clave}|"
        async with self._lock:
            borrar = [
                k
                for k in self._marcas
                if k[0] == bucket and (k[1] == clave or k[1].startswith(prefijo))
            ]
            for k in borrar:
                del self._marcas[k]
            return len(borrar)


_limits: dict[KeyKind, int] = dict.fromkeys(KEY_KINDS, DEFAULT_MAX_KEYS)
_stores: dict[KeyKind, SlidingWindowStore] = {}


def reset_store() -> None:
    """Vacía todos los almacenes (pruebas; en el api lo hace recrear el contenedor)."""
    _stores.clear()
    global _reveal_alertas
    _reveal_alertas = None


def configure_store_limits(limits: Mapping[KeyKind, int]) -> None:
    """Tope de claves por tipo de almacén; vacía los almacenes para aplicar los topes."""
    for kind, tope in limits.items():
        if kind not in KEY_KINDS or tope <= 0:
            raise ValueError(f"tope de almacén inválido: {kind}")
        _limits[kind] = tope
    reset_store()


def store_for(kind: KeyKind) -> SlidingWindowStore:
    """El almacén de ese tipo de clave, creado con su tope la primera vez."""
    store = _stores.get(kind)
    if store is None:
        store = SlidingWindowStore(_limits[kind])
        _stores[kind] = store
    return store


def ip_bucket_key(ip: str, *, ipv4_prefix: int = 24) -> str:
    """Red de la IP: IPv4 con `ipv4_prefix`, IPv6 /64; una cadena que no es IP queda igual.

    Una IPv4 mapeada en IPv6 (`::ffff:a.b.c.d`) cuenta como su IPv4: si no, todos los clientes
    que el socket reporte así compartirían un solo /64.
    """
    try:
        leida = ip_address(ip)
    except ValueError:
        return ip
    mapeada = leida.ipv4_mapped if isinstance(leida, IPv6Address) else None
    direccion = mapeada or leida
    prefijo = ipv4_prefix if direccion.version == 4 else 64
    return str(ip_network(f"{direccion}/{prefijo}", strict=False))


def _ahora() -> float:
    return current_clock().now_utc().timestamp()


async def enforce(
    bucket: str,
    key: str,
    *,
    limit: int,
    window_s: int,
    kind: KeyKind = "account",
    count: bool = True,
    log_key: bool = False,
) -> None:
    """Límite por clave arbitraria: lanza `TooManyRequestsError`; con `log_key=False` el log
    guarda solo el bucket. Con `count=False` solo comprueba (H-4: antes de argon2)."""
    store = store_for(kind)
    ahora = _ahora()
    if count:
        permitido, espera = await store.hit((bucket, key), ahora, limit, window_s)
    else:
        permitido, espera = await store.peek((bucket, key), ahora, limit, window_s)
    if not permitido:
        extra: dict[str, object] = {"bucket": bucket, "retry_after": espera}
        if log_key:
            extra["rate_key"] = key
        logger.warning("rate limit", extra=extra)
        raise TooManyRequestsError(espera)


async def reserve(
    bucket: str, key: str, *, limit: int, window_s: int, kind: KeyKind = "account"
) -> float:
    """Reserva un cupo de forma atómica (comprueba y registra bajo el mismo candado) y devuelve
    la marca para `release`; sin cupo lanza `TooManyRequestsError` (log solo con el bucket).
    Revisión Python M2: una ráfaga paralela no puede pasar toda la comprobación antes de que
    alguna sume."""
    ahora = _ahora()
    permitido, espera = await store_for(kind).hit((bucket, key), ahora, limit, window_s)
    if not permitido:
        logger.warning("rate limit", extra={"bucket": bucket, "retry_after": espera})
        raise TooManyRequestsError(espera)
    return ahora


async def release(bucket: str, key: str, stamp: float, *, kind: KeyKind = "account") -> bool:
    """Devuelve el cupo de una reserva (`stamp` de `reserve`); `False` si ya no estaba."""
    return await store_for(kind).release((bucket, key), stamp)


async def record(bucket: str, key: str, *, window_s: int, kind: KeyKind = "account") -> None:
    """Registra un intento (un fallo de login, H-4) sin comprobar."""
    await store_for(kind).add((bucket, key), _ahora(), window_s)


async def forget(bucket: str, key: str, *, kind: KeyKind = "account") -> int:
    """Olvida la clave y sus subclaves `clave|...` (unlock, S2-D10); devuelve cuántas."""
    return await store_for(kind).forget((bucket, key))


def rate_limits_from(settings: Settings) -> dict[str, tuple[int, int]]:
    """`{bucket: (límite, ventana_s)}` de las rutas por IP (E5)."""
    return {
        "login": (settings.LOGIN_IP_LIMIT, settings.LOGIN_IP_WINDOW_S),
        "refresh": (settings.REFRESH_IP_LIMIT, DEFAULT_WINDOW_S),
        "reset": (settings.RESET_IP_LIMIT, DEFAULT_WINDOW_S),
        "forgot": (settings.FORGOT_IP_LIMIT, DEFAULT_WINDOW_S),
        "logout": (settings.LOGOUT_IP_LIMIT, DEFAULT_WINDOW_S),
        # S8-D33: la TV; `tv-fail` es por IP (token inválido) y `tv` por token (`KeyKind account`).
        # `tv` solo guarda aquí su tope: NUNCA con `rate_limit("tv")` (contaría por IP; lo vigila
        # `tests/architecture/test_tv_bucket_not_by_ip.py`). C2 usa `enforce(..., kind="account")`
        # con `hash_opaque_token(token)[:16]`.
        "tv-fail": (settings.TV_IP_LIMIT, DEFAULT_WINDOW_S),
        "tv": (settings.TV_TOKEN_LIMIT, DEFAULT_WINDOW_S),
    }


def rate_limit(
    bucket: str, limit: int = DEFAULT_LIMIT, window_s: int = DEFAULT_WINDOW_S
) -> Callable[..., Awaitable[None]]:
    """Dependencia de FastAPI: `dependencies=[Depends(rate_limit("login"))]`."""

    async def _dependencia(request: Request) -> None:
        estado = request.app.state
        redes: Sequence[IPv4Network | IPv6Network] = getattr(estado, "trusted_proxies", ())
        topes: Mapping[str, tuple[int, int]] = getattr(estado, "rate_limits", {})
        tope, ventana = topes.get(bucket, (limit, window_s))
        ip = client_ip(request, redes)
        clave = ip_bucket_key(ip, ipv4_prefix=32)  # IPv4 exacta, IPv6 por /64
        permitido, espera = await store_for("ip").hit((bucket, clave), _ahora(), tope, ventana)
        if not permitido:
            logger.warning("rate limit", extra={"bucket": bucket, "ip": ip, "retry_after": espera})
            raise TooManyRequestsError(espera)

    _dependencia.__apex_rate_limit__ = bucket  # type: ignore[attr-defined]
    return _dependencia


# Topes por usuario autenticado (S3-D59, S3-D76; E10 y E15) ---------------------------------

USER_LIMITS: Final[dict[str, tuple[int, int]]] = {
    "members-write": (60, 60),
    "members-search": (60, 60),
    "members-detail": (120, 60),
    "members-reveal": (30, 60),
    "members-reveal-hour": (200, 3600),
    "members-reveal-day": (600, 86400),
    "memberships-write": (30, 60),
    "payments-write": (30, 60),
    "admin-write": (30, 60),
    # S4A-B3: `staff-read` (S4A-D45, M-1) y la verificación de la cadena (S4A-D47, M-3).
    "staff-read": (120, 60),
    "audit-verify": (3, 60),
    "audit-verify-hour": (20, 3600),
    # S5-D81: avisos y exportaciones (rutas en B5 y B12).
    "notifications-write": (30, 60),
    "export": (2, 60),
    "export-hour": (6, 3600),
    "export-day": (20, 86400),
    # S6-D57: adjuntos, rotación de llaves y CBOM (rutas en C2, C4, B3 y R1).
    "attachments-upload": (10, 60),
    "attachments-photo": (600, 60),
    "attachments-download": (30, 60),
    "attachments-download-hour": (200, 3600),
    "keys-rotate": (3, 60),
    "keys-rotate-hour": (10, 3600),
    "cbom-export": (2, 60),
    # S7-D19: escrituras de clases (franjas, sesiones) y de asistencia (rutas en A2/B2 y C3).
    "classes-write": (30, 60),
    "attendance-write": (60, 60),
    # S8-D22: movimientos, benchmarks, WODs y asignación (`wods-write`, rutas desde A1) y
    # resultados (`results-write`, desde B1). 27 cubetas y 26 variables `USER_*` (S8-D22).
    "wods-write": (30, 60),
    "results-write": (60, 60),
    # S9-D17: perfil del atleta (medidas y récords; ruta desde S9-A1). 28 cubetas y 27 variables.
    "athletes-write": (30, 60),
    # S10-D43, S10-D77 (9): portal del socio, 36 cubetas y 35 variables `USER_*`. `password-change`
    # (5 cada 15 min) cuenta todos los intentos y convive con `change-password-user` (fallos).
    "portal-read": (120, 60),
    "portal-write": (20, 60),
    "portal-write-day": (200, 86400),
    "portal-reveal": (10, 60),
    "portal-reveal-day": (100, 86400),
    "portal-receipt": (10, 60),
    "portal-receipt-day": (50, 86400),
    "password-change": (5, 900),
}
"""Catálogo de buckets por usuario: `{bucket: (tope por defecto, ventana_s)}`. Los topes
vigentes salen de `Settings` con `user_limits_from` y viven en `app.state.user_limits`."""

PII_SEARCH_BUCKET: Final = "members-search"
"""Bucket de toda búsqueda libre sobre datos de personas (`q` en socios, membresías y pagos)."""


def user_limits_from(settings: Settings) -> dict[str, tuple[int, int]]:
    """Las claves de `USER_LIMITS` con los topes de las `USER_*` de `Settings` (E15) y las
    ventanas del catálogo."""
    topes = {
        "members-write": settings.USER_MEMBERS_WRITE_LIMIT_PER_MIN,
        "members-search": settings.USER_SEARCH_LIMIT_PER_MIN,
        "members-detail": settings.USER_DETAIL_LIMIT_PER_MIN,
        "members-reveal": settings.USER_REVEAL_LIMIT_PER_MIN,
        "members-reveal-hour": settings.USER_REVEAL_LIMIT_PER_HOUR,
        "members-reveal-day": settings.USER_REVEAL_LIMIT_PER_DAY,
        "memberships-write": settings.USER_WRITE_LIMIT_PER_MIN,
        "payments-write": settings.USER_WRITE_LIMIT_PER_MIN,
        "admin-write": settings.USER_ADMIN_WRITE_LIMIT_PER_MIN,
        "staff-read": settings.USER_READ_LIMIT_PER_MIN,
        "audit-verify": settings.USER_AUDIT_VERIFY_LIMIT_PER_MIN,
        "audit-verify-hour": settings.USER_AUDIT_VERIFY_LIMIT_PER_HOUR,
        "notifications-write": settings.USER_NOTIFICATIONS_WRITE_LIMIT_PER_MIN,
        "export": settings.USER_EXPORT_LIMIT_PER_MIN,
        "export-hour": settings.USER_EXPORT_LIMIT_PER_HOUR,
        "export-day": settings.USER_EXPORT_LIMIT_PER_DAY,
        "attachments-upload": settings.USER_ATTACHMENTS_UPLOAD_LIMIT_PER_MIN,
        "attachments-photo": settings.USER_ATTACHMENTS_PHOTO_LIMIT_PER_MIN,
        "attachments-download": settings.USER_ATTACHMENTS_DOWNLOAD_LIMIT_PER_MIN,
        "attachments-download-hour": settings.USER_ATTACHMENTS_DOWNLOAD_LIMIT_PER_HOUR,
        "keys-rotate": settings.USER_KEYS_ROTATE_LIMIT_PER_MIN,
        "keys-rotate-hour": settings.USER_KEYS_ROTATE_LIMIT_PER_HOUR,
        "cbom-export": settings.USER_CBOM_EXPORT_LIMIT_PER_MIN,
        "classes-write": settings.USER_CLASSES_WRITE_LIMIT_PER_MIN,
        "attendance-write": settings.USER_ATTENDANCE_WRITE_LIMIT_PER_MIN,
        "wods-write": settings.USER_WODS_WRITE_LIMIT_PER_MIN,
        "results-write": settings.USER_RESULTS_WRITE_LIMIT_PER_MIN,
        "athletes-write": settings.USER_ATHLETES_WRITE_LIMIT_PER_MIN,
        "portal-read": settings.USER_PORTAL_READ_LIMIT_PER_MIN,
        "portal-write": settings.USER_PORTAL_WRITE_LIMIT_PER_MIN,
        "portal-write-day": settings.USER_PORTAL_WRITE_LIMIT_PER_DAY,
        "portal-reveal": settings.USER_PORTAL_REVEAL_LIMIT_PER_MIN,
        "portal-reveal-day": settings.USER_PORTAL_REVEAL_LIMIT_PER_DAY,
        "portal-receipt": settings.USER_PORTAL_RECEIPT_LIMIT_PER_MIN,
        "portal-receipt-day": settings.USER_PORTAL_RECEIPT_LIMIT_PER_DAY,
        "password-change": settings.USER_PASSWORD_CHANGE_LIMIT_PER_15MIN,
    }
    return {bucket: (topes[bucket], ventana) for bucket, (_, ventana) in USER_LIMITS.items()}


async def enforce_user_limit(request: Request, bucket: str, user_id: UUID) -> None:
    """Límite por usuario (`kind="user"`) con el tope de `request.app.state.user_limits`;
    `KeyError` si `bucket` no está en el catálogo. Lanza `TooManyRequestsError`. El log del
    429 guarda solo el bucket (nunca el usuario)."""
    if bucket not in USER_LIMITS:
        raise KeyError(bucket)
    topes: Mapping[str, tuple[int, int]] = getattr(request.app.state, "user_limits", USER_LIMITS)
    tope, ventana = topes[bucket]
    await enforce(bucket, str(user_id), limit=tope, window_s=ventana, kind="user")


async def usage(bucket: str, key: str, *, window_s: int, kind: KeyKind = "user") -> int:
    """Intentos registrados de `(bucket, key)` dentro de la ventana (S3-D44); no crea la clave."""
    return await store_for(kind).count((bucket, key), _ahora(), window_s)


REVEAL_ALERT_WINDOW_S: Final = 3600
"""Una alerta `reveal_volume` por usuario y hora (S9-D5)."""
REVEAL_HOUR_BUCKET: Final = "members-reveal-hour"
"""La ventana del aviso `reveal volume` (S3-D44; S9-D5 lo mueve aquí desde `members/router.py`)."""

REVEAL_ALERT_MAX_KEYS: Final = DEFAULT_MAX_KEYS
"""Tope de usuarios recordados por la alerta `reveal_volume`; el almacén expulsa el menos usado."""

_reveal_alertas: SlidingWindowStore | None = None
"""Memoria de «una alerta por usuario y hora»: un `SlidingWindowStore` (tope de claves y expulsión)
con tope 1 y ventana de una hora; del proceso, `reset_store` lo suelta."""


def _reveal_alertas_store() -> SlidingWindowStore:
    global _reveal_alertas
    if _reveal_alertas is None:
        _reveal_alertas = SlidingWindowStore(REVEAL_ALERT_MAX_KEYS)
    return _reveal_alertas


async def warn_reveal_volume(request: Request, user_id: UUID) -> None:
    """S3-D44 (M-1): `reveal volume` cuando el usuario pasa de la mitad de su cupo horario. El
    conteo incluye la petición actual (con un tope de 200, la 101 avisa y la 100 no); el registro
    lleva el usuario y el conteo, nunca el socio ni el valor.

    S9-D5: además alerta al equipo con `alert("reveal_volume", revelados=N)` una vez por usuario y
    hora; el contexto lleva solo el conteo (nunca el id del usuario, `core/alerts.py`). La alerta va
    en su propio `try`: un fallo del canal o del contexto nunca vuelve 500 a un `reveal`."""
    topes: Mapping[str, tuple[int, int]] = getattr(request.app.state, "user_limits", USER_LIMITS)
    tope, ventana = topes[REVEAL_HOUR_BUCKET]
    conteo = await usage(REVEAL_HOUR_BUCKET, str(user_id), window_s=ventana)
    if conteo * 2 <= tope:
        return
    logger.warning("reveal volume", extra={"user_id": str(user_id), "count": conteo})
    ahora = _ahora()
    clave = str(user_id)
    permitido, _ = await _reveal_alertas_store().hit(
        ("reveal-alert", clave), ahora, 1, REVEAL_ALERT_WINDOW_S
    )
    if not permitido:
        return
    try:
        alert("reveal_volume", revelados=conteo)
    except Exception as error:
        # Solo el tipo: el contexto y el usuario no se registran aquí.
        logger.warning("reveal volume alert failed", extra={"error_type": type(error).__name__})
