"""`ENV` sin validar el resto de la configuración (V7, PY-L4; S10-D106).

Como `read_jwt_private_key_path` (S6-D92): hay decisiones que deben tomarse cuando `Settings`
completo NO carga y solo necesitan saber si el proceso es de producción. `config.py` está en el
borde de las 800 líneas, por eso vive aparte. Falla cerrado: sin `ENV`, o con un valor que no sea
`dev` ni `production`, es producción (el mismo valor por omisión de `Settings.ENV`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class _EnvOnly(BaseSettings):
    """Solo `ENV`; ignora todo lo demás del entorno y de `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )
    ENV: Literal["dev", "production"] = "production"


def is_production_env() -> bool:
    """`True` salvo que `ENV=dev` se lea con claridad."""
    try:
        return _EnvOnly().ENV != "dev"
    except ValidationError:
        return True
