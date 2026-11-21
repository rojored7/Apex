"""Ningún dato sensible en claro en los logs de un flujo real (US-018 T8; S2-D20; S2-B7).

Centinela de extremo a extremo sobre la app real (`app_http`, sin lifespan): login (US-042) y
alta de socio (US-069) con los valores de `KNOWN`, más un alta repetida (409) y una inválida
(422). Se captura el stdout de los logs JSON (`capsys`, con el handler de `configure_logging`
reinstalado dentro de la captura) y los registros (`caplog`). Ninguno contiene el access token,
el refresh, la contraseña, el documento, el teléfono, el correo del socio ni un blob `apx1.`.

S3-B10 (US-074, US-075; cierra la deuda del Sprint 2): la pata de `reveal` ya corre. Login de
coach, alta, `GET /members/{id}`, `POST /members/{id}/reveal` del documento y del teléfono (el
valor en claro viaja en la respuesta) y `PATCH` del teléfono a un número nuevo: ni el stdout ni
`caplog` llevan `KNOWN_NORMALIZED`, el número nuevo (en claro o normalizado), los tokens ni un
blob `apx1.`.
"""

from __future__ import annotations

import asyncio
import gc
import logging
from collections.abc import Callable
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import configure_logging
from tests.auth._sesion import LOGIN, cookie_de, post_auth
from tests.conftest import CLAVE_PRUEBA, Cabeceras, CrearUsuario, SleeperEspia, UsuarioPrueba
from tests.factories.members import KNOWN, KNOWN_NORMALIZED
from tests.members._apoyo import MEMBERS, cuerpo, ruta_socio

TELEFONO_NUEVO = "+57 318 246 1357"
TELEFONO_NUEVO_NORMALIZADO = "3182461357"


async def _login(app_http: AsyncClient, usuario: UsuarioPrueba) -> tuple[str, str]:
    r = await post_auth(app_http, LOGIN, json={"email": usuario.email, "password": CLAVE_PRUEBA})
    assert r.status_code == 200, r.text
    refresh = cookie_de(r)
    assert refresh
    return r.json()["access_token"], refresh


