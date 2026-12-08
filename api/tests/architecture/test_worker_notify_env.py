"""El worker recibe lo que `notify` necesita en producción (S5-B8, paso 97; S5-D44). # Rojo B8

Estática, sobre `infra/compose.yml`: el servicio `worker` lee `.env` (host, puerto, remitente y chat
no son secretos) y declara en `environment` los dos secretos que el api tampoco guarda en imagen:
`SMTP_PASSWORD` y `TELEGRAM_BOT_TOKEN`. Sin ellos el correo y las alertas del resumen no salen.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

COMPOSE: Final = Path(__file__).resolve().parents[3] / "infra" / "compose.yml"


def bloque_de(servicio: str) -> str:
    texto = COMPOSE.read_text(encoding="utf-8")
    coincide = re.search(rf"^  {servicio}:\n(.*?)(?=^  [a-z][a-z0-9_-]*:\n|\Z)", texto, re.S | re.M)
    assert coincide is not None, servicio
    return coincide.group(1)


def test_el_worker_lee_env_y_declara_los_secretos_de_correo_y_telegram() -> None:
    bloque = bloque_de("worker")
    assert "env_file:" in bloque and "/.env" in bloque
    assert re.search(r"^\s+SMTP_PASSWORD:", bloque, re.M)
    assert re.search(r"^\s+TELEGRAM_BOT_TOKEN:", bloque, re.M)


def test_control_el_bloque_de_un_servicio_inexistente_falla() -> None:
    try:
        bloque_de("no_existe")
    except AssertionError:
        return
    raise AssertionError("debió fallar")


def test_el_worker_da_mas_gracia_de_parada_que_el_drenaje_de_la_pasada() -> None:
    """S9-D47 (LOW 5c): con los 10 s por omisión de Compose, un SIGKILL cortaría el drenaje de
    `NOTIFY_DRAIN_TIMEOUT_S` en pleno envío; `stop_grace_period` debe superarlo."""
    from app.modules.notifications.sending import NOTIFY_DRAIN_TIMEOUT_S

    coincide = re.search(r"^\s+stop_grace_period:\s*(\d+)s\s*(?:#.*)?$", bloque_de("worker"), re.M)
    assert coincide is not None, "el worker no declara stop_grace_period"
    assert int(coincide.group(1)) > NOTIFY_DRAIN_TIMEOUT_S


def test_vapid_la_privada_solo_en_worker_y_tools_y_la_publica_tambien_en_api() -> None:
    """S10-D38, M-7: el api solo recibe `VAPID_PUBLIC_KEY`; worker y tools reciben las tres."""
    api = bloque_de("api")
    assert re.search(r"^\s+VAPID_PUBLIC_KEY:", api, re.M)
    # SEC-L1 (V7): el api la vacía en su `environment` (gana a `env_file`); nunca la interpola.
    assert re.search(r'^\s+VAPID_PRIVATE_KEY:\s*""\s*$', api, re.M)
    assert not re.search(r"VAPID_PRIVATE_KEY:\s*\$", api)
    for servicio in ("worker", "tools"):
        bloque = bloque_de(servicio)
        for nombre in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
            assert re.search(rf"^\s+{nombre}:", bloque, re.M), (servicio, nombre)
    for servicio in ("db", "migrate", "dbsetup", "backup", "web", "caddy", "openbao"):
        assert "VAPID_PRIVATE_KEY" not in bloque_de(servicio), servicio
