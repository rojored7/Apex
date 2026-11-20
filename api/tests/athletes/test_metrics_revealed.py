"""`athletes.service.list_metrics_revealed` con PostgreSQL real (S10-B4, US-191 CA2; S10-D31;
S10-P11). Rojo B4.

- Devuelve los valores correctos de las mediciones vigentes (las anuladas no salen), por fecha
  descendente, sin abrir una puerta de descifrado nueva (la de `athletes/metrics.py`).
- UNA fila `decrypt` de `crypto_ops` (clase `athlete.metric`, propósito `reveal`, `count` = campos
  descifrados, sin `record_id`) y UNA fila `reveal` de la auditoría por petición (`record_id` = el
  socio, `after = {count, fields, ip}`, el usuario que llama), ambas sin valores.
- Página vacía: audita con `count = 0` y no descifra nada.
- Tope de 50 por página: 51 da 422 con `field = "limit"`.
- Custodio sellado: `CryptoUnavailable` y NINGUNA fila `reveal`.
- Nada de lo revelado llega a los registros.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.core.crypto.errors import CryptoUnavailable
from app.core.crypto.keyring import configure_keyring
from app.core.pagination import PageParams
from app.modules.athletes import service
from app.modules.athletes.exceptions import MetricValidationError
from tests.athletes._apoyo import CLASE, FECHA, IP, TABLA, alta
from tests.conftest import CrearUsuario, UsuarioPrueba
from tests.factories.athletes import make_metric
from tests.notifications._apoyo_avisos import socio

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


@pytest.fixture
async def duena(usuario_real: CrearUsuario) -> UsuarioPrueba:
    return await usuario_real("member")


async def _revelar(
    session: AsyncSession, quien: UUID, member_id: UUID, limit: int = 25, offset: int = 0
) -> Any:
    session.expunge_all()
    with actor_scope(quien):
        try:
            salida = await service.list_metrics_revealed(
                session, member_id, PageParams(limit=limit, offset=offset), by=quien, ip=IP
            )
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
    return salida


async def _ops(session: AsyncSession, verbo: str) -> list[dict[str, Any]]:
    filas = await session.execute(
        text("SELECT * FROM crypto.crypto_ops WHERE verb = :v AND data_class = :c ORDER BY at, id"),
        {"v": verbo, "c": CLASE},
    )
    return [dict(f) for f in filas.mappings()]


async def _reveals(session: AsyncSession, member_id: UUID) -> list[dict[str, Any]]:
    filas = await session.execute(
        text(
            "SELECT * FROM audit.audit_log WHERE action = 'reveal' AND table_name = :t "
            "AND subject_member_id = :m ORDER BY seq"
        ),
        {"t": TABLA, "m": member_id},
    )
    return [dict(f) for f in filas.mappings()]


async def test_devuelve_los_valores_vigentes_por_fecha_descendente_sin_las_anuladas(
    session: AsyncSession, duena: UsuarioPrueba, usuario_real: CrearUsuario
) -> None:
    coach = await usuario_real("coach")
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id, measured_on=FECHA - timedelta(days=2), weight_g=60_000)
    await make_metric(session, miembro.id, measured_on=FECHA, weight_g=62_500, actor=coach.id)
    await make_metric(session, miembro.id, measured_on=FECHA - timedelta(days=1), voided=True)

    pagina = await _revelar(session, duena.id, miembro.id)

    assert pagina.total == 2
    assert [m.measured_on for m in pagina.items] == [FECHA, FECHA - timedelta(days=2)]
    primera, segunda = pagina.items
    assert (primera.weight_g, primera.height_cm, primera.body_fat_pct) == (62_500, 165, 22)
    assert isinstance(primera.notes, str) and segunda.weight_g == 60_000
    assert primera.recorded_by == coach.id


async def test_deja_una_fila_decrypt_con_count_y_una_reveal_por_peticion_sin_valores(
    session: AsyncSession, duena: UsuarioPrueba
) -> None:
    miembro = await socio(session, consentido=True)
    for dia in range(3):
        await make_metric(session, miembro.id, measured_on=FECHA - timedelta(days=dia))
    antes = len(await _ops(session, "decrypt"))

    await _revelar(session, duena.id, miembro.id)

    nuevas = (await _ops(session, "decrypt"))[antes:]
    assert len(nuevas) == 1
    (fila,) = nuevas
    assert (fila["count"], fila["purpose"], fila["record_id"], fila["user_id"]) == (
        12,
        "reveal",
        None,
        duena.id,
    )
    (auditoria,) = await _reveals(session, miembro.id)
    assert auditoria["user_id"] == duena.id and auditoria["record_id"] == miembro.id
    assert auditoria["before"] is None
    assert auditoria["after"] == {
        "count": 3,
        "fields": ["weight_g", "height_cm", "body_fat_pct", "notes"],
        "ip": IP,
    }
    # Solo los valores de datos: las marcas de tiempo y los UUID traen dígitos al azar (por ejemplo
    # microsegundos «165647») que harían fallar la búsqueda de «165» sin que haya fuga.
    volcado = " ".join(
        str(valor)
        for registro in (auditoria, fila)
        for valor in registro.values()
        if not isinstance(valor, (datetime, UUID))
    )
    for claro in ("62500", "165", "Primera", "apx1."):
        assert claro not in volcado, claro


async def test_los_campos_vacios_no_se_descifran_ni_se_listan(
    session: AsyncSession, duena: UsuarioPrueba
) -> None:
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id, height_cm=None, body_fat_pct=None, notes=None)
    antes = len(await _ops(session, "decrypt"))

    pagina = await _revelar(session, duena.id, miembro.id)

    assert (pagina.items[0].height_cm, pagina.items[0].notes) == (None, None)
    (fila,) = (await _ops(session, "decrypt"))[antes:]
    assert fila["count"] == 1
    (auditoria,) = await _reveals(session, miembro.id)
    assert auditoria["after"]["fields"] == ["weight_g"]


async def test_una_pagina_vacia_audita_con_cero_y_no_descifra(
    session: AsyncSession, duena: UsuarioPrueba
) -> None:
    miembro = await socio(session, consentido=True)
    antes = len(await _ops(session, "decrypt"))

    pagina = await _revelar(session, duena.id, miembro.id)

    assert (pagina.items, pagina.total) == ([], 0)
    assert len(await _ops(session, "decrypt")) == antes
    (auditoria,) = await _reveals(session, miembro.id)
    assert auditoria["after"] == {"count": 0, "fields": [], "ip": IP}


async def test_el_offset_pasado_del_final_tambien_audita_con_cero(
    session: AsyncSession, duena: UsuarioPrueba
) -> None:
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id)

    pagina = await _revelar(session, duena.id, miembro.id, offset=10)

    assert pagina.items == [] and pagina.total == 1
    (auditoria,) = await _reveals(session, miembro.id)
    assert auditoria["after"]["count"] == 0


async def test_el_tope_de_la_pagina_es_50(session: AsyncSession, duena: UsuarioPrueba) -> None:
    miembro = await socio(session, consentido=True)
    ok = await _revelar(session, duena.id, miembro.id, limit=50)
    assert ok.limit == 50
    with pytest.raises(MetricValidationError) as exc:
        await _revelar(session, duena.id, miembro.id, limit=51)
    assert exc.value.field == "limit" and exc.value.status == 422
    assert len(await _reveals(session, miembro.id)) == 1  # solo la del 50


async def test_con_el_custodio_sellado_sube_crypto_unavailable_sin_fila_reveal(
    session: AsyncSession, duena: UsuarioPrueba
) -> None:
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id)
    configure_keyring(None)

    with pytest.raises(CryptoUnavailable):
        await _revelar(session, duena.id, miembro.id)

    assert await _reveals(session, miembro.id) == []


async def test_lo_revelado_no_llega_a_los_registros(
    session: AsyncSession, duena: UsuarioPrueba, caplog: pytest.LogCaptureFixture
) -> None:
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id)
    with caplog.at_level(logging.DEBUG):
        await _revelar(session, duena.id, miembro.id)
    texto = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for claro in ("62500", "Primera medición", "apx1."):
        assert claro not in texto, claro


async def test_la_medida_de_otro_socio_no_sale(session: AsyncSession, duena: UsuarioPrueba) -> None:
    mia = await socio(session, consentido=True)
    ajena = await socio(session, consentido=True)
    await make_metric(session, ajena.id, weight_g=99_999)
    await alta(session, duena.id, mia.id, weight_g=70_000, measured_on=date(2026, 10, 19))

    pagina = await _revelar(session, duena.id, mia.id)

    assert [m.weight_g for m in pagina.items] == [70_000]
