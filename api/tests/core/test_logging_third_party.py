"""Los loggers de terceros del envío push quedan en WARNING aunque `LOG_LEVEL` sea DEBUG.

S10-D38, M-8: `urllib3.connectionpool` registra anfitrión y ruta de cada petición en DEBUG, y la
ruta de un `endpoint` de suscripción ES el secreto.
"""

from __future__ import annotations

import logging

import pytest

from app.core import logging as app_logging
from app.core.config import load_settings

TERCEROS = ("urllib3", "requests", "pywebpush", "py_vapid")
HIJOS = ("urllib3.connectionpool", "urllib3.util.retry", "pywebpush", "py_vapid")


@pytest.fixture
def _restaurar() -> object:
    nombres = (*TERCEROS, *HIJOS)
    anteriores = {n: logging.getLogger(n).level for n in nombres}
    yield None
    for nombre, nivel in anteriores.items():
        logging.getLogger(nombre).setLevel(nivel)


@pytest.mark.usefixtures("_restaurar")
def test_con_log_level_debug_los_cuatro_terceros_siguen_en_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for nombre in TERCEROS:
        logging.getLogger(nombre).setLevel(logging.DEBUG)
    env = {
        "DATABASE_URL": "postgresql+asyncpg://apex:x@db:5432/apex",
        "JWT_PRIVATE_KEY_PATH": "/k/jwt.pem",
        "CRYPTO_PROVIDER": "local",
        "CRYPTO_LOCAL_KEK_PATH": "/k/kek.bin",
        "UPLOADS_DIR": "/data/uploads",
        "ENV": "dev",
        "LOG_LEVEL": "DEBUG",
    }
    for clave, valor in env.items():
        monkeypatch.setenv(clave, valor)
    app_logging.configure_logging(load_settings(env_file=None))
    for nombre in TERCEROS:
        assert logging.getLogger(nombre).level == logging.WARNING, nombre
    for nombre in HIJOS:
        logger = logging.getLogger(nombre)
        assert not logger.isEnabledFor(logging.DEBUG), nombre
        assert not logger.isEnabledFor(logging.INFO), nombre
