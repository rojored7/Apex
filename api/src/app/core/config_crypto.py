"""Campos de cifrado de `Settings` (S10-K3; S10-D44, S10-D51, S10-D18).

`config.py` estaba en el borde de las 800 líneas: los campos `CRYPTO_*` salen aquí, a un modelo base
de pydantic del que hereda la clase de ajustes de `config.py` (S10-D44). Los validadores que cruzan
campos (`_kek_si_local` lee `CRYPTO_PROVIDER` de `info.data`) siguen allí: los campos del modelo
base se declaran antes que los propios.

`CRYPTO_WRAP_ALG` (US-198) decide la envoltura de las DEK NUEVAS y nada más: `classic` es la
envoltura propia del proveedor de creación (la de siempre) y `ML-KEM-768` es la `apxk1` de
`core/crypto/kem.py` (ADR-009). La lectura nunca mira la variable: decide por
`crypto_keys.wrap_algorithm` de cada fila. Nace APAGADA y no se recomienda en producción mientras la
privada ML-KEM viva bajo la KEK simétrica: no sube la seguridad, solo da agilidad (ADR-002,
S10-D18).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config_signing import DEFAULT_SIGNING_KEY_PATH


class CryptoSettingsFields(BaseModel):
    """Variables `CRYPTO_*` del api, de worker y de tools."""

    CRYPTO_PROVIDER: Literal["local", "openbao"]
    CRYPTO_LOCAL_KEK_PATH: Path | None = None
    # Llave Ed25519 de firma del bus (semilla cruda de 32 bytes); la crea `init-keys`. Vive en
    # `sign/`, que solo montan el worker y tools; `.env` NO lleva la línea (S7-D23, ver validador).
    CRYPTO_LOCAL_SIGNING_KEY_PATH: Path = DEFAULT_SIGNING_KEY_PATH
    # Segundos entre sondeos de recuperación de OpenBao sellado (S5-D16).
    CRYPTO_RECOVERY_POLL_S: int = Field(default=20, gt=0)
    # S10-D51: envoltura de las DEK nuevas. Apagada por defecto (S10-D18); la reciben api y tools.
    CRYPTO_WRAP_ALG: Literal["classic", "ML-KEM-768"] = "classic"
