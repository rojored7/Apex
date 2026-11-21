"""`WebPushChannel` (S10-D6; S10-D1, S10-D38; M-6, M-7, M-8, L-3). # Rojo D6

El emisor está sustituido: nunca sale a internet. Dos formas:
- un `sender` falso (callable) que anota la `PushRequest` y devuelve un código HTTP;
- el emisor real (`pywebpush`) montado sobre una `requests.Session` con un adaptador en memoria,
  para probar la sesión sin redirecciones (M-6) y que nada se filtra a los logs (M-8).
Ninguna aserción imprime un `endpoint`, un `p256dh`, un `auth` ni la llave privada.
"""

from __future__ import annotations

import io
import json
import logging
from typing import Any, Final

import pytest
import requests
from requests.adapters import BaseAdapter

from app.core.crypto.vapid import VapidPair, generate_vapid_pair
from app.modules.notifications.channels.base import ChannelPayload, ChannelResult, PushKeys
from app.modules.notifications.channels.webpush import (
    PUSH_MAX_BYTES,
    PUSH_URLS,
    PushRequest,
    WebPushChannel,
    make_session,
)
from tests.core._canales_apoyo import settings_canales

ENDPOINT: Final = "https://fcm.googleapis.com/fcm/send/ruta-secreta-de-la-suscripcion"
SECRETO_RUTA: Final = "ruta-secreta-de-la-suscripcion"
SUJETO: Final = "mailto:ops@example.test"


@pytest.fixture(scope="module")
def vapid() -> VapidPair:
    return generate_vapid_pair()


@pytest.fixture(scope="module")
def llaves_socio() -> PushKeys:
    import secrets

    return PushKeys(p256dh=generate_vapid_pair().public, auth=secrets.token_urlsafe(16))


def _settings(vapid: VapidPair, **cambios: Any) -> Any:
    base = {
        "VAPID_PUBLIC_KEY": vapid.public,
        "VAPID_PRIVATE_KEY": vapid.private,
        "VAPID_SUBJECT": SUJETO,
    }
    return settings_canales(**{**base, **cambios})


def _payload(llaves: PushKeys | None, **cambios: Any) -> ChannelPayload:
    base: dict[str, Any] = {
        "to": ENDPOINT,
        "subject": "Tu membresía vence pronto",
        "body": "Hola Lucía, vence en 3 días.",
        "keys": llaves,
        "url": "/mi",
    }
    return ChannelPayload(**{**base, **cambios})


class EmisorFalso:
    """El `sender`: anota cada `PushRequest` y devuelve (o lanza) lo programado."""

    def __init__(self, respuesta: int | BaseException = 201) -> None:
        self.respuesta = respuesta
        self.pedidos: list[PushRequest] = []

    def __call__(self, pedido: PushRequest) -> int:
        self.pedidos.append(pedido)
        if isinstance(self.respuesta, BaseException):
            raise self.respuesta
        return self.respuesta


def _canal(vapid: VapidPair, emisor: EmisorFalso, **cambios: Any) -> WebPushChannel:
    return WebPushChannel(_settings(vapid, **cambios), sender=emisor)


# Configuración (M-7) --------------------------------------------------------------------------


def test_el_canal_se_llama_push() -> None:
    assert WebPushChannel.name == "push"


def test_configured_exige_las_tres_variables_vapid(vapid: VapidPair) -> None:
    assert WebPushChannel(_settings(vapid)).configured is True
    assert WebPushChannel(_settings(vapid, VAPID_PRIVATE_KEY=None)).configured is False
    assert WebPushChannel(_settings(vapid, VAPID_SUBJECT=None)).configured is False
    assert WebPushChannel(settings_canales()).configured is False


# Contenido: lista fija de `url`, tope de bytes (L-3) ------------------------------------------


