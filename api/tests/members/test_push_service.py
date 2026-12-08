"""`members.service` de suscripciones push con PostgreSQL real (S10-D2, US-194; S10-D36; M-6, L-2).
Rojo D2.

- `add_push_subscription`: crea (`True`); la misma viva con las mismas llaves no escribe (`False`);
  el mismo socio con otras llaves la reemplaza; OTRO socio con las mismas llaves la reemplaza
  (`replaced`); OTRO socio con llaves distintas da 409 `push_endpoint_in_use` sin tocar la
  existente; tope de 10 vivas (la más antigua pasa a `replaced`); sin autorización 409
  `consent_required`; endpoint o llaves inválidos 422 sin repetir el valor; `user_agent` a 200.
- `remove_push_subscription`: baja lógica (`disabled_at`, `member`); ajena o ya baja, 404.
- `push_targets_for` y `disable_push_subscriptions` (para el envío).
- La auditoría no trae `endpoint` ni llaves; nunca hay borrado físico.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.members import service
from app.modules.members.exceptions import (
    MemberNotFound,
    PushConsentRequired,
    PushEndpointInUse,
    PushSubscriptionInvalid,
    PushSubscriptionNotFound,
)
from app.modules.members.models import PushSubscription
from app.modules.members.rules import MAX_LIVE_PUSH_SUBSCRIPTIONS
from app.modules.members.schemas import PushSubscriptionData
from tests.conftest import T0, CrearUsuario, UsuarioPrueba
from tests.factories.members import make_member, unique_document
from tests.members._apoyo import peticion
from tests.members._apoyo_push import (
    AUTH,
    OTRAS,
    P256DH,
    auditoria,
    datos,
    endpoint,
    filas,
    vivas,
)

pytestmark = pytest.mark.usefixtures("bus_listo")


async def socio(session: AsyncSession, *, consentimiento: bool = True) -> UUID:
    valores: dict[str, Any] = {"document": unique_document(), "phone": None, "email": None}
    if consentimiento:
        valores["data_consent_at"] = T0 - timedelta(days=1)
    return (await make_member(session, **valores)).id


async def agregar(
    session: AsyncSession, member_id: UUID, data: PushSubscriptionData, by: UUID
) -> bool:
    with peticion(session, by):
        creada = await service.add_push_subscription(session, member_id, data, by=by)
        await session.commit()
    return creada


@pytest.fixture
async def actor(usuario_real: CrearUsuario, reloj: FrozenClock) -> UsuarioPrueba:
    return await usuario_real("member")


# Altas e idempotencia ---------------------------------------------------------------------------


async def test_crea_una_suscripcion_viva(session: AsyncSession, actor: UsuarioPrueba) -> None:
    m = await socio(session)
    assert await agregar(session, m, datos(1, agente="Mozilla/5.0"), actor.id) is True
    [fila] = await filas(session, m)
    assert fila["endpoint"] == endpoint(1) and fila["p256dh"] == P256DH and fila["auth"] == AUTH
    assert fila["disabled_at"] is None and fila["disabled_reason"] is None
    assert fila["user_agent"] == "Mozilla/5.0" and fila["created_by"] == actor.id


async def test_la_misma_con_las_mismas_llaves_es_idempotente_y_no_escribe(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1), actor.id)
    antes = await filas(session, m)
    filas_audit = len(await auditoria(session, m))
    assert await agregar(session, m, datos(1), actor.id) is False
    assert await filas(session, m) == antes
    assert len(await auditoria(session, m)) == filas_audit


async def test_el_mismo_socio_con_otras_llaves_reemplaza_la_suya(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1), actor.id)
    assert await agregar(session, m, datos(1, llaves=OTRAS), actor.id) is True
    todas = await filas(session, m)
    assert {(f["disabled_reason"], f["p256dh"]) for f in todas} == {
        ("replaced", P256DH),
        (None, OTRAS[0]),
    }
    assert len(await vivas(session, m)) == 1


async def test_otro_socio_con_las_mismas_llaves_la_reemplaza(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    a, b = await socio(session), await socio(session)
    await agregar(session, a, datos(1), actor.id)
    assert await agregar(session, b, datos(1), actor.id) is True
    assert [f["disabled_reason"] for f in await filas(session, a)] == ["replaced"]
    assert len(await vivas(session, b)) == 1


async def test_otro_socio_con_llaves_distintas_da_409_sin_tocar_la_existente(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    a, b = await socio(session), await socio(session)
    await agregar(session, a, datos(1), actor.id)
    antes = await filas(session, a)
    with peticion(session, actor.id), pytest.raises(PushEndpointInUse) as e:
        await service.add_push_subscription(session, b, datos(1, llaves=OTRAS), by=actor.id)
    assert e.value.status == 409 and e.value.code == "push_endpoint_in_use"
    await session.rollback()
    assert await filas(session, a) == antes and await filas(session, b) == []


async def test_tope_de_diez_vivas_la_mas_antigua_pasa_a_replaced(
    session: AsyncSession, actor: UsuarioPrueba, reloj: FrozenClock
) -> None:
    m = await socio(session)
    for n in range(MAX_LIVE_PUSH_SUBSCRIPTIONS):
        await agregar(session, m, datos(n), actor.id)
        # La prueba corre en una sola transacción externa: `now()` es el mismo en todas; en
        # producción cada petición es su transacción. Se escalona `created_at` a mano.
        await session.execute(
            text(
                "UPDATE members.push_subscriptions SET created_at = created_at + "
                "make_interval(secs => :n) WHERE endpoint = :e"
            ),
            {"n": n, "e": endpoint(n)},
        )
        await session.commit()
    assert len(await vivas(session, m)) == 10
    await agregar(session, m, datos("nueva"), actor.id)
    activas = await vivas(session, m)
    assert len(activas) == 10 and endpoint(0) not in {f["endpoint"] for f in activas}
    assert endpoint("nueva") in {f["endpoint"] for f in activas}
    primera = next(f for f in await filas(session, m) if f["endpoint"] == endpoint(0))
    assert primera["disabled_reason"] == "replaced" and primera["disabled_at"] is not None


async def test_sin_autorizacion_de_datos_409_consent_required(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session, consentimiento=False)
    with peticion(session, actor.id), pytest.raises(PushConsentRequired) as e:
        await service.add_push_subscription(session, m, datos(1), by=actor.id)
    assert e.value.status == 409 and e.value.code == "consent_required"
    await session.rollback()
    assert await filas(session, m) == []


async def test_un_socio_inexistente_es_not_found(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    with peticion(session, actor.id), pytest.raises(MemberNotFound):
        await service.add_push_subscription(session, UUID(int=7), datos(1), by=actor.id)


@pytest.mark.parametrize(
    ("campo", "data"),
    [
        ("endpoint", PushSubscriptionData("https://evil.example/x", P256DH, AUTH)),
        ("endpoint", PushSubscriptionData("https://fcm.googleapis.com@x/", P256DH, AUTH)),
        ("p256dh", PushSubscriptionData(endpoint(1), "corta", AUTH)),
        ("auth", PushSubscriptionData(endpoint(1), P256DH, "no base64 !!")),
    ],
)
async def test_entradas_invalidas_422_sin_repetir_el_valor(
    campo: str, data: PushSubscriptionData, session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    with peticion(session, actor.id), pytest.raises(PushSubscriptionInvalid) as e:
        await service.add_push_subscription(session, m, data, by=actor.id)
    assert e.value.status == 422 and e.value.field == campo
    assert data.endpoint not in e.value.message and data.auth not in e.value.message
    await session.rollback()
    assert await filas(session, m) == []


async def test_el_user_agent_se_recorta_a_200(session: AsyncSession, actor: UsuarioPrueba) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1, agente="x" * 500), actor.id)
    [fila] = await filas(session, m)
    assert fila["user_agent"] == "x" * 200


# Bajas ----------------------------------------------------------------------------------------


async def test_la_baja_es_logica_y_no_borra(
    session: AsyncSession, actor: UsuarioPrueba, reloj: FrozenClock
) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1), actor.id)
    with peticion(session, actor.id):
        await service.remove_push_subscription(session, m, endpoint(1), by=actor.id)
        await session.commit()
    [fila] = await filas(session, m)
    assert fila["disabled_reason"] == "member" and fila["disabled_at"] == reloj.now_utc()
    with peticion(session, actor.id), pytest.raises(PushSubscriptionNotFound) as e:
        await service.remove_push_subscription(session, m, endpoint(1), by=actor.id)
    assert e.value.status == 404


async def test_dar_de_baja_la_de_otro_socio_es_404_y_no_la_toca(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    a, b = await socio(session), await socio(session)
    await agregar(session, a, datos(1), actor.id)
    with peticion(session, actor.id), pytest.raises(PushSubscriptionNotFound):
        await service.remove_push_subscription(session, b, endpoint(1), by=actor.id)
    assert len(await vivas(session, a)) == 1


async def test_una_baja_con_un_endpoint_de_forma_invalida_es_404(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    with peticion(session, actor.id), pytest.raises(PushSubscriptionNotFound):
        await service.remove_push_subscription(session, m, "no-es-url", by=actor.id)


async def test_se_puede_volver_a_suscribir_tras_la_baja(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1), actor.id)
    with peticion(session, actor.id):
        await service.remove_push_subscription(session, m, endpoint(1), by=actor.id)
        await session.commit()
    assert await agregar(session, m, datos(1), actor.id) is True
    assert len(await filas(session, m)) == 2 and len(await vivas(session, m)) == 1


# Envío -----------------------------------------------------------------------------------------


async def test_targets_y_baja_por_envio(session: AsyncSession, actor: UsuarioPrueba) -> None:
    m = await socio(session)
    for n in (1, 2, 3):
        await agregar(session, m, datos(n), actor.id)
    with peticion(session, actor.id):
        await service.remove_push_subscription(session, m, endpoint(3), by=actor.id)
        await session.commit()
        destinos = await service.push_targets_for(session, m)
    assert sorted(t.endpoint for t in destinos) == [endpoint(1), endpoint(2)]
    assert all(t.p256dh == P256DH and t.auth == AUTH for t in destinos)
    assert "fcm.googleapis.com" not in repr(destinos) and AUTH not in repr(destinos)
    with peticion(session, actor.id):
        n = await service.disable_push_subscriptions(session, [destinos[0].id], "gone")
        await session.commit()
    assert n == 1
    assert [f["disabled_reason"] for f in await filas(session, m)].count("gone") == 1
    assert len(await service.push_targets_for(session, m)) == 1


async def test_la_baja_por_envio_bloquea_en_el_orden_de_creacion(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    """DB-L1 (V7, S10-D106): `FOR UPDATE` con `ORDER BY (created_at, id)`, el orden de `_live_of`:
    dos pasadas que dan de baja los mismos destinos no se cruzan en un interbloqueo."""
    from sqlalchemy import event

    m = await socio(session)
    for n in (1, 2, 3):
        await agregar(session, m, datos(n), actor.id)
    ids = [t.id for t in await service.push_targets_for(session, m)]
    vistas: list[str] = []

    def espiar(_c: Any, _cur: Any, sentencia: str, *_a: Any) -> None:
        if "FOR UPDATE" in sentencia and "push_subscriptions" in sentencia:
            vistas.append(sentencia)

    sync_engine = session.bind.sync_engine  # type: ignore[union-attr]
    event.listen(sync_engine, "before_cursor_execute", espiar)
    try:
        with peticion(session, actor.id):
            await service.disable_push_subscriptions(session, ids, "gone")
            await session.commit()
    finally:
        event.remove(sync_engine, "before_cursor_execute", espiar)
    assert vistas, "no se vio la consulta con FOR UPDATE"
    assert all("ORDER BY" in v and v.index("ORDER BY") < v.index("FOR UPDATE") for v in vistas)


# Auditoría y base ------------------------------------------------------------------------------


async def test_la_auditoria_no_trae_endpoint_ni_llaves(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    await agregar(session, m, datos(1), actor.id)
    with peticion(session, actor.id):
        await service.remove_push_subscription(session, m, endpoint(1), by=actor.id)
        await session.commit()
    filas_audit = await auditoria(session, m)
    assert [f["action"] for f in filas_audit] == ["insert", "update"]
    texto = str([(f["before"], f["after"]) for f in filas_audit])
    for secreto in (endpoint(1), "fcm.googleapis.com", P256DH, AUTH):
        assert secreto not in texto
    assert "disabled_reason" in str(filas_audit[1]["after"])


async def test_el_repr_de_los_datos_y_de_la_fila_no_filtra_secretos(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    m = await socio(session)
    texto = repr(datos(1))
    assert endpoint(1) not in texto and P256DH not in texto and AUTH not in texto
    await agregar(session, m, datos(1), actor.id)
    fila = (await session.scalars(select(PushSubscription))).first()
    assert fila is not None and endpoint(1) not in repr(fila) and P256DH not in repr(fila)


async def test_dos_vivas_con_el_mismo_endpoint_las_impide_la_base(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    a, b = await socio(session), await socio(session)
    await agregar(session, a, datos(1), actor.id)
    with pytest.raises(DBAPIError):
        await session.execute(
            text(
                "INSERT INTO members.push_subscriptions (id, created_by, member_id, endpoint, "
                "p256dh, auth) VALUES (gen_random_uuid(), :u, :m, :e, :p, :a)"
            ),
            {"u": actor.id, "m": b, "e": endpoint(1), "p": P256DH, "a": AUTH},
        )
    await session.rollback()


async def test_sin_autorizacion_vigente_o_dado_de_baja_no_hay_destinos(
    session: AsyncSession, actor: UsuarioPrueba
) -> None:
    """Ley 1581: si la autorización se retira o el socio se da de baja, `push_targets_for` no
    entrega destinos aunque las suscripciones sigan vivas."""
    a, b = await socio(session), await socio(session)
    await agregar(session, a, datos(1), actor.id)
    await agregar(session, b, datos(2), actor.id)
    await session.execute(
        text("UPDATE members.members SET data_consent_at = NULL WHERE id = :m"), {"m": a}
    )
    await session.execute(
        text("UPDATE members.members SET deleted_at = now() WHERE id = :m"), {"m": b}
    )
    await session.commit()
    assert await service.push_targets_for(session, a) == []
    assert await service.push_targets_for(session, b) == []
