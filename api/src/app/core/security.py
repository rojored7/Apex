"""Seguridad de la plataforma (US-023 A-1, US-032, US-033; US-034/035 agregan `Principal`,
`PrincipalLoader` y `require_role`).

Es, junto con `core/crypto`, el único lugar que importa `cryptography`, `jwt`, `argon2` y
`hashlib` (regla 8 del bus, lint `banned-api`). No importa ningún módulo: recibe `user_id`,
`role` y `member_id` como valores, nunca el modelo `User`.

- Llaves JWT Ed25519: `generate_jwt_keypair_pem` (las crea `init-keys`), `load_jwt_keys`
  (lee `JWT_PRIVATE_KEY_PATH`, exige Ed25519, deriva la pública y, si viene
  `JWT_PUBLIC_KEY_PATH`, comprueba que coincide; nunca imprime contenido).
- Contraseñas (US-032): argon2id con parámetros de `Settings`; política N-10
  (`PASSWORD_MIN_LENGTH` y lista corta de comunes en `common_passwords.txt`). `hash_password`
  y `verify_password` cuestan CPU: el service de auth los envuelve en
  `anyio.to_thread.run_sync`. `dummy_verify` iguala el tiempo de un correo inexistente.
- Sesiones (US-033): access JWT `EdDSA` de `ACCESS_TOKEN_TTL_S` con tolerancia
  `JWT_LEEWAY_S` (N-14); la lista de algoritmos es fija y nunca hay `verify_signature=False`.
  `TokenExpired` solo para vencido con firma válida (401 `token_expired`); todo lo demás es
  `TokenInvalid` (401 `unauthorized`). El refresh es opaco (32 bytes base64url) y solo se
  persiste su SHA-256 (`hash_opaque_token`, también para los tokens de un solo uso).
`configure_security(settings)` lo llama el lifespan de `create_app`, el worker y el CLI.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
from dataclasses import dataclass, replace
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Final, Literal
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import HashingError, InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.clock import Clock
from app.core.config import PASSWORD_MIN_LENGTH_FLOOR, Settings

Role = Literal["admin", "coach", "member"]
ROLES: Final[tuple[str, ...]] = ("admin", "coach", "member")
WeakReason = Literal["too_short", "too_common", "too_long"]
# Tope de longitud de contraseña (L-5 del Sprint 1, S2-D30): `too_long` se revisa primero.
PASSWORD_MAX_LENGTH: Final = 128
# Mínimo del contrato (M5 de la revisión general): `min_length` de `new_password` en el OpenAPI y
# piso de `Settings.PASSWORD_MIN_LENGTH` en producción; la política efectiva es la de `Settings`.
PASSWORD_MIN_LENGTH: Final = PASSWORD_MIN_LENGTH_FLOOR
JWT_ALGORITHM: Final = "EdDSA"
REQUIRED_CLAIMS: Final[tuple[str, ...]] = ("exp", "iat", "sub", "role", "jti")
OPAQUE_TOKEN_BYTES: Final = 32
OPAQUE_TOKEN_MAX_LENGTH: Final = 128


class StartupError(RuntimeError):
    """El arranque no puede continuar (llave JWT ausente o inválida)."""


class WeakPasswordError(ValueError):
    """La contraseña no cumple la política (N-10). El mensaje nunca la incluye."""

    def __init__(self, reason: WeakReason) -> None:
        super().__init__(f"contraseña débil: {reason}")
        self.reason: WeakReason = reason


class TokenExpired(Exception):
    """Access token vencido con firma válida (401 `token_expired`)."""


class TokenInvalid(Exception):
    """Cualquier otro fallo del token (401 `unauthorized`)."""


@dataclass(frozen=True)
class JwtKeys:
    private_pem: bytes
    public_pem: bytes

    def __repr__(self) -> str:
        return "JwtKeys(•••)"


@dataclass(frozen=True)
class AccessClaims:
    sub: UUID
    role: Role
    member_id: UUID | None
    iat: int
    exp: int
    jti: str
    kiosk: bool = False


# Llaves JWT -----------------------------------------------------------------------------


def generate_jwt_keypair_pem() -> tuple[bytes, bytes]:
    """Par Ed25519 nuevo: (privada PKCS8 PEM sin cifrar, pública SubjectPublicKeyInfo PEM)."""
    privada = Ed25519PrivateKey.generate()
    return _private_pem(privada), _public_pem(privada)


def public_pem_from_private_pem(private_pem: bytes) -> bytes:
    """La pública PEM que corresponde a una privada PEM existente (sin contraseña)."""
    return _public_pem(_load_private(private_pem))


def _load_private(private_pem: bytes) -> Ed25519PrivateKey:
    privada = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(privada, Ed25519PrivateKey):
        raise ValueError("la llave JWT debe ser Ed25519")
    return privada


def _private_pem(privada: Ed25519PrivateKey) -> bytes:
    return privada.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _public_pem(privada: Ed25519PrivateKey) -> bytes:
    return privada.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _check_private_key_file(ruta: Path) -> None:
    """Archivo regular y sin permisos de grupo u otros (fuera de NTFS), como la KEK (H-1)."""
    try:
        st = ruta.stat()
    except OSError:
        raise StartupError(
            f"JWT_PRIVATE_KEY_PATH: archivo inexistente o ilegible ({ruta})"
        ) from None
    if not stat.S_ISREG(st.st_mode):
        raise StartupError(f"JWT_PRIVATE_KEY_PATH: no es un archivo regular ({ruta})")
    if os.name != "nt" and stat.S_IMODE(st.st_mode) & 0o077:
        raise StartupError(f"JWT_PRIVATE_KEY_PATH: permisos inseguros en {ruta}: debe ser 600")


def load_jwt_keys(settings: Settings) -> JwtKeys:
    """Lee la privada del volumen `keys` y deriva la pública. Falla sin mostrar contenido."""
    ruta = settings.JWT_PRIVATE_KEY_PATH
    _check_private_key_file(ruta)
    try:
        private_pem = ruta.read_bytes()
    except OSError:
        raise StartupError(
            f"JWT_PRIVATE_KEY_PATH: archivo inexistente o ilegible ({ruta})"
        ) from None
    if not private_pem.strip():
        raise StartupError(f"JWT_PRIVATE_KEY_PATH: archivo vacío ({ruta})")
    try:
        privada = _load_private(private_pem)
    except ValueError:
        raise StartupError("JWT_PRIVATE_KEY_PATH: la llave debe ser Ed25519 en PEM PKCS8") from None
    public_pem = _public_pem(privada)
    if settings.JWT_PUBLIC_KEY_PATH is not None:
        try:
            declarada = settings.JWT_PUBLIC_KEY_PATH.read_bytes()
        except OSError:
            raise StartupError("JWT_PUBLIC_KEY_PATH: archivo inexistente o ilegible") from None
        if declarada.strip() != public_pem.strip():
            raise StartupError("JWT_PUBLIC_KEY_PATH: la pública no corresponde a la privada")
    return JwtKeys(private_pem=private_pem, public_pem=public_pem)


_jwt_keys: JwtKeys | None = None
_jwt_private: Ed25519PrivateKey | None = None
_ttl_s = 900
_leeway_s = 30


def configure_jwt(keys: JwtKeys | None, *, ttl_s: int = 900, leeway_s: int = 30) -> None:
    global _jwt_keys, _jwt_private, _ttl_s, _leeway_s
    _jwt_keys = keys
    _jwt_private = _load_private(keys.private_pem) if keys is not None else None
    _ttl_s = ttl_s
    _leeway_s = leeway_s


def _keys() -> tuple[JwtKeys, Ed25519PrivateKey]:
    if _jwt_keys is None or _jwt_private is None:
        raise StartupError("las llaves JWT no están configuradas (configure_security)")
    return _jwt_keys, _jwt_private


def access_claims(
    user_id: UUID,
    role: Role,
    member_id: UUID | None,
    now: datetime,
    *,
    ttl_s: int = 900,
    kiosk: bool = False,
) -> dict[str, object]:
    """Claims del access token (pura): `sub`, `role`, `member_id`, `iat`, `exp`, `jti` y, solo en
    una sesión de quiosco (S7-D41), `kiosk: true`."""
    iat = int(now.timestamp())
    claims: dict[str, object] = {
        "sub": str(user_id),
        "role": role,
        "member_id": str(member_id) if member_id is not None else None,
        "iat": iat,
        "exp": iat + ttl_s,
        "jti": str(uuid4()),
    }
    if kiosk:
        claims["kiosk"] = True
    return claims


def create_access_token(
    user_id: UUID, role: Role, member_id: UUID | None, clock: Clock, *, kiosk: bool = False
) -> str:
    _, privada = _keys()
    claims = access_claims(user_id, role, member_id, clock.now_utc(), ttl_s=_ttl_s, kiosk=kiosk)
    return jwt.encode(claims, privada, algorithm=JWT_ALGORITHM, headers={"typ": "JWT"})


def decode_access_token(token: str, clock: Clock) -> AccessClaims:
    keys, _ = _keys()
    ahora = int(clock.now_utc().timestamp())
    try:
        # La firma y los claims obligatorios los valida PyJWT; `exp` e `iat` se comparan
        # aquí contra `core/clock` (único reloj del api), con la tolerancia N-14.
        datos: dict[str, Any] = jwt.decode(
            token,
            keys.public_pem,
            algorithms=[JWT_ALGORITHM],
            options={"require": list(REQUIRED_CLAIMS), "verify_exp": False, "verify_iat": False},
        )
    except jwt.PyJWTError:
        raise TokenInvalid from None
    try:
        exp, iat = int(datos["exp"]), int(datos["iat"])
    except (TypeError, ValueError):
        raise TokenInvalid from None
    if iat - _leeway_s > ahora:
        raise TokenInvalid  # emitido en el futuro
    if exp + _leeway_s < ahora:
        raise TokenExpired
    role = datos.get("role")
    if role not in ROLES:
        raise TokenInvalid
    try:
        sub = UUID(str(datos["sub"]))
        member = datos.get("member_id")
        member_id = UUID(str(member)) if member is not None else None
    except ValueError:
        raise TokenInvalid from None
    return AccessClaims(
        sub=sub,
        role=role,
        member_id=member_id,
        iat=int(datos["iat"]),
        exp=int(datos["exp"]),
        jti=str(datos["jti"]),
        kiosk=datos.get("kiosk") is True,
    )


def new_opaque_token() -> str:
    """32 bytes aleatorios en base64url sin relleno (refresh y tokens de un solo uso)."""
    return secrets.token_urlsafe(OPAQUE_TOKEN_BYTES)


def hash_opaque_token(token: str) -> str:
    """SHA-256 hexadecimal del token: lo único que se persiste (N-13)."""
    try:
        return hashlib.sha256(token.encode("ascii")).hexdigest()
    except UnicodeEncodeError:
        raise TokenInvalid from None


def opaque_token_matches(token: str, stored_hash: str) -> bool:
    """`True` si el SHA-256 de `token` es `stored_hash` (S8-D30, L-1): comparación en tiempo
    constante, tope `OPAQUE_TOKEN_MAX_LENGTH` y solo ASCII; nunca lanza (falso en todo lo demás)."""
    if not token or len(token) > OPAQUE_TOKEN_MAX_LENGTH:
        return False
    try:
        calculado = hashlib.sha256(token.encode("ascii")).hexdigest().encode("ascii")
        guardado = stored_hash.encode("ascii")
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(calculado, guardado)


def new_refresh_token() -> tuple[str, str]:
    token = new_opaque_token()
    return token, hash_opaque_token(token)


# Contraseñas ----------------------------------------------------------------------------


def _load_common_passwords() -> frozenset[str]:
    texto = resources.files("app.core").joinpath("common_passwords.txt").read_text("utf-8")
    return frozenset(linea.strip().lower() for linea in texto.splitlines() if linea.strip())


COMMON_PASSWORDS: Final[frozenset[str]] = _load_common_passwords()

_hasher = PasswordHasher(type=Type.ID)
_min_length = PASSWORD_MIN_LENGTH


def configure_password_hasher(time_cost: int, memory_cost_kib: int, parallelism: int) -> None:
    global _hasher
    _hasher = PasswordHasher(
        time_cost=time_cost, memory_cost=memory_cost_kib, parallelism=parallelism, type=Type.ID
    )
    _refresh_dummy()


def configure_password_policy(min_length: int) -> None:
    global _min_length
    _min_length = min_length


def validate_password_policy(plain: str) -> None:
    """Orden fijo: `too_long`, `too_short`, `too_common`. El mensaje nunca lleva la clave."""
    if len(plain) > PASSWORD_MAX_LENGTH:
        raise WeakPasswordError("too_long")
    if len(plain) < _min_length:
        raise WeakPasswordError("too_short")
    if plain.lower() in COMMON_PASSWORDS:
        raise WeakPasswordError("too_common")


def hash_password(plain: str) -> str:
    validate_password_policy(plain)
    return _hasher.hash(plain)


def verify_password(hash_: str, plain: str) -> bool:
    try:
        return bool(_hasher.verify(hash_, plain))
    except (VerifyMismatchError, InvalidHashError, VerificationError, HashingError):
        return False


def needs_rehash(hash_: str) -> bool:
    try:
        return bool(_hasher.check_needs_rehash(hash_))
    except (InvalidHashError, VerificationError, ValueError):
        return True


_dummy_hash = ""


def _refresh_dummy() -> None:
    global _dummy_hash
    _dummy_hash = _hasher.hash(secrets.token_urlsafe(24))


_refresh_dummy()


def dummy_verify(plain: str) -> None:
    """Verifica contra un hash ficticio: un correo inexistente tarda lo mismo que uno real."""
    verify_password(_dummy_hash, plain)


# Arranque -------------------------------------------------------------------------------


def configure_security(settings: Settings) -> None:
    """Carga las llaves JWT y fija parámetros de argon2 y política desde `Settings`."""
    configure_password_hasher(
        settings.ARGON2_TIME_COST, settings.ARGON2_MEMORY_COST_KIB, settings.ARGON2_PARALLELISM
    )
    configure_password_policy(settings.PASSWORD_MIN_LENGTH)
    configure_jwt(
        load_jwt_keys(settings), ttl_s=settings.ACCESS_TOKEN_TTL_S, leeway_s=settings.JWT_LEEWAY_S
    )


# US-034 (current_user, require_role) y US-035 (rutas con rol) ------------------------
#
# `PrincipalLoader` es un puerto que define core y que `modules/auth/service.py` implementa y
# registra al importarse (como `events.subscribe`), para que core nunca importe un módulo.
# `current_user` lee `Authorization: Bearer`, decodifica, rechaza `SYSTEM_USER_ID` (N-15),
# pide al cargador el estado vigente (rol de la base, no del claim), rechaza un access con
# `iat` anterior a `tokens_valid_after` (H-3), refresca el keyring solo entonces (S2-D11) y fija
# `current_actor` sin resetearlo: el commit de `SessionDep` corre en su teardown (al terminar la
# función de la ruta, antes de responder; N-1) y lo necesita; lo limpia `RequestLogMiddleware`
# al terminar la petición. `current_user` pide la sesión con el mismo `SessionDep` que las rutas:
# una sola sesión por petición. Toda 401 lleva `WWW-Authenticate: Bearer`
# y el mismo mensaje genérico; `token_expired` solo para un access vencido con firma válida.
# `PUBLIC_ROUTES` es la única lista blanca (sin decorador `@public`); la prueba de arquitectura
# `test_every_route_has_role.py` exige rol en todo lo demás, y la TV solo entra con la marca
# `__apex_device_token__` (N-44, US-175).

from collections.abc import Awaitable, Callable  # noqa: E402
from typing import Protocol  # noqa: E402

from fastapi import Depends, FastAPI, Request  # noqa: E402
from fastapi.dependencies.models import Dependant  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.clock import get_clock  # noqa: E402
from app.core.context import SYSTEM_USER_ID, current_actor  # noqa: E402
from app.core.crypto.keyring import refresh_current  # noqa: E402
from app.core.db import SessionDep  # noqa: E402
from app.core.errors import ForbiddenError, UnauthorizedError  # noqa: E402

SESSION_INVALID_MESSAGE: Final = "Sesión no válida."
API_V1_PREFIX: Final = "/api/v1"  # igual a `main.API_PREFIX` (lo comprueba test_kiosk_routes)
KIOSK_MODE_MESSAGE: Final = "Esta pantalla está en modo quiosco: sal con tu contraseña."
PASSWORD_CHANGE_REQUIRED_MESSAGE: Final = "Debes cambiar tu contraseña para continuar."  # noqa: S105


@dataclass(frozen=True)
class Principal:
    """Estado vigente del usuario autenticado, leído de la base en cada petición.

    `must_change_password` (M-8) y `tokens_valid_after` (H-3: un access con `iat` anterior se
    rechaza) llevan valor por defecto para no romper las construcciones posicionales (E8).
    """

    user_id: UUID
    role: Role
    member_id: UUID | None
    must_change_password: bool = False
    tokens_valid_after: datetime | None = None
    kiosk: bool = False  # S7-D41: el access lleva la marca del quiosco (la pone `current_user`)


class PrincipalLoader(Protocol):
    async def __call__(self, session: AsyncSession, user_id: UUID) -> Principal | None: ...


_principal_loader: PrincipalLoader | None = None


def register_principal_loader(loader: PrincipalLoader) -> None:
    global _principal_loader
    _principal_loader = loader


def get_principal_loader() -> PrincipalLoader:
    if _principal_loader is None:
        raise RuntimeError("no hay PrincipalLoader registrado (módulo auth)")
    return _principal_loader


def _reset_principal_loader_for_tests() -> None:
    global _principal_loader
    _principal_loader = None


def role_allowed(user_role: Role, allowed: frozenset[Role]) -> bool:
    return user_role in allowed


def issued_before_cutoff(iat: int, tokens_valid_after: datetime | None) -> bool:
    """H-3 (pura): un access con `iat` anterior al corte ya no vale. Se compara en segundos
    enteros; un `iat` igual al corte (emitido en el mismo segundo, después) pasa."""
    if tokens_valid_after is None:
        return False
    return iat < int(tokens_valid_after.timestamp())


def _bearer_token(request: Request) -> str:
    cabecera = request.headers.get("Authorization", "")
    partes = cabecera.split()
    if len(partes) != 2 or partes[0].lower() != "bearer" or not partes[1]:
        raise UnauthorizedError("unauthorized", SESSION_INVALID_MESSAGE)
    return partes[1]


def _kiosk_route_allowed(request: Request) -> bool:
    """S7-D41: con la marca solo pasan las rutas de `KIOSK_ALLOWED_ROUTES`. Se compara la
    plantilla de la ruta (nunca la URL concreta); sin ruta resuelta se niega."""
    ruta = request.scope.get("route")
    plantilla = getattr(ruta, "path", None)
    if not isinstance(plantilla, str):
        return False
    if not plantilla.startswith(API_V1_PREFIX):  # el router incluido guarda la ruta sin prefijo
        plantilla = API_V1_PREFIX + plantilla
    return (request.method, plantilla) in KIOSK_ALLOWED_ROUTES


async def current_user(
    request: Request,
    session: SessionDep,
) -> Principal:
    token = _bearer_token(request)
    try:
        claims = decode_access_token(token, get_clock())
    except TokenExpired:
        raise UnauthorizedError("token_expired", SESSION_INVALID_MESSAGE) from None
    except TokenInvalid:
        raise UnauthorizedError("unauthorized", SESSION_INVALID_MESSAGE) from None
    if claims.sub == SYSTEM_USER_ID:
        raise UnauthorizedError("unauthorized", SESSION_INVALID_MESSAGE)
    if claims.kiosk and not _kiosk_route_allowed(request):
        raise ForbiddenError("kiosk_mode", KIOSK_MODE_MESSAGE)
    principal = await get_principal_loader()(session, claims.sub)
    if principal is None or issued_before_cutoff(claims.iat, principal.tokens_valid_after):
        raise UnauthorizedError("unauthorized", SESSION_INVALID_MESSAGE)
    if claims.kiosk:
        principal = replace(principal, kiosk=True)
    await refresh_current(session)
    current_actor.set(principal.user_id)
    return principal


def require_role(
    *roles: Role, allow_pending_password: bool = False
) -> Callable[..., Awaitable[Principal]]:
    """Dependencia por ruta: exige `current_user` y uno de `roles`; marca `__apex_roles__`.

    `allow_pending_password` (M-8, S2-B3): solo `GET /auth/me` y `POST /auth/me/password` lo
    piden; las demás rutas responden 403 `password_change_required` a un principal con
    `must_change_password`. FastAPI resuelve las dependencias antes de validar el cuerpo, así
    que el 403 sale primero. El rol se revisa antes: un rol ajeno sigue siendo `forbidden`.
    """
    if not roles:
        raise ValueError("require_role exige al menos un rol")
    desconocidos = [r for r in roles if r not in ROLES]
    if desconocidos:
        raise ValueError(f"rol desconocido: {', '.join(desconocidos)}")
    permitidos: frozenset[Role] = frozenset(roles)

    async def _dependencia(principal: Principal = Depends(current_user)) -> Principal:  # noqa: B008
        if not role_allowed(principal.role, permitidos):
            raise ForbiddenError("forbidden")
        if principal.must_change_password and not allow_pending_password:
            raise ForbiddenError("password_change_required", PASSWORD_CHANGE_REQUIRED_MESSAGE)
        return principal

    _dependencia.__apex_roles__ = permitidos  # type: ignore[attr-defined]
    return _dependencia


# Alias de rol que usan los routers (S3-D59, D-2): una sola definición en todo el api.
StaffDep = Annotated[Principal, Depends(require_role("admin", "coach"))]
"""Principal de una ruta de personal (admin o coach)."""
AdminDep = Annotated[Principal, Depends(require_role("admin"))]
"""Principal de una ruta solo de admin."""


@dataclass(frozen=True)
class MemberSession:
    """El socio dueño de la petición en `/me/*` (S10-D27): ambos ids salen del `Principal`
    que `current_user` relee de la base, nunca del claim ni del cliente."""

    user_id: UUID
    member_id: UUID


_member_role_dependency = require_role("member")


async def require_member(
    principal: Principal = Depends(_member_role_dependency),  # noqa: B008
) -> MemberSession:
    """Dependencia de toda ruta `/me/*`: solo rol `member` (admin y coach, 403 `forbidden`; el
    cambio de contraseña pendiente, 403 `password_change_required`) y con socio vinculado (sin
    `member_id` en la base, 401). Marca `__apex_member_owner__` y `__apex_roles__`."""
    if principal.member_id is None:
        raise UnauthorizedError("unauthorized", SESSION_INVALID_MESSAGE)
    return MemberSession(user_id=principal.user_id, member_id=principal.member_id)


require_member.__apex_member_owner__ = True  # type: ignore[attr-defined]
require_member.__apex_roles__ = frozenset({"member"})  # type: ignore[attr-defined]

OwnerDep = Annotated[MemberSession, Depends(require_member)]
"""Socio dueño de una ruta `/me/*`: única fuente de `member_id` y `user_id` del portal."""


PUBLIC_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("GET", "/health"),  # chequeo de salud en la raíz (Compose, Nginx)
        ("GET", "/api/v1/health"),  # el mismo chequeo por el proxy (N-16)
        ("POST", "/api/v1/auth/login"),  # obtener la sesión (con límite de intentos, US-036)
        ("POST", "/api/v1/auth/refresh"),  # renovar con la cookie HttpOnly (N-13)
        ("POST", "/api/v1/auth/logout"),  # cerrar sesión por la cookie, no por el Bearer (H-1)
        ("POST", "/api/v1/auth/forgot"),  # pedir enlace de restablecimiento (US-048)
        ("POST", "/api/v1/auth/reset"),  # restablecer con token de un solo uso (US-048)
        ("GET", "/api/v1/tv/today"),  # pantalla de TV con X-Device-Token (N-44, US-175)
    }
)
# S7-D41 (punto 5): lista blanca del modo quiosco. Con `kiosk: true` en el access, `current_user`
# responde 403 `kiosk_mode` a TODA ruta que no esté aquí (defecto: negar; una ruta nueva queda
# cerrada). `GET /attachments/{id}` solo sirve la foto (el service rechaza el sensible en quiosco).
# `tests/architecture/test_kiosk_routes.py` recorre las rutas reales.
KIOSK_ALLOWED_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/kiosk"),
        ("POST", "/api/v1/auth/kiosk/exit"),
        ("GET", "/api/v1/class-sessions"),
        ("GET", "/api/v1/class-sessions/{session_id}"),
        ("GET", "/api/v1/attendance"),
        ("POST", "/api/v1/attendance"),
        ("DELETE", "/api/v1/attendance/{attendance_id}"),
        ("GET", "/api/v1/members"),
        ("GET", "/api/v1/attachments/{attachment_id}"),
        ("GET", "/api/v1/class-sessions/{session_id}/attendance"),  # S8-D15: resultados
        ("PUT", "/api/v1/results"),  # S8-D15, S8-D31: origen `kiosk`, misma sesión
    }
)
DEVICE_TOKEN_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset({("GET", "/api/v1/tv/today")})


@dataclass(frozen=True)
class RouteInfo:
    """Una ruta efectiva: método, ruta completa y su árbol de dependencias."""

    methods: frozenset[str]
    path: str
    dependant: Dependant


def _dependant_has(dependant: Dependant, marca: str) -> bool:
    for dep in dependant.dependencies:
        if getattr(dep.call, marca, None) or _dependant_has(dep, marca):
            return True
    return False


def effective_routes(app: FastAPI) -> tuple[list[RouteInfo], list[str]]:
    """Rutas HTTP efectivas y, aparte, lo que no es una ruta de FastAPI.

    FastAPI 0.157 incluye los routers de forma perezosa (`_IncludedRouter` con sus
    candidatos efectivos), así que se recorre ese árbol en vez de confiar en `app.routes`.
    """
    rutas: list[RouteInfo] = []
    otras: list[str] = []

    def visitar(elemento: object) -> None:
        if isinstance(elemento, APIRoute):
            rutas.append(
                RouteInfo(frozenset(elemento.methods or set()), elemento.path, elemento.dependant)
            )
            return
        contextos = getattr(elemento, "effective_route_contexts", None)
        if callable(contextos):
            for contexto in contextos():
                original = contexto.original_route
                rutas.append(
                    RouteInfo(
                        frozenset(getattr(original, "methods", None) or set()),
                        str(contexto.path),
                        contexto.dependant,
                    )
                )
            return
        otras.append(f"* {getattr(elemento, 'path', repr(elemento))} ({type(elemento).__name__})")

    for elemento in app.routes:
        visitar(elemento)
    return rutas, otras


def route_has_role_dependency(route: APIRoute | RouteInfo) -> bool:
    return _dependant_has(route.dependant, "__apex_roles__")


def route_has_member_owner(route: APIRoute | RouteInfo) -> bool:
    """`True` si la ruta depende de `require_member` en persona: la marca `__apex_member_owner__`
    sola no basta, porque cualquier función puede copiarla (revisión de W0-3)."""
    return _dependant_calls(route.dependant, require_member)


def _dependant_calls(dependant: Dependant, funcion: object) -> bool:
    return any(
        dep.call is funcion or _dependant_calls(dep, funcion) for dep in dependant.dependencies
    )


def _route_has_device_token(route: RouteInfo) -> bool:
    return _dependant_has(route.dependant, "__apex_device_token__")


def unprotected_routes(app: FastAPI) -> list[str]:
    """`"MÉTODO ruta"` de cada ruta sin rol que no esté en la lista blanca; también cualquier
    ruta que no sea de FastAPI (no pasa por dependencias)."""
    rutas, salida = effective_routes(app)
    for ruta in rutas:
        if route_has_role_dependency(ruta):
            continue
        for metodo in sorted(ruta.methods):
            if metodo in {"HEAD", "OPTIONS"}:
                continue
            par = (metodo, ruta.path)
            if par in DEVICE_TOKEN_ROUTES and not _route_has_device_token(ruta):
                salida.append(f"{metodo} {ruta.path}")
            elif par not in PUBLIC_ROUTES:
                salida.append(f"{metodo} {ruta.path}")
    return sorted(salida)
