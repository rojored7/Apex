"""Reglas puras de las variables `VAPID_*` de `Settings` (S10-W0-2; S10-D38, M-7).

Funciones sin dependencias de `Settings`: devuelven los nombres (jamás valores) de las variables
ausentes o inválidas, y `config.py` los convierte en `ConfigError`. Se separan de `config.py` para
que éste no pase de 800 líneas (S10-D44).

- El api arranca con la pública sola (o sin ninguna): solo sirve `GET /me/push-public-key`.
- La privada solo la reciben `worker` y `tools`; sin la pública no tiene sentido.
- Con el push encendido, el arranque del worker exige las tres.
"""

from __future__ import annotations

import base64
import binascii
from typing import Final
from urllib.parse import urlsplit

from pydantic import BaseModel, Field


class PortalSettingsFields(BaseModel):
    """Campos de `Settings` del portal que no caben en `config.py` (S10-D44, V7)."""

    # SEC-M1 (S10-D106): el bloqueo por fallos de una cuenta `member` caduca a estos minutos; el
    # personal sigue como en S2-D10 (solo un admin desbloquea).
    LOGIN_MEMBER_LOCK_MINUTES: int = Field(default=30, ge=5, le=1440)


VAPID_NAMES: Final[tuple[str, str, str]] = (
    "VAPID_PUBLIC_KEY",
    "VAPID_PRIVATE_KEY",
    "VAPID_SUBJECT",
)

# Punto P-256 sin comprimir: 65 bytes, el primero 0x04.
_PUBLIC_KEY_BYTES: Final = 65
_UNCOMPRESSED_POINT: Final = 0x04


def valid_vapid_public(value: str) -> bool:
    """Base64url sin relleno de un punto P-256 sin comprimir."""
    if not value.isascii() or value != value.strip():
        return False
    try:
        crudo = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        return False
    return len(crudo) == _PUBLIC_KEY_BYTES and crudo[0] == _UNCOMPRESSED_POINT


def valid_vapid_subject(value: str) -> bool:
    """`mailto:` con arroba o `https://` con host y sin credenciales (RFC 8292, `sub`)."""
    if value != value.strip():
        return False
    if value.startswith("mailto:"):
        direccion = value[len("mailto:") :]
        local, arroba, dominio = direccion.partition("@")
        return bool(local and arroba and dominio and "@" not in dominio)
    url = urlsplit(value)
    return (
        url.scheme == "https"
        and bool(url.hostname)
        and url.username is None
        and url.password is None
    )


def vapid_problems(
    *,
    public: str | None,
    private: str | None,
    subject: str | None,
    require_all: bool,
) -> tuple[list[str], list[str]]:
    """`(faltan, inválidas)` de las tres variables, en el orden de `VAPID_NAMES`.

    `require_all=False` (arranque común): la privada exige la pública y lo presente debe tener
    forma. `require_all=True` (worker con push encendido): las tres están. Nunca devuelve valores.
    """
    faltan: list[str] = []
    invalidas: list[str] = []
    if public is None:
        if require_all or private is not None:
            faltan.append("VAPID_PUBLIC_KEY")
    elif not valid_vapid_public(public):
        invalidas.append("VAPID_PUBLIC_KEY")
    if private is None and require_all:
        faltan.append("VAPID_PRIVATE_KEY")
    if subject is None:
        if require_all:
            faltan.append("VAPID_SUBJECT")
    elif not valid_vapid_subject(subject):
        invalidas.append("VAPID_SUBJECT")
    return faltan, invalidas
