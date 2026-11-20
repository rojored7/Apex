"""El correo de `create_user` y de `resend_link` sale sin retener los candados (S10-A4; S5-D238;
patrón de `39281ba`). Rojo A4.

Con un envío lento simulado, otra conexión toma, SIN esperar, el candado que la operación tomó
(el de transacción por correo en el alta; la fila `FOR UPDATE` del usuario en el reenvío) y ve ya
confirmados la cuenta y el token. El contrato de la respuesta no cambia (`email_sent`,
`activation_url`/`url`).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.auth import service
from tests.factories.users import make_user

FRONT = "https://gym.ejemplo.test"
CORREO = "alta-lenta@test.apex"


@pytest.fixture
def canal_falso(monkeypatch: pytest.MonkeyPatch) -> Any:
    async def remitente(session: Any, settings: Any) -> str:
        return "Gimnasio"

    monkeypatch.setattr("app.modules.auth.mail_texts.email_sender_name", remitente)
    return SimpleNamespace()  # `settings`: solo se pasa; el envío está sustituido


def _envio_lento(segunda: AsyncSession, comprobar: Any, vistos: dict[str, Any]) -> Any:
    async def envio(settings: Any, mensaje: Any) -> Any:
        vistos.update(await comprobar(segunda))
        await segunda.rollback()
        return SimpleNamespace(ok=True)

    return envio


async def _admin(sesion: AsyncSession) -> UUID:
    admin = await make_user(sesion, role="admin")
    return admin.id


async def test_el_alta_confirma_antes_de_enviar_el_correo(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    canal_falso: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    vistos: dict[str, Any] = {}

    async def comprobar(s: AsyncSession) -> dict[str, Any]:
        libre = await s.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": CORREO}
        )
        filas = await s.scalar(
            text("SELECT count(*) FROM auth.users WHERE email = :e"), {"e": CORREO}
        )
        tokens = await s.scalar(
            text(
                "SELECT count(*) FROM auth.one_time_tokens t JOIN auth.users u ON u.id = t.user_id "
                "WHERE u.email = :e"
            ),
            {"e": CORREO},
        )
        return {"candado_libre": libre, "cuenta": filas, "token": tokens}

    for modulo in ("users", "links"):
        monkeypatch.setattr(
            f"app.modules.auth.{modulo}.send_mail", _envio_lento(segunda, comprobar, vistos)
        )
    with actor_scope(admin):
        salida = await service.create_user(
            primera,
            email=CORREO,
            role="coach",
            by=admin,
            front_base_url=FRONT,
            settings=canal_falso,
        )
        await primera.commit()
    assert vistos == {"candado_libre": True, "cuenta": 1, "token": 1}
    assert salida.email_sent is True and salida.activation_url.startswith(f"{FRONT}/restablecer/")
    assert salida.user.email == CORREO


async def test_el_reenvio_confirma_antes_de_enviar_el_correo(
    dos_sesiones: tuple[AsyncSession, AsyncSession],
    seguridad: object,
    canal_falso: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primera, segunda = dos_sesiones
    admin = await _admin(primera)
    pendiente = await make_user(primera, role="coach", password=None)
    pendiente_id = pendiente.id
    vistos: dict[str, Any] = {}

    async def comprobar(s: AsyncSession) -> dict[str, Any]:
        await s.execute(text("SET LOCAL lock_timeout = '1s'"))
        fila = await s.scalar(
            text("SELECT id FROM auth.users WHERE id = :u FOR UPDATE NOWAIT"),
            {"u": pendiente_id},
        )
        tokens = await s.scalar(
            text("SELECT count(*) FROM auth.one_time_tokens WHERE user_id = :u"),
            {"u": pendiente_id},
        )
        return {"fila_libre": fila == pendiente_id, "token": tokens}

    for modulo in ("users", "links"):
        monkeypatch.setattr(
            f"app.modules.auth.{modulo}.send_mail", _envio_lento(segunda, comprobar, vistos)
        )
    with actor_scope(admin):
        salida = await service.resend_link(
            primera, pendiente_id, by=admin, front_base_url=FRONT, settings=canal_falso
        )
        await primera.commit()
    assert vistos == {"fila_libre": True, "token": 1}
    assert salida.email_sent is True and salida.url.startswith(f"{FRONT}/restablecer/")
    assert salida.purpose == "activate"
