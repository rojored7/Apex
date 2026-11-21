"""Envío de avisos `push` por el motor común (S10-D6; S10-D38, S10-D85; M-6, L-3). # Rojo D6

Un `PushDelivery` con un canal sustituido (nunca sale a internet) recorre el motor de
`sending.py`: una 410 de dos suscripciones; todas muertas; 5xx reintenta; `skipped` con su motivo;
con el keyring sin cargar; dos pasadas no duplican; y el envío corre con el rol real
`apex_worker`. Ningún `endpoint`, `p256dh` ni `auth` se imprime en una aserción.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.modules.notifications import sending, sending_push
from app.modules.notifications.channels.base import PushKeys
from app.modules.notifications.service import NotificationFailed, NotificationSent
from tests.members._apoyo_push import AUTH, P256DH
from tests.migrations.conftest import RolesDb, apex_roles, url_por_rol  # noqa: F401
from tests.migrations.test_db_grants import propietario
from tests.notifications._apoyo_avisos import HOY, eventos_de
from tests.notifications._apoyo_envio import estado_de
from tests.notifications._apoyo_push import (
    MUERTA,
    OK,
    RECHAZADA,
    CanalPushFalso,
    aviso_push,
    habilitar_push,
    regla_push,
    socio_con_push,
    suscripciones_de,
)

Fabrica = async_sessionmaker[AsyncSession]

pytestmark = pytest.mark.usefixtures("bus_confirmado", "reloj")


async def _pasada(fabrica: Fabrica, canal: CanalPushFalso, **kw: Any) -> Any:
    return await sending.send_pending(fabrica, HOY, delivery=sending_push.PushDelivery(canal), **kw)


async def test_envia_a_cada_suscripcion_con_titulo_cuerpo_url_fija_y_llaves(
    fabrica: Fabrica,
) -> None:
    await habilitar_push(fabrica)
    miembro, subs = await socio_con_push(fabrica, suscripciones=2)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso()
    enviado = eventos_de(NotificationSent)

    resultado = await _pasada(fabrica, canal)

    assert (resultado.enviados, resultado.fallidos, resultado.omitidos) == (1, 0, 0)
    assert sorted(p.to for p in canal.enviados) == sorted(s.endpoint for s in subs)
    for payload in canal.enviados:
        assert payload.subject == "Tu membresía vence pronto"
        assert payload.body.startswith("Hola Lucía")
        assert payload.url == "/mi"  # L-3: la lista fija, nunca la plantilla
        assert isinstance(payload.keys, PushKeys)
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("sent", 1, None)
    assert [(e.notification_id, e.channel) for e in enviado.vistos] == [(aviso.id, "push")]


async def test_una_410_de_dos_da_de_baja_solo_la_muerta_y_el_aviso_sale_sent(
    fabrica: Fabrica,
) -> None:
    await habilitar_push(fabrica)
    miembro, (muerta, viva) = await socio_con_push(fabrica, suscripciones=2)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso(por_endpoint={muerta.endpoint: MUERTA})

    resultado = await _pasada(fabrica, canal)

    assert (resultado.enviados, resultado.fallidos) == (1, 0)
    assert (await estado_de(fabrica, aviso.id))["status"] == "sent"
    filas = {f["id"]: f for f in await suscripciones_de(fabrica, miembro.id)}
    assert filas[muerta.id]["disabled_reason"] == "gone"
    assert filas[muerta.id]["disabled_at"] is not None
    assert filas[viva.id]["disabled_at"] is None


async def test_todas_muertas_cierra_failed_invalid_recipient_sin_mas_reintentos(
    fabrica: Fabrica,
) -> None:
    await habilitar_push(fabrica)
    miembro, subs = await socio_con_push(fabrica, suscripciones=2)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso(por_endpoint={s.endpoint: MUERTA for s in subs})
    fallido = eventos_de(NotificationFailed)

    primera = await _pasada(fabrica, canal)
    segunda = await _pasada(fabrica, canal)

    assert (primera.enviados, primera.fallidos) == (0, 1)
    assert len(canal.enviados) == 2  # la segunda pasada no reenvía nada
    assert (segunda.enviados, segunda.fallidos, segunda.pendientes) == (0, 0, 0)
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["last_error"]) == ("failed", "invalid_recipient")
    assert fila["attempts"] == sending.NOTIFY_MAX_ATTEMPTS
    assert [(e.notification_id, e.channel) for e in fallido.vistos] == [(aviso.id, "push")]
    todas = await suscripciones_de(fabrica, miembro.id)
    assert all(f["disabled_reason"] == "gone" for f in todas)


async def test_un_5xx_reintenta_en_la_pasada_siguiente_y_no_da_de_baja(fabrica: Fabrica) -> None:
    await habilitar_push(fabrica)
    miembro, (sub,) = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso(por_endpoint={sub.endpoint: RECHAZADA})

    primera = await _pasada(fabrica, canal)
    fila = await estado_de(fabrica, aviso.id)
    assert (primera.fallidos, fila["status"], fila["last_error"], fila["attempts"]) == (
        1,
        "failed",
        "refused",
        1,
    )
    canal.por_endpoint[sub.endpoint] = OK
    segunda = await _pasada(fabrica, canal)

    assert segunda.enviados == 1
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["attempts"], fila["last_error"]) == ("sent", 2, None)
    assert (await suscripciones_de(fabrica, miembro.id))[0]["disabled_at"] is None


async def test_dos_pasadas_sobre_un_aviso_enviado_no_duplican(fabrica: Fabrica) -> None:
    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(fabrica)
    await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso()

    await _pasada(fabrica, canal)
    segunda = await _pasada(fabrica, canal)

    assert len(canal.enviados) == 1
    assert (segunda.enviados, segunda.pendientes) == (0, 0)


@pytest.mark.parametrize(
    ("preparar", "motivo"),
    [
        ("sin_preferencia", "canal_desactivado_socio"),
        ("sin_suscripcion_viva", "canal_desactivado_socio"),
        ("sin_consentimiento", "sin_consentimiento"),
    ],
)
async def test_omite_con_su_motivo_sin_enviar_ni_gastar_intento(
    fabrica: Fabrica, preparar: str, motivo: str
) -> None:
    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(
        fabrica,
        suscripciones=0 if preparar == "sin_suscripcion_viva" else 1,
        preferencia=preparar != "sin_preferencia",
        consentido=preparar != "sin_consentimiento",
    )
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso()

    resultado = await _pasada(fabrica, canal)

    assert (resultado.enviados, resultado.omitidos) == (0, 1)
    assert canal.enviados == []
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["skip_reason"], fila["attempts"]) == ("skipped", motivo, 0)


async def test_sin_suscripcion_al_preparar_omite_con_sin_suscripcion(
    fabrica: Fabrica, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La baja ocurre entre `channels_for` y `push_targets_for`: queda `sin_suscripcion`."""
    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)

    async def sin_destinos(*_: Any, **__: Any) -> list[Any]:
        return []

    monkeypatch.setattr(sending_push.members_service, "push_targets_for", sin_destinos)

    await _pasada(fabrica, CanalPushFalso())

    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["skip_reason"]) == ("skipped", "sin_suscripcion")


