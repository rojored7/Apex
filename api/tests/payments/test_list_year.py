"""`payments.service.list_own` con PostgreSQL real (S10-B2, US-188; S10-D13, S10-D30). Rojo B2.

Hoy es 2026-10-21 (`reloj`). Los pagos del socio, de todas las membresías, `paid_at DESC, id DESC`,
con el anulado marcado y SIN motivo; el filtro `year` es el año civil de Bogotá (el límite cae a
las 05:00 UTC); nunca ve los de otro socio; página `{items, total, limit, offset}`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.crypto.keyring import Keyring
from app.core.pagination import PageParams
from app.modules.payments import service
from app.modules.payments.schemas import OwnPaymentRow
from tests.factories.members import make_member, unique_document
from tests.factories.memberships import make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan


@dataclass(frozen=True)
class Datos:
    socio: UUID
    otro: UUID
    ids: dict[str, UUID]


@pytest.fixture
async def datos(session: AsyncSession, bus_listo: Keyring, reloj: FrozenClock) -> Datos:
    plan = await make_plan(session, name="Mensual")
    otro_plan = await make_plan(session, name="Trimestral")
    socio = await make_member(session, document=unique_document(), phone=None, email=None)
    otro = await make_member(session, document=unique_document(), phone=None, email=None)
    m1 = await make_membership(
        session, socio, plan, status="expired", start=date(2025, 11, 1), end=date(2025, 11, 30)
    )
    m2 = await make_membership(
        session, socio, otro_plan, status="active", start=date(2026, 10, 1), end=date(2026, 12, 31)
    )
    m3 = await make_membership(
        session, otro, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 30)
    )
    # 2026-01-01T03:00Z sigue siendo 2025-12-31 en Bogotá; las 05:00Z, el primero de 2026.
    fin_2025 = await make_payment(
        session, m1, amount=1_000, paid_at=datetime(2026, 1, 1, 3, tzinfo=UTC)
    )
    ini_2026 = await make_payment(
        session, m2, amount=2_000, paid_at=datetime(2026, 1, 1, 5, tzinfo=UTC)
    )
    anulado = await make_payment(
        session,
        m2,
        amount=3_000,
        paid_at=datetime(2026, 9, 1, tzinfo=UTC),
        voided=True,
        void_reason="Motivo interno",
    )
    reciente = await make_payment(
        session, m2, amount=4_000, paid_at=datetime(2026, 10, 10, tzinfo=UTC), reference="EF-9"
    )
    de_otro = await make_payment(session, m3, amount=9_999)
    ids = {
        "fin_2025": fin_2025.id,
        "ini_2026": ini_2026.id,
        "anulado": anulado.id,
        "reciente": reciente.id,
        "de_otro": de_otro.id,
    }
    return Datos(socio.id, otro.id, ids)


async def test_lista_los_pagos_del_socio_de_mas_nuevo_a_mas_viejo_con_el_anulado_marcado(
    session: AsyncSession, datos: Datos
) -> None:
    pagina = await service.list_own(session, datos.socio, None, PageParams())
    assert [f.id for f in pagina.items] == [
        datos.ids["reciente"],
        datos.ids["anulado"],
        datos.ids["ini_2026"],
        datos.ids["fin_2025"],
    ]
    assert (pagina.total, pagina.limit, pagina.offset) == (4, 25, 0)
    fila = {f.id: f for f in pagina.items}
    assert fila[datos.ids["anulado"]].voided is True
    assert fila[datos.ids["reciente"]].voided is False
    assert fila[datos.ids["reciente"]].reference == "EF-9"
    assert fila[datos.ids["reciente"]].plan_name == "Trimestral"
    assert fila[datos.ids["fin_2025"]].plan_name == "Mensual"


async def test_la_fila_no_lleva_motivo_ni_quien_registro(
    session: AsyncSession, datos: Datos
) -> None:
    assert set(OwnPaymentRow.model_fields) == {
        "id",
        "paid_at",
        "amount_cop",
        "method",
        "reference",
        "voided",
        "plan_name",
    }
    pagina = await service.list_own(session, datos.socio, None, PageParams())
    assert "Motivo interno" not in pagina.model_dump_json()


async def test_year_es_el_ano_civil_de_bogota(session: AsyncSession, datos: Datos) -> None:
    de_2026 = await service.list_own(session, datos.socio, 2026, PageParams())
    assert {f.id for f in de_2026.items} == {
        datos.ids["reciente"],
        datos.ids["anulado"],
        datos.ids["ini_2026"],
    }
    assert de_2026.total == 3
    de_2025 = await service.list_own(session, datos.socio, 2025, PageParams())
    assert [f.id for f in de_2025.items] == [datos.ids["fin_2025"]]
    assert (await service.list_own(session, datos.socio, 2024, PageParams())).items == []


async def test_nunca_trae_pagos_de_otro_socio(session: AsyncSession, datos: Datos) -> None:
    del_otro = await service.list_own(session, datos.otro, None, PageParams())
    assert [f.id for f in del_otro.items] == [datos.ids["de_otro"]]
    propios = await service.list_own(session, datos.socio, None, PageParams())
    assert datos.ids["de_otro"] not in {f.id for f in propios.items}


async def test_pagina_con_limit_y_offset(session: AsyncSession, datos: Datos) -> None:
    pagina = await service.list_own(session, datos.socio, None, PageParams(limit=2, offset=1))
    assert [f.id for f in pagina.items] == [datos.ids["anulado"], datos.ids["ini_2026"]]
    assert (pagina.total, pagina.limit, pagina.offset) == (4, 2, 1)


async def test_un_socio_sin_pagos_da_pagina_vacia(session: AsyncSession, datos: Datos) -> None:
    vacio = await make_member(session, document=unique_document(), phone=None, email=None)
    pagina = await service.list_own(session, vacio.id, None, PageParams())
    assert pagina.items == [] and pagina.total == 0
