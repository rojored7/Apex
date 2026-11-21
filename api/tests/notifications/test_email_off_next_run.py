"""Apagar el correo desde el portal se refleja en la siguiente corrida de `notify`
(S10-D3, US-193 CA5; S10-D37). Rojo D3.

El socio cambia su preferencia por el mismo camino del portal (`members.service.set_channels`,
con `FrozenClock` en `HOY`):
- antes de generar: el aviso de correo nace `skipped` con `canal_desactivado_socio` y el envío no
  manda nada;
- con el aviso ya `pending`: la corrida de envío siguiente no lo manda (lo deja `skipped`) y el
  canal no recibe ningún mensaje;
- al volver a encender el correo, el aviso del día siguiente nace `pending` y se envía.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.modules.members import service as members_service
from app.modules.members.schemas import ChannelItem
from app.modules.notifications import service
from tests.notifications._apoyo import en_peticion
from tests.notifications._apoyo_avisos import HOY
from tests.notifications._apoyo_envio import CanalFalso, escenario_job

pytestmark = pytest.mark.usefixtures("bus_confirmado", "reloj")

Fabrica = async_sessionmaker[AsyncSession]


async def preferencia_de_correo(fabrica: Fabrica, member_id: object, activo: bool) -> None:
    """Como `PATCH /me/channels`: `set_channels` con el socio como autor."""
    async with fabrica() as sesion:
        with actor_scope(SYSTEM_USER_ID):
            await members_service.set_channels(
                sesion,
                member_id,  # type: ignore[arg-type]
                [ChannelItem(channel="email", active=activo)],
                SYSTEM_USER_ID,
            )
            await sesion.commit()


async def generar(fabrica: Fabrica, dias: int = 0) -> int:
    async with fabrica() as sesion:
        resultado = await en_peticion(
            sesion,
            SYSTEM_USER_ID,
            lambda: service.generate_today(sesion, HOY + timedelta(days=dias)),
        )
    return resultado.generados


async def avisos(fabrica: Fabrica) -> list[tuple[str, str | None]]:
    async with fabrica() as sesion:
        filas = await sesion.execute(
            text(
                "SELECT status, skip_reason FROM notifications.notifications "
                "ORDER BY target_date, created_at"
            )
        )
        return [(f.status, f.skip_reason) for f in filas]


async def test_con_el_correo_apagado_antes_de_generar_el_aviso_nace_skipped_y_no_se_envia(
    fabrica: Fabrica,
) -> None:
    socio = await escenario_job(fabrica)
    await preferencia_de_correo(fabrica, socio.id, False)
    canal = CanalFalso()

    assert await generar(fabrica) == 0
    with actor_scope(SYSTEM_USER_ID):
        enviado = await service.send_pending(fabrica, HOY, channel=canal)

    assert await avisos(fabrica) == [("skipped", "canal_desactivado_socio")]
    assert enviado.enviados == 0 and canal.enviados == []


async def test_un_aviso_pendiente_no_se_envia_tras_apagar_el_correo(fabrica: Fabrica) -> None:
    socio = await escenario_job(fabrica)
    assert await generar(fabrica) == 1
    assert await avisos(fabrica) == [("pending", None)]

    await preferencia_de_correo(fabrica, socio.id, False)
    canal = CanalFalso()
    with actor_scope(SYSTEM_USER_ID):
        enviado = await service.send_pending(fabrica, HOY, channel=canal)

    assert enviado.enviados == 0 and canal.enviados == []
    [(estado, _)] = await avisos(fabrica)
    assert estado == "skipped"


async def test_con_el_correo_encendido_el_aviso_pendiente_si_se_envia(fabrica: Fabrica) -> None:
    await escenario_job(fabrica)
    assert await generar(fabrica) == 1
    canal = CanalFalso()
    with actor_scope(SYSTEM_USER_ID):
        enviado = await service.send_pending(fabrica, HOY, channel=canal)
    assert (enviado.enviados, len(canal.enviados)) == (1, 1)
    assert await avisos(fabrica) == [("sent", None)]