async def test_el_canal_apagado_en_settings_omite_como_no_configurado(fabrica: Fabrica) -> None:
    miembro, _ = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    canal = CanalPushFalso()

    await _pasada(fabrica, canal)

    assert canal.enviados == []
    assert (await estado_de(fabrica, aviso.id))["skip_reason"] == "canal_no_configurado"


async def test_sin_credenciales_vapid_el_lote_espera_sin_omitir(fabrica: Fabrica) -> None:
    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)

    resultado = await _pasada(fabrica, CanalPushFalso(configured=False))

    assert (resultado.sin_credenciales, resultado.enviados, resultado.pendientes) == (True, 0, 1)
    assert (await estado_de(fabrica, aviso.id))["status"] == "pending"


async def test_un_canal_que_lanza_cuenta_failed_unknown_y_no_da_de_baja(fabrica: Fabrica) -> None:
    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)

    resultado = await _pasada(fabrica, CanalPushFalso(lanzar=RuntimeError("bug")))

    assert resultado.fallidos == 1
    fila = await estado_de(fabrica, aviso.id)
    assert (fila["status"], fila["last_error"]) == ("failed", "unknown")
    assert (await suscripciones_de(fabrica, miembro.id))[0]["disabled_at"] is None


async def test_funciona_con_el_keyring_sin_cargar_porque_no_descifra_nada(
    fabrica: Fabrica,
) -> None:
    from app.core.crypto.keyring import configure_keyring

    await habilitar_push(fabrica)
    miembro, _ = await socio_con_push(fabrica)
    aviso = await aviso_push(fabrica, await regla_push(fabrica), miembro)
    configure_keyring(None)  # el custodio sellado: ninguna clase cargada
    canal = CanalPushFalso()

    resultado = await _pasada(fabrica, canal)

    assert resultado.enviados == 1
    assert (await estado_de(fabrica, aviso.id))["status"] == "sent"
    async with fabrica() as sesion:
        descifrados = await sesion.scalar(
            text("SELECT count(*) FROM crypto.crypto_ops WHERE verb IN ('decrypt', 'reveal')")
        )
    assert descifrados == 0


async def test_la_baja_gone_deja_auditoria_de_la_suscripcion_sin_secretos(
    fabrica: Fabrica,
) -> None:
    await habilitar_push(fabrica)
    miembro, (sub,) = await socio_con_push(fabrica)
    await aviso_push(fabrica, await regla_push(fabrica), miembro)

    await _pasada(fabrica, CanalPushFalso(por_endpoint={sub.endpoint: MUERTA}))

    async with fabrica() as sesion:
        filas = (
            await sesion.execute(
                text(
                    "SELECT before, after FROM audit.audit_log "
                    "WHERE table_name = 'members.push_subscriptions' AND action = 'update' "
                    "AND record_id = :i"
                ),
                {"i": sub.id},
            )
        ).all()
    assert len(filas) == 1
    contenido = json.dumps([f._asdict() for f in filas], default=str)
    for secreto in (sub.endpoint, sub.p256dh, sub.auth):
        assert secreto not in contenido


