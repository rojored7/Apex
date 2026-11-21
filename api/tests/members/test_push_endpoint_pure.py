"""`valid_push_endpoint` y `valid_push_key` puras (S10-D2, US-194; S10-D36, M-6). Rojo D2.

La validación es sobre la cadena EXACTA que se guarda y se envía: ASCII, la expresión completa
`^https://[a-z0-9.-]+/[A-Za-z0-9._~%:/?=&+-]+$`, sin `@`, barra invertida, espacios, punto final
ni puerto, y el
anfitrión por igualdad o por sufijo con punto.
"""

from __future__ import annotations

import pytest

from app.modules.members.rules import (
    MAX_LIVE_PUSH_SUBSCRIPTIONS,
    PUSH_ENDPOINT_HOST_SUFFIXES,
    PUSH_ENDPOINT_HOSTS,
    PUSH_ENDPOINT_MAX_LENGTH,
    valid_push_endpoint,
    valid_push_key,
)

BUENOS = [
    "https://fcm.googleapis.com/fcm/send/abc123:APA91b-_x",
    "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
    "https://web.push.apple.com/QDzr_x-1",
    "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA%2b%2f",
]
# Los siete casos de M-6 y variantes.
MALOS = [
    "https://fcm.googleapis.com@x/",
    "https://fcm.googleapis.com@evil.example/fcm/send/a",
    "https://x" + chr(92) + "@fcm.googleapis.com/fcm/send/a",
    "https://evilfcm.googleapis.com/fcm/send/a",
    "https://fcm.googleapis.com./fcm/send/a",
    "https://fcm.googleapis.com:443/fcm/send/a",
    "https://fcm.googleapis.cóm/fcm/send/a",
    "https://fcm.googleapis.com/fcm/send/a b",
    "https://fcm.googleapis.com/fcm/send/ñ",
    "http://fcm.googleapis.com/fcm/send/a",
    "https://FCM.googleapis.com/fcm/send/a",
    "https://127.0.0.1/fcm/send/a",
    "https://169.254.169.254/latest",
    "https://evilpush.apple.com/x",
    "https://.push.apple.com/x",
    "https://a..push.apple.com/x",
    "https://push.apple.com/x",
    "https://fcm.googleapis.com/",
    "https://fcm.googleapis.com",
    "https://user:pw@fcm.googleapis.com/x",
    "https://fcm.googleapis.com/x#frag",
    "https://fcm.googleapis.com/fcm/../x",
    "https://fcm.googleapis.com/./x",
    "https://fcm.googleapis.com/a%2e%2E/x",
    "https://fcm.googleapis.com/a%2Fb",
    "https://fcm.googleapis.com/a%5cb",
    "https://fcm.googleapis.com/x\n",
    "https://fcm.googleapis.com/\nx",
    "https://fcm.googleapis.com/x" + chr(92) + "y",
    "",
]


@pytest.mark.parametrize("url", BUENOS)
def test_anfitriones_buenos(url: str) -> None:
    assert valid_push_endpoint(url) is True


@pytest.mark.parametrize("url", MALOS)
def test_formas_y_anfitriones_malos(url: str) -> None:
    assert valid_push_endpoint(url) is False


def test_el_largo_maximo_es_2048() -> None:
    relleno = "a" * (PUSH_ENDPOINT_MAX_LENGTH - len("https://fcm.googleapis.com/"))
    assert valid_push_endpoint("https://fcm.googleapis.com/" + relleno) is True
    assert valid_push_endpoint("https://fcm.googleapis.com/" + relleno + "a") is False


def test_las_constantes() -> None:
    assert PUSH_ENDPOINT_HOSTS == {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
    assert PUSH_ENDPOINT_HOST_SUFFIXES == (".push.apple.com", ".notify.windows.com")
    assert MAX_LIVE_PUSH_SUBSCRIPTIONS == 10


def test_llaves_base64url() -> None:
    assert valid_push_key("A" * 87, lo=80, hi=100) is True
    assert valid_push_key("A" * 22, lo=16, hi=48) is True
    assert valid_push_key("A" * 79, lo=80, hi=100) is False
    assert valid_push_key("A" * 101, lo=80, hi=100) is False
    assert valid_push_key("A" * 86 + "=", lo=80, hi=100) is False
    assert valid_push_key("A" * 86 + "+", lo=80, hi=100) is False
    assert valid_push_key("A" * 86 + "\n", lo=80, hi=100) is False
    assert valid_push_key("", lo=16, hi=48) is False
