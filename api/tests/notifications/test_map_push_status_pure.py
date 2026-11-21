"""`map_push_status`: el código HTTP del servicio push a un `ChannelResult` (S10-D6). # Rojo D6

Pura, sin red ni base. 2xx correcto; 404 y 410 `invalid_recipient` (la suscripción murió); 401 y
403 `auth`; 400, 413, 429, 3xx y 5xx `refused`; lo demás `unknown`. Los códigos son los cinco
cerrados de `last_error` (S5-D24).
"""

from __future__ import annotations

import pytest

from app.modules.notifications.channels.base import ChannelResult
from app.modules.notifications.channels.webpush import map_push_status
from app.modules.notifications.models import ERROR_CODES


@pytest.mark.parametrize("status", [200, 201, 202, 204, 299])
def test_los_2xx_son_correctos(status: int) -> None:
    assert map_push_status(status) == ChannelResult(ok=True)


@pytest.mark.parametrize("status", [404, 410])
def test_404_y_410_dejan_la_suscripcion_por_muerta(status: int) -> None:
    assert map_push_status(status) == ChannelResult(ok=False, error_code="invalid_recipient")


@pytest.mark.parametrize("status", [401, 403])
def test_401_y_403_son_de_credenciales(status: int) -> None:
    assert map_push_status(status) == ChannelResult(ok=False, error_code="auth")


@pytest.mark.parametrize("status", [400, 413, 429, 300, 301, 302, 307, 308, 500, 502, 503, 599])
def test_rechazos_redirecciones_y_5xx_son_refused(status: int) -> None:
    assert map_push_status(status) == ChannelResult(ok=False, error_code="refused")


@pytest.mark.parametrize("status", [0, -1, 100, 199, 402, 405, 418, 600, 999])
def test_lo_demas_es_unknown(status: int) -> None:
    assert map_push_status(status) == ChannelResult(ok=False, error_code="unknown")


@pytest.mark.parametrize("status", range(100, 600, 7))
def test_todo_codigo_de_error_es_de_los_cinco_cerrados(status: int) -> None:
    resultado = map_push_status(status)
    assert resultado.ok == (200 <= status < 300)
    assert resultado.ok or resultado.error_code in ERROR_CODES


def test_solo_un_404_o_un_410_marca_la_suscripcion_como_muerta() -> None:
    muertos = {s for s in range(100, 600) if map_push_status(s).error_code == "invalid_recipient"}
    assert muertos == {404, 410}