# P-ROL: con el rol real del worker ------------------------------------------------------------


def test_apex_worker_envia_push_lee_destinos_cierra_el_aviso_y_da_de_baja(
    apex_roles: RolesDb,  # noqa: F811
) -> None:
    """El envío completo con `apex_worker`: lee `settings`, reglas, socio y destinos; cierra el
    aviso (`attempts`, `status`, `last_error`) y da de baja la suscripción muerta (`gone`)."""

    socio, regla, plantilla, aviso, viva = (str(uuid4()) for _ in range(5))
    endpoint = f"https://fcm.googleapis.com/fcm/send/rol-{uuid4().hex}"
    sistema = str(SYSTEM_USER_ID)
    propietario(
        apex_roles,
        "INSERT INTO members.members (id, created_by, first_name, last_name, document, "  # noqa: S608
        "document_idx, data_consent_at) "
        f"VALUES ('{socio}', '{sistema}', 'Ana', 'Push', 'apx1.doc', 'idx-{socio}', now())",
        "INSERT INTO members.push_subscriptions (id, created_by, member_id, endpoint, p256dh, "  # noqa: S608
        f"auth) VALUES ('{viva}', '{sistema}', '{socio}', '{endpoint}', '{P256DH}', '{AUTH}')",
        "INSERT INTO members.member_channel_preferences (id, created_by, member_id, channel, "  # noqa: S608
        f"active) VALUES (gen_random_uuid(), '{sistema}', '{socio}', 'push', true)",
        "INSERT INTO notifications.notification_templates (id, created_by, name, subject, body) "  # noqa: S608
        f"VALUES ('{plantilla}', '{sistema}', 'T {plantilla}', 'Asunto', 'Cuerpo')",
        "INSERT INTO notifications.notification_rules (id, created_by, name, trigger, "  # noqa: S608
        "offset_days, channel, template_id, is_active) "
        f"VALUES ('{regla}', '{sistema}', 'R', 'membership_expiring', -3, 'push', "
        f"'{plantilla}', true)",
        "INSERT INTO notifications.notifications (id, created_by, rule_id, member_id, "  # noqa: S608
        "membership_id, target_date, channel, status, rendered_subject, rendered_body) "
        f"VALUES ('{aviso}', '{sistema}', '{regla}', '{socio}', gen_random_uuid(), "
        f"'{HOY.isoformat()}', 'push', 'pending', 'Asunto', 'Cuerpo')",
        "INSERT INTO settings.settings_sections (id, created_by, key, value, version) "  # noqa: S608
        f"VALUES (gen_random_uuid(), '{sistema}', 'channels', "
        f"'{json.dumps({'push': {'enabled': True, 'send_interval_s': 300}})}'::jsonb, 0)",
    )
    canal = CanalPushFalso(por_endpoint={endpoint: MUERTA})

    async def correr() -> Any:
        motor = create_async_engine(url_por_rol(apex_roles, "apex_worker"))
        try:
            fabrica = async_sessionmaker(motor, expire_on_commit=False)
            with actor_scope(SYSTEM_USER_ID):
                return await sending.send_pending(
                    fabrica, HOY, delivery=sending_push.PushDelivery(canal)
                )
        finally:
            await motor.dispose()

    try:
        resultado = asyncio.run(correr())
        assert (resultado.enviados, resultado.fallidos) == (0, 1)

        async def leer() -> tuple[Any, Any]:
            c = await asyncpg.connect(apex_roles.dsn())
            try:
                a = await c.fetchrow(
                    "SELECT status, attempts, last_error FROM notifications.notifications "
                    "WHERE id = $1",
                    UUID(aviso),
                )
                s = await c.fetchrow(
                    "SELECT disabled_reason FROM members.push_subscriptions WHERE id = $1",
                    UUID(viva),
                )
                return a, s
            finally:
                await c.close()

        fila, baja = asyncio.run(leer())
        assert (fila["status"], fila["last_error"]) == ("failed", "invalid_recipient")
        assert fila["attempts"] == sending.NOTIFY_MAX_ATTEMPTS
        assert baja["disabled_reason"] == "gone"
    finally:
        propietario(
            apex_roles,
            "DELETE FROM members.push_subscriptions",
            "DELETE FROM notifications.notifications",
            "DELETE FROM notifications.notification_rules",
            "DELETE FROM notifications.notification_templates",
            "DELETE FROM settings.settings_sections WHERE key = 'channels'",
            "DELETE FROM members.member_channel_preferences",
            f"DELETE FROM members.members WHERE id = '{socio}'",  # noqa: S608
        )
