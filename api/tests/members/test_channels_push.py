"""`channels_for`, `get_channels` y `set_channels` con el canal `push` y PostgreSQL real
(S10-D3, US-193; S10-D37; S10-P14). Rojo D3.

- `set_channels` acepta `push` (el CHECK de `0050` lo admite) y rechaza con 409 `consent_required`
  activar `email` o `push` sin autorización de datos, sin escribir y sin importar el orden de los
  items; desactivar cualquier canal sin autorización sigue permitido.
- `push` solo es EFECTIVO con autorización, fila activa y una suscripción viva: dar de baja la
  última suscripción lo apaga sin tocar la preferencia guardada.
- `channels_for` suma UNA consulta a `members.push_subscriptions` por lote (no una por socio) y
  sigue haciendo UNA a las preferencias; `ChannelsOut.has_push` dice si hay suscripción viva.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.members import service
from app.modules.members.exceptions import ConsentRequired
from app.modules.members.schemas import ChannelItem, MemberChannelState
from tests.conftest import T0, ContadorDeConsultas, CrearUsuario, UsuarioPrueba
from tests.factories.members import make_member, unique_document
from tests.members._apoyo import peticion
from tests.members._apoyo_push import datos, endpoint

pytestmark = pytest.mark.usefixtures("bus_listo")

WA = "whatsapp_link"
CORREO = "email"
PUSH = "push"
TABLA_PREFS = "members.member_channel_preferences"
TABLA_PUSH = "members.push_subscriptions"


@pytest.fixture
async def actor(usuario_real: CrearUsuario, reloj: FrozenClock) -> UsuarioPrueba:
    return await usuario_real("member")


async def socio_con(session: AsyncSession, *, consentimiento: bool = True, **cambios: Any) -> UUID:
    valores: dict[str, Any] = {"document": unique_document(), "phone": None, "email": None}
    if consentimiento:
        valores["data_consent_at"] = T0 - timedelta(days=1)
    valores.update(cambios)
    return (await make_member(session, **valores)).id


async def fijar(session: AsyncSession, member_id: UUID, items: list[ChannelItem], by: UUID) -> Any:
    with peticion(session, by):
        salida = await service.set_channels(session, member_id, items, by)
        await session.commit()
    return salida


async def suscribir(session: AsyncSession, member_id: UUID, n: int, by: UUID) -> None:
    with peticion(session, by):
        await service.add_push_subscription(session, member_id, datos(n), by=by)
        await session.commit()


async def dar_de_baja(session: AsyncSession, member_id: UUID, n: int, by: UUID) -> None:
    with peticion(session, by):
        await service.remove_push_subscription(session, member_id, endpoint(n), by=by)
        await session.commit()


async def preferencias(session: AsyncSession, member_id: UUID) -> list[tuple[str, bool]]:
    consulta = text(
        f"SELECT channel, active FROM {TABLA_PREFS} WHERE member_id = :m ORDER BY channel"  # noqa: S608
    )
    filas = (await session.execute(consulta, {"m": member_id})).all()
    return [(f.channel, f.active) for f in filas]


# set_channels -----------------------------------------------------------------------------------


async def test_set_channels_guarda_la_preferencia_push(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    socio = await socio_con(session)
    salida = await fijar(session, socio, [ChannelItem(channel=PUSH, active=True)], actor.id)
    assert [(c.channel, c.active) for c in salida.channels] == [(PUSH, True)]
    assert await preferencias(session, socio) == [(PUSH, True)]


@pytest.mark.parametrize("canal", [PUSH, CORREO])
async def test_activar_email_o_push_sin_autorizacion_da_409_consent_required_sin_escribir(
    session: AsyncSession, actor: UsuarioPrueba, canal: str
) -> None:
    socio = await socio_con(session, consentimiento=False)
    items = [ChannelItem(channel=WA, active=False), ChannelItem(channel=canal, active=True)]  # type: ignore[arg-type]
    with pytest.raises(ConsentRequired) as capturado, peticion(session, actor.id):
        await service.set_channels(session, socio, items, actor.id)
    await session.rollback()
    assert (capturado.value.status, capturado.value.code) == (409, "consent_required")
    assert await preferencias(session, socio) == []


async def test_desactivar_push_sin_autorizacion_se_permite(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    socio = await socio_con(session, consentimiento=False)
    salida = await fijar(session, socio, [ChannelItem(channel=PUSH, active=False)], actor.id)
    assert [(c.channel, c.active) for c in salida.channels] == [(PUSH, False)]
    assert salida.effective == [] and salida.has_consent is False


# Efectivo: autorización + fila activa + suscripción viva ----------------------------------------


async def test_push_activo_sin_suscripcion_no_es_efectivo_y_con_suscripcion_si(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    socio = await socio_con(session)
    sin = await fijar(session, socio, [ChannelItem(channel=PUSH, active=True)], actor.id)
    assert sin.effective == [WA] and sin.has_push is False

    await suscribir(session, socio, 1, actor.id)
    session.expunge_all()
    con = await service.get_channels(session, socio)
    assert con.effective == [PUSH, WA] and con.has_push is True


async def test_dar_de_baja_la_ultima_suscripcion_apaga_push_sin_tocar_la_preferencia(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    socio = await socio_con(session)
    await suscribir(session, socio, 1, actor.id)
    await suscribir(session, socio, 2, actor.id)
    await fijar(session, socio, [ChannelItem(channel=PUSH, active=True)], actor.id)
    await dar_de_baja(session, socio, 1, actor.id)
    session.expunge_all()
    una_viva = await service.get_channels(session, socio)
    assert PUSH in una_viva.effective

    await dar_de_baja(session, socio, 2, actor.id)
    session.expunge_all()
    ninguna = await service.get_channels(session, socio)
    assert PUSH not in ninguna.effective and ninguna.has_push is False
    assert [(c.channel, c.active) for c in ninguna.channels] == [(PUSH, True)]


async def test_una_suscripcion_ajena_no_hace_efectivo_el_push_de_otro_socio(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    a, b = await socio_con(session), await socio_con(session)
    await suscribir(session, a, 1, actor.id)
    await fijar(session, b, [ChannelItem(channel=PUSH, active=True)], actor.id)
    session.expunge_all()
    estado = await service.channels_for(session, [a, b])
    assert estado[a] == MemberChannelState(True, frozenset({WA}))
    assert estado[b] == MemberChannelState(True, frozenset({WA}))


# channels_for: lote -----------------------------------------------------------------------------


async def test_channels_for_da_push_efectivo_por_socio_en_un_lote(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    listo = await socio_con(session)
    sin_sub = await socio_con(session)
    sin_pref = await socio_con(session)
    sin_consent = await socio_con(session, consentimiento=False)
    for socio in (listo, sin_sub):
        await fijar(session, socio, [ChannelItem(channel=PUSH, active=True)], actor.id)
    await suscribir(session, listo, 1, actor.id)
    await suscribir(session, sin_pref, 2, actor.id)
    session.expunge_all()
    estado = await service.channels_for(session, [listo, sin_sub, sin_pref, sin_consent])
    assert estado == {
        listo: MemberChannelState(True, frozenset({WA, PUSH})),
        sin_sub: MemberChannelState(True, frozenset({WA})),
        sin_pref: MemberChannelState(True, frozenset({WA})),
        sin_consent: MemberChannelState(False, frozenset()),
    }


async def test_channels_for_hace_una_consulta_a_las_suscripciones_y_una_a_las_preferencias(
    session: AsyncSession, actor: UsuarioPrueba, contador_de_consultas: ContadorDeConsultas
) -> None:
    ids = [await socio_con(session) for _ in range(5)]
    session.expunge_all()
    with contador_de_consultas.midiendo():
        await service.channels_for(session, ids)
    assert contador_de_consultas.de(TABLA_PREFS) == 1
    assert contador_de_consultas.de(TABLA_PUSH) == 1


async def test_channels_for_sin_ids_no_consulta_las_suscripciones(
    session: AsyncSession, contador_de_consultas: ContadorDeConsultas
) -> None:
    with contador_de_consultas.midiendo():
        assert await service.channels_for(session, []) == {}
    assert contador_de_consultas.de(TABLA_PUSH) == 0
