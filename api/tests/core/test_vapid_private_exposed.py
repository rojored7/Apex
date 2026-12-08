"""El api no arranca con la privada VAPID (V7, SEC-L1; S10-D38, S10-D106).

`compose.yml` le da `env_file: .env` al api, y en desarrollo `.env` incluye las variables de
operación. La privada es solo de worker y tools: si el api la ve, falla cerrado con
`vapid_private_key_exposed` (como `signing_key_exposed`) y el log no lleva el valor.
"""

from __future__ import annotations

import logging

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import StartupError
from app.main import _forbid_exposed_vapid_private


def test_con_la_privada_el_api_no_arranca_y_el_log_no_la_lleva(
    settings_prueba: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    ajustes = settings_prueba.model_copy(update={"VAPID_PRIVATE_KEY": SecretStr("valor-secreto-9")})
    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(StartupError, match="vapid_private_key_exposed"),
    ):
        _forbid_exposed_vapid_private(ajustes)
    assert "valor-secreto-9" not in caplog.text


def test_sin_la_privada_el_api_arranca(settings_prueba: Settings) -> None:
    ajustes = settings_prueba.model_copy(update={"VAPID_PRIVATE_KEY": None})
    _forbid_exposed_vapid_private(ajustes)