async def test_arma_el_json_con_titulo_cuerpo_y_url_de_la_lista_fija(
    vapid: VapidPair, llaves_socio: PushKeys
) -> None:
    emisor = EmisorFalso(201)

    resultado = await _canal(vapid, emisor).send(_payload(llaves_socio, url="/mi/progreso"))

    assert resultado == ChannelResult(ok=True)
    (pedido,) = emisor.pedidos
    assert json.loads(pedido.data) == {
        "title": "Tu membresía vence pronto",
        "body": "Hola Lucía, vence en 3 días.",
        "url": "/mi/progreso",
    }
    assert (pedido.endpoint, pedido.p256dh, pedido.auth) == (
        ENDPOINT,
        llaves_socio.p256dh,
        llaves_socio.auth,
    )
    assert (pedido.vapid_subject, pedido.ttl, pedido.timeout_s) == (SUJETO, 12 * 3600, 10)


def test_la_lista_fija_de_urls_es_la_del_plan() -> None:
    assert set(PUSH_URLS) == {"/mi", "/mi/progreso", "/mi/avisos"}


@pytest.mark.parametrize(
    "url", ["https://evil.test/x", "//evil.test", "javascript:alert(1)", "/mi/../admin", "", None]
)
async def test_una_url_fuera_de_la_lista_cae_a_mi(
    vapid: VapidPair, llaves_socio: PushKeys, url: str | None
) -> None:
    emisor = EmisorFalso()

    await _canal(vapid, emisor).send(_payload(llaves_socio, url=url))

    assert json.loads(emisor.pedidos[0].data)["url"] == "/mi"


async def test_el_json_nunca_pasa_de_3000_bytes_y_conserva_el_titulo(
    vapid: VapidPair, llaves_socio: PushKeys
) -> None:
    emisor = EmisorFalso()
    cuerpo = "ñandú 🏋️ " * 2_000

    await _canal(vapid, emisor).send(_payload(llaves_socio, body=cuerpo, subject="Récord " * 400))

    datos = emisor.pedidos[0].data
    assert len(datos.encode("utf-8")) <= PUSH_MAX_BYTES == 3_000
    asi = json.loads(datos)
    assert set(asi) == {"title", "body", "url"}
    assert asi["title"].startswith("Récord") and asi["body"].startswith("ñandú")


# Destino: anfitrión revalidado y llaves presentes (M-6) ---------------------------------------


@pytest.mark.parametrize(
    "malo",
    [
        "https://evil.example/fcm/send/x",
        "https://fcm.googleapis.com@evil.example/x",
        "https://evilfcm.googleapis.com/x",
        "http://fcm.googleapis.com/fcm/send/x",
        "https://fcm.googleapis.com./fcm/send/x",
        "https://169.254.169.254/latest",
    ],
)
async def test_un_anfitrion_no_permitido_no_sale_y_es_refused(
    vapid: VapidPair, llaves_socio: PushKeys, malo: str
) -> None:
    emisor = EmisorFalso()

    resultado = await _canal(vapid, emisor).send(_payload(llaves_socio, to=malo))

    assert resultado == ChannelResult(ok=False, error_code="refused")
    assert emisor.pedidos == []


async def test_sin_llaves_del_socio_no_sale_y_es_refused(vapid: VapidPair) -> None:
    emisor = EmisorFalso()

    resultado = await _canal(vapid, emisor).send(_payload(None))

    assert resultado == ChannelResult(ok=False, error_code="refused")
    assert emisor.pedidos == []


async def test_sin_credenciales_vapid_no_sale(vapid: VapidPair, llaves_socio: PushKeys) -> None:
    emisor = EmisorFalso()

    resultado = await _canal(vapid, emisor, VAPID_PRIVATE_KEY=None).send(_payload(llaves_socio))

    assert resultado == ChannelResult(ok=False, error_code="auth")
    assert emisor.pedidos == []


# Traducción de lo que responde o lanza el emisor -----------------------------------------------