async def test_login_y_alta_de_socio_no_dejan_datos_en_los_logs(
    app_http: AsyncClient,
    api_prueba: FastAPI,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    sleeper_nulo: SleeperEspia,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging(api_prueba.state.settings)  # el handler escribe en el stdout de capsys
    caplog.set_level(logging.DEBUG)
    coach = await usuario_real("coach")
    access, refresh = await _login(app_http, coach)
    con_access = {**cabeceras(coach), "Authorization": f"Bearer {access}"}

    creado = await app_http.post(MEMBERS, json=cuerpo(), headers=con_access)
    assert creado.status_code == 201, creado.text
    repetido = await app_http.post(MEMBERS, json=cuerpo(), headers=con_access)
    assert repetido.status_code == 409, repetido.text
    invalido = await app_http.post(MEMBERS, json=cuerpo(phone="+57"), headers=con_access)
    assert invalido.status_code == 422, invalido.text

    salida = capsys.readouterr()
    stdout = salida.out + salida.err
    assert "http_request" in stdout, "no se capturó el log JSON de acceso"
    texto = stdout + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    prohibidos = (access, refresh, coach.token, CLAVE_PRUEBA, "apx1.", *KNOWN_NORMALIZED)
    for valor in prohibidos:
        assert valor not in texto, valor[:12]


async def test_reveal_no_deja_el_valor_revelado_en_los_logs(
    app_http: AsyncClient,
    api_prueba: FastAPI,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    sleeper_nulo: SleeperEspia,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging(api_prueba.state.settings)
    caplog.set_level(logging.DEBUG)
    coach = await usuario_real("coach")
    access, refresh = await _login(app_http, coach)
    con_access = {**cabeceras(coach), "Authorization": f"Bearer {access}"}

    creado = await app_http.post(MEMBERS, json=cuerpo(), headers=con_access)
    assert creado.status_code == 201, creado.text
    ruta = ruta_socio(creado.json()["id"])
    ficha = await app_http.get(ruta, headers=con_access)
    assert ficha.status_code == 200, ficha.text
    for campo in ("document", "phone"):
        revelado = await app_http.post(f"{ruta}/reveal", json={"field": campo}, headers=con_access)
        assert revelado.status_code == 200, revelado.text
        assert revelado.json() == {"field": campo, "value": KNOWN[campo]}
    editado = await app_http.patch(ruta, json={"phone": TELEFONO_NUEVO}, headers=con_access)
    assert editado.status_code == 200, editado.text

    salida = capsys.readouterr()
    stdout = salida.out + salida.err
    assert "http_request" in stdout, "no se capturó el log JSON de acceso"
    texto = stdout + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    prohibidos = (
        access,
        refresh,
        coach.token,
        CLAVE_PRUEBA,
        "apx1.",
        TELEFONO_NUEVO,
        TELEFONO_NUEVO_NORMALIZADO,
        *KNOWN_NORMALIZED,
    )
    for valor in prohibidos:
        assert valor not in texto, valor[:12]


# S5-W0-3 (S5-D58, M-8): ni el token del bot ni el de OpenBao salen en los logs ------------------

TOKEN_BOT = "bot123456:AAH" + "z" * 30
URL_BOT = f"https://api.telegram.org/{TOKEN_BOT}/sendMessage"
TOKEN_BAO = "hvs.CAESI" + "q" * 24


def _salida_de_un_registro(
    capsys: pytest.CaptureFixture[str], emitir: Callable[[logging.Logger], None]
) -> str:
    """Instala el handler JSON de `configure_logging` dentro de la captura y emite un registro."""
    configure_logging(SimpleNamespace(LOG_LEVEL="DEBUG"))  # type: ignore[arg-type]
    emitir(logging.getLogger("app.alerts"))
    salida = capsys.readouterr()
    return salida.out + salida.err


def test_un_error_de_httpx_con_la_url_del_bot_no_deja_el_token_en_el_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def emitir(logger: logging.Logger) -> None:
        try:
            raise httpx.ConnectError(f"All connection attempts failed: {URL_BOT}")
        except httpx.ConnectError:
            logger.exception("falló el envío a Telegram: %s", URL_BOT)

    texto = _salida_de_un_registro(capsys, emitir)
    assert "falló el envío" in texto, "no se capturó el registro"
    assert "AAH" not in texto and "123456" not in texto


def test_httpx_a_info_contra_un_transporte_falso_no_escribe_la_url_del_bot(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`configure_logging` fija `httpx` y `httpcore` en WARNING: la URL (con el token) no se
    escribe aunque la raíz esté en DEBUG."""

    async def llamar() -> None:
        transporte = httpx.MockTransport(lambda _peticion: httpx.Response(200, json={"ok": True}))
        async with httpx.AsyncClient(transport=transporte) as cliente:
            await cliente.post(URL_BOT, json={"chat_id": "1", "text": "hola"})

    def emitir(logger: logging.Logger) -> None:
        asyncio.run(llamar())
        logger.info("pasó por httpx")

    texto = _salida_de_un_registro(capsys, emitir)
    assert "pasó por httpx" in texto
    assert "AAH" not in texto and "api.telegram.org/bot" not in texto


def test_la_cabecera_x_vault_token_en_un_extra_no_llega_al_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def emitir(logger: logging.Logger) -> None:
        logger.warning(
            "peticion a openbao",
            extra={"headers": {"X-Vault-Token": TOKEN_BAO}, "smtp_password": "clave-smtp-x"},
        )

    texto = _salida_de_un_registro(capsys, emitir)
    assert "peticion a openbao" in texto
    assert TOKEN_BAO not in texto and "clave-smtp-x" not in texto


def test_la_clave_secreta_de_s3_en_un_extra_no_llega_al_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rojo S6-W0-5: `s3_secret_access_key` está en `SENSITIVE_KEYS`."""

    def emitir(logger: logging.Logger) -> None:
        logger.warning(
            "subida a s3 fallida",
            extra={
                "s3_secret_access_key": "secreto-s3-no-real",
                "headers": {"S3_SECRET_ACCESS_KEY": "otro-secreto-s3"},
            },
        )

    texto = _salida_de_un_registro(capsys, emitir)
    assert "subida a s3 fallida" in texto
    assert "secreto-s3-no-real" not in texto and "otro-secreto-s3" not in texto


def test_el_token_de_openbao_en_el_texto_de_un_error_no_llega_al_log_por_clave_conocida(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """El proveedor nunca copia el cuerpo ni el token (S5-D17); y si un `extra` los trae con la
    clave `telegram_bot_token` o `bot_token` tampoco se escriben."""

    def emitir(logger: logging.Logger) -> None:
        logger.error(
            "alerta no enviada", extra={"telegram_bot_token": TOKEN_BOT, "bot_token": "x" * 30}
        )

    texto = _salida_de_un_registro(capsys, emitir)
    assert "alerta no enviada" in texto
    assert TOKEN_BOT not in texto and "x" * 30 not in texto


# S5-B4 (S5-D58, M-8): el sink REAL de Telegram no deja el token en ningún registro ---


async def _enviar_con_fallo(
    monkeypatch: pytest.MonkeyPatch, *, esperar: bool, fallo: Exception
) -> None:
    from pydantic import SecretStr

    from app.core.alerts_telegram import TelegramAlertSink
    from tests.core._canales_apoyo import instalar_telegram

    def roto(_peticion: httpx.Request) -> httpx.Response:
        raise fallo

    instalar_telegram(monkeypatch, roto)
    sink = TelegramAlertSink(
        SecretStr(TOKEN_BOT.removeprefix("bot")),
        "-100123",
        timeout_s=2.0,
        front_base_url="https://gym.ejemplo.test",
    )
    sink.send("job_failed", {"job": "expirations"})
    if esperar:
        await sink.flush()
    else:
        await asyncio.sleep(0.05)
        del sink
        gc.collect()
        await asyncio.sleep(0)


@pytest.mark.parametrize("esperar", [True, False], ids=["con_flush", "tarea_sin_esperar"])
async def test_una_excepcion_de_httpx_con_la_url_del_bot_en_el_sink_no_deja_el_token(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    esperar: bool,
) -> None:
    configure_logging(SimpleNamespace(LOG_LEVEL="DEBUG"))  # type: ignore[arg-type]
    caplog.set_level(logging.DEBUG)
    cuerpo = TOKEN_BOT.removeprefix("bot")
    fallo = httpx.ConnectError(
        f"All connection attempts failed: https://api.telegram.org/bot{cuerpo}/sendMessage"
    )

    await _enviar_con_fallo(monkeypatch, esperar=esperar, fallo=fallo)
    gc.collect()

    salida = capsys.readouterr()
    texto = (
        salida.out + salida.err + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    )
    assert "AAH" not in texto and cuerpo not in texto and "123456" not in texto
    assert "Task exception was never retrieved" not in texto


# S5-B9 (US-131; D37, D38, M-7d): el enlace de cuenta y el correo no llegan a ningún log. # Rojo B9


async def test_forgot_y_alta_con_correo_no_dejan_el_enlace_ni_el_correo_en_los_logs(
    monkeypatch: pytest.MonkeyPatch,
    app_http: AsyncClient,
    api_prueba: FastAPI,
    session: AsyncSession,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    sleeper_nulo: SleeperEspia,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    from tests.auth._correos import (
        entorno_correo,
        habilitar_canal_correo,
        hacer_que_send_mail_lance,
        token_del_cuerpo,
    )

    configure_logging(api_prueba.state.settings)
    caplog.set_level(logging.DEBUG)
    admin = await usuario_real("admin")
    coach = await usuario_real("coach")
    entorno = entorno_correo(monkeypatch, api_prueba, session, con_smtp_=True)
    await habilitar_canal_correo(session, admin.id)

    alta = await app_http.post(
        "/api/v1/users",
        json={"email": "centinela-alta@test.apex", "role": "coach"},
        headers=cabeceras(admin),
    )
    olvido = await app_http.post("/api/v1/auth/forgot", json={"email": coach.email})
    cuerpos = hacer_que_send_mail_lance(monkeypatch)
    olvido_con_fallo = await app_http.post(
        "/api/v1/auth/forgot", json={"email": coach.email.upper()}
    )

    assert (alta.status_code, olvido.status_code, olvido_con_fallo.status_code) == (201, 204, 204)
    assert alta.json()["email_sent"] is True
    assert len(entorno.smtp.mensajes) == 2, "alta y forgot debían enviar un correo cada uno"
    assert len(cuerpos) == 1
    tokens = [token_del_cuerpo(m.get_content()) for m in entorno.smtp.mensajes]
    tokens.append(token_del_cuerpo(cuerpos[0]))
    salida = capsys.readouterr()
    texto = (
        salida.out + salida.err + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    ).lower()
    assert "http_request" in texto, "no se capturó el log JSON de acceso"
    for token in tokens:
        assert token.lower() not in texto
    for correo in (coach.email, "centinela-alta@test.apex"):
        assert correo.lower() not in texto
    assert "/restablecer/" not in texto


# S6-A2 (S6-D60): el job y el CLI de firma no escriben firmas ni hashes en logs, salida ni alertas

import re as _re  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_SRC_APP = _Path(__file__).resolve().parents[2] / "src" / "app"
_SALIDAS = _re.compile(r"(logger\.\w+|logging\.\w+|typer\.echo|alert|print)\(")
_SENSIBLE = _re.compile(r"\b(signature|chain_hash|firma|hash_|\.hash)\b")


def test_s6_a2_el_job_y_el_cli_de_firma_no_emiten_firmas_ni_hashes() -> None:
    for relativo in ("worker/jobs/sign_audit.py", "cli_ops/sign_audit.py"):
        ruta = _SRC_APP / relativo
        assert ruta.is_file(), relativo
        malas = [
            f"{relativo}:{n} {linea.strip()}"
            for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1)
            if _SALIDAS.search(linea) and _SENSIBLE.search(linea)
        ]
        assert malas == []


# S9-A1 (S9-D4, S9-D36 L-2): las medidas del atleta no dejan valores en los logs ----------

NOTA_DE_MEDIDA = "Nota privada de la medicion de prueba"
CAMPOS_DE_MEDIDA = ("value", "weight_g", "height_cm", "body_fat_pct", "notes")


async def test_alta_y_lista_de_medidas_no_dejan_valores_ni_blobs_en_los_logs(
    app_http: AsyncClient,
    api_prueba: FastAPI,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """El peso, la estatura, la grasa y la nota (en claro, en su forma de ancho fijo o como blob
    `apx1.`) no salen en el stdout JSON ni en `caplog`; los registros de `app.athletes` no llevan
    `value` ni los nombres de las cuatro columnas en sus `extra` (L-2)."""
    from tests.athletes._apoyo import cuerpo, ruta_metricas
    from tests.notifications._apoyo_avisos import socio

    configure_logging(api_prueba.state.settings)
    caplog.set_level(logging.DEBUG)
    coach = await usuario_real("coach")
    miembro = await socio(session, consentido=True)
    h = cabeceras(coach)
    ruta = ruta_metricas(miembro.id)  # una vez: el 422 revierte la sesión y expira `miembro`

    alta = await app_http.post(ruta, json=cuerpo(weight_g=73_450, notes=NOTA_DE_MEDIDA), headers=h)
    assert alta.status_code == 201, alta.text
    invalida = await app_http.post(ruta, json=cuerpo(weight_g=19_999), headers=h)
    assert invalida.status_code == 422, invalida.text
    lista = await app_http.get(ruta, headers=h)
    assert lista.status_code == 200, lista.text

    salida = capsys.readouterr()
    stdout = salida.out + salida.err
    assert "http_request" in stdout, "no se capturó el log JSON de acceso"
    texto = stdout + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    for valor in ("73450", "073450", "w073450", "19999", NOTA_DE_MEDIDA, "apx1."):
        assert valor not in texto, valor
    for registro in caplog.records:
        if registro.name.startswith("app.athletes"):
            assert not [c for c in CAMPOS_DE_MEDIDA if c in registro.__dict__], registro.name


async def test_la_suscripcion_push_no_deja_endpoint_ni_llaves_en_los_logs_ni_en_la_auditoria(
    app_http: AsyncClient,
    api_prueba: FastAPI,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """S10-D2 (US-194; M-6, N-09): alta, alta inválida (422), alta repetida y baja de una
    suscripción push: ni el stdout ni `caplog` ni la auditoría llevan el `endpoint`, `p256dh` ni
    `auth` (están en claro en la tabla; por eso `__audit_exclude__` y ningún log los nombra)."""
    from datetime import timedelta

    from sqlalchemy import text

    from tests.conftest import T0
    from tests.factories.members import make_member, unique_document
    from tests.members._apoyo_push import AUTH, P256DH, auditoria, endpoint

    configure_logging(api_prueba.state.settings)
    caplog.set_level(logging.DEBUG)
    socio = await make_member(
        session, document=unique_document(), data_consent_at=T0 - timedelta(days=1)
    )
    member_id = socio.id
    usuario = await usuario_real("member", member_id=member_id)
    cab = cabeceras(usuario)
    ruta = "/api/v1/me/push-subscription"
    cuerpo = {"endpoint": endpoint("sensible"), "keys": {"p256dh": P256DH, "auth": AUTH}}
    assert (await app_http.post(ruta, json=cuerpo, headers=cab)).status_code == 201
    assert (await app_http.post(ruta, json=cuerpo, headers=cab)).status_code == 200
    malo = {**cuerpo, "endpoint": "https://evil.example/ruta-secreta"}
    assert (await app_http.post(ruta, json=malo, headers=cab)).status_code == 422
    baja = {"endpoint": endpoint("sensible")}
    assert (await app_http.request("DELETE", ruta, json=baja, headers=cab)).status_code == 204

    salida = capsys.readouterr()
    texto = (
        salida.out + salida.err + caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    )
    assert "http_request" in texto, "no se capturó el log JSON de acceso"
    for secreto in (endpoint("sensible"), "suscripcion-sensible", P256DH, AUTH, "ruta-secreta"):
        assert secreto not in texto, secreto[:12]
    en_auditoria = str(await auditoria(session, member_id))
    assert "push_subscriptions" in en_auditoria
    for secreto in (endpoint("sensible"), P256DH, AUTH):
        assert secreto not in en_auditoria
    assert (await session.execute(text("SELECT 1"))).scalar_one() == 1