@pytest.mark.parametrize(
    ("respuesta", "esperado"),
    [
        (201, ChannelResult(ok=True)),
        (410, ChannelResult(ok=False, error_code="invalid_recipient")),
        (404, ChannelResult(ok=False, error_code="invalid_recipient")),
        (403, ChannelResult(ok=False, error_code="auth")),
        (429, ChannelResult(ok=False, error_code="refused")),
        (503, ChannelResult(ok=False, error_code="refused")),
        (418, ChannelResult(ok=False, error_code="unknown")),
        (TimeoutError("lento"), ChannelResult(ok=False, error_code="timeout")),
        (RuntimeError("bug"), ChannelResult(ok=False, error_code="unknown")),
    ],
)
async def test_traduce_el_codigo_o_la_excepcion_a_un_resultado_cerrado(
    vapid: VapidPair,
    llaves_socio: PushKeys,
    respuesta: int | BaseException,
    esperado: ChannelResult,
) -> None:
    assert await _canal(vapid, EmisorFalso(respuesta)).send(_payload(llaves_socio)) == esperado


async def test_el_fallo_no_deja_la_excepcion_encadenada_ni_su_texto(
    vapid: VapidPair, llaves_socio: PushKeys, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    error = RuntimeError(f"fallo en {ENDPOINT} con {llaves_socio.auth}")

    resultado = await _canal(vapid, EmisorFalso(error)).send(_payload(llaves_socio))

    assert resultado.error_code == "unknown"
    for registro in caplog.records:
        assert registro.exc_info is None and registro.exc_text is None
        texto = registro.getMessage() + repr(registro.__dict__)
        for secreto in (SECRETO_RUTA, llaves_socio.auth, llaves_socio.p256dh, vapid.private):
            assert secreto not in texto


# `repr` sin secretos ---------------------------------------------------------------------------


def test_el_repr_no_muestra_destino_llaves_ni_cuerpo(
    vapid: VapidPair, llaves_socio: PushKeys
) -> None:
    pedido = PushRequest(
        endpoint=ENDPOINT,
        p256dh=llaves_socio.p256dh,
        auth=llaves_socio.auth,
        data='{"title": "t"}',
        vapid_private_key=vapid.private,
        vapid_subject=SUJETO,
        ttl=1,
        timeout_s=1,
    )
    canal = WebPushChannel(_settings(vapid))
    visibles = repr(pedido) + repr(llaves_socio) + repr(_payload(llaves_socio)) + repr(canal)
    visibles += repr(canal._settings.VAPID_PRIVATE_KEY)
    for secreto in (
        SECRETO_RUTA,
        llaves_socio.p256dh,
        llaves_socio.auth,
        vapid.private,
        "Hola Lucía",
        '"title"',
    ):
        assert secreto not in visibles


# Sesión sin redirecciones ni entorno (M-6) -----------------------------------------------------


def test_la_sesion_no_sigue_redirecciones_ni_lee_el_entorno() -> None:
    sesion = make_session()
    try:
        assert sesion.max_redirects == 0
        assert sesion.trust_env is False
    finally:
        sesion.close()


class AdaptadorEnMemoria(BaseAdapter):
    """Responde sin red. `respuestas` se consume en orden; cada pedido queda anotado."""

    def __init__(self, *respuestas: tuple[int, dict[str, str], bytes] | BaseException) -> None:
        super().__init__()
        self.respuestas = list(respuestas)
        self.pedidos: list[requests.PreparedRequest] = []

    def send(  # type: ignore[override]
        self, request: requests.PreparedRequest, **_: Any
    ) -> requests.Response:
        self.pedidos.append(request)
        actual = self.respuestas.pop(0)
        if isinstance(actual, BaseException):
            raise actual
        estado, cabeceras, cuerpo = actual
        respuesta = requests.Response()
        respuesta.status_code = estado
        respuesta.headers.update(cabeceras)
        respuesta._content = cuerpo
        respuesta.url = str(request.url)
        respuesta.request = request
        respuesta.raw = io.BytesIO(cuerpo)
        return respuesta

    def close(self) -> None:
        return None


def _canal_real(vapid: VapidPair, adaptador: AdaptadorEnMemoria) -> WebPushChannel:
    def sesion() -> requests.Session:
        s = make_session()
        s.mount("https://", adaptador)
        s.mount("http://", adaptador)
        return s

    return WebPushChannel(_settings(vapid), session_factory=sesion)


async def test_un_302_hacia_los_metadatos_no_se_sigue_y_sale_refused(
    vapid: VapidPair, llaves_socio: PushKeys
) -> None:
    adaptador = AdaptadorEnMemoria(
        (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""),
        (200, {}, b"llegaste a los metadatos"),
    )

    resultado = await _canal_real(vapid, adaptador).send(_payload(llaves_socio))

    assert resultado == ChannelResult(ok=False, error_code="refused")
    assert len(adaptador.pedidos) == 1  # nunca se pidió el destino de la redirección
    assert str(adaptador.pedidos[0].url) == ENDPOINT


async def test_el_emisor_real_envia_cifrado_con_vapid_y_ttl_de_12_horas(
    vapid: VapidPair, llaves_socio: PushKeys
) -> None:
    adaptador = AdaptadorEnMemoria((201, {}, b""))

    resultado = await _canal_real(vapid, adaptador).send(_payload(llaves_socio))

    assert resultado == ChannelResult(ok=True)
    (pedido,) = adaptador.pedidos
    assert pedido.method == "POST" and str(pedido.url) == ENDPOINT
    assert pedido.headers["TTL"] == str(12 * 3600)
    assert pedido.headers["Content-Encoding"] == "aes128gcm"
    assert pedido.headers["Authorization"].startswith("vapid ")
    assert b"Hola" not in (pedido.body or b"")  # el cuerpo viaja cifrado


async def test_un_410_del_servicio_es_invalid_recipient_sin_filtrar_el_cuerpo(
    vapid: VapidPair, llaves_socio: PushKeys, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    adaptador = AdaptadorEnMemoria((410, {}, b"CUERPO-SECRETO-DEL-SERVICIO"))

    resultado = await _canal_real(vapid, adaptador).send(_payload(llaves_socio))

    assert resultado == ChannelResult(ok=False, error_code="invalid_recipient")
    assert "CUERPO-SECRETO-DEL-SERVICIO" not in caplog.text


async def test_con_debug_y_un_fallo_de_conexion_ningun_registro_lleva_endpoint_llaves_ni_cuerpo(
    vapid: VapidPair, llaves_socio: PushKeys, caplog: pytest.LogCaptureFixture
) -> None:
    from app.core.logging import configure_logging

    configure_logging(_settings(vapid, LOG_LEVEL="DEBUG"))
    caplog.set_level(logging.DEBUG)
    for nombre in ("urllib3", "requests", "pywebpush", "py_vapid"):
        assert logging.getLogger(nombre).getEffectiveLevel() >= logging.WARNING
    adaptador = AdaptadorEnMemoria(
        requests.ConnectionError(f"HTTPSConnectionPool: {ENDPOINT} {llaves_socio.auth}")
    )

    resultado = await _canal_real(vapid, adaptador).send(_payload(llaves_socio))

    assert resultado == ChannelResult(ok=False, error_code="timeout")
    for registro in caplog.records:
        assert registro.exc_info is None and registro.exc_text is None
        texto = registro.getMessage() + repr(registro.__dict__)
        for secreto in (
            SECRETO_RUTA,
            "fcm.googleapis.com/fcm",
            llaves_socio.p256dh,
            llaves_socio.auth,
            vapid.private,
            "Hola Lucía",
        ):
            assert secreto not in texto, registro.name
