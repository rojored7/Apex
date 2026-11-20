"""`payments.service.receipt_pdf_for_member` con PostgreSQL real (S10-B2, US-188; S10-D13, S10-D30;
M-4). Rojo B2.

Hoy es 2026-10-21 (`reloj`). Un socio con un pago vigente y otro anulado, y un segundo socio:
- propio vigente: el PDF y exactamente UNA fila `download` con el usuario del socio;
- ajeno: `PaymentNotFound` y cero filas de auditoría;
- anulado propio: `PaymentNotFound` (404 `payment_not_found`) ANTES de rendir y de auditar, así
  que el motivo interno nunca sale en un PDF ni deja fila;
- inexistente: `PaymentNotFound` y cero filas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.context import actor_scope
from app.core.crypto.keyring import Keyring
from app.modules.payments import service
from app.modules.payments.exceptions import PaymentNotFound
from tests.factories.members import make_member, unique_document
from tests.factories.memberships import make_membership
from tests.factories.payments import make_payment
from tests.factories.plans import make_plan
from tests.factories.users import make_user

PAGADO = datetime(2026, 10, 10, 15, tzinfo=UTC)
MOTIVO = "Motivo interno que el socio no debe ver"


@dataclass(frozen=True)
class Datos:
    socio: UUID
    usuario_socio: UUID
    vigente: UUID
    anulado: UUID
    ajeno: UUID


@pytest.fixture
async def datos(session: AsyncSession, bus_listo: Keyring, reloj: FrozenClock) -> Datos:
    plan = await make_plan(session, name="Mensual")
    socio = await make_member(session, document=unique_document(), phone=None, email=None)
    otro = await make_member(session, document=unique_document(), phone=None, email=None)
    cuenta = await make_user(session, role="member", member_id=socio.id)
    m1 = await make_membership(
        session, socio, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 30)
    )
    m2 = await make_membership(
        session, otro, plan, status="active", start=date(2026, 10, 1), end=date(2026, 10, 30)
    )
    vigente = await make_payment(session, m1, amount=60_000, reference="EF-001", paid_at=PAGADO)
    anulado = await make_payment(
        session, m1, amount=40_000, voided=True, void_reason=MOTIVO, paid_at=PAGADO
    )
    ajeno = await make_payment(session, m2, amount=70_000, paid_at=PAGADO)
    return Datos(socio.id, cuenta.id, vigente.id, anulado.id, ajeno.id)


def texto(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf), strict=True).pages)


async def pedir(session: AsyncSession, d: Datos, payment_id: UUID) -> bytes:
    with actor_scope(d.usuario_socio):
        salida = await service.receipt_pdf_for_member(session, payment_id, d.socio, d.usuario_socio)
        await session.commit()
    return salida


async def descargas(session: AsyncSession) -> list[dict[str, Any]]:
    filas = await session.execute(
        text(
            "SELECT record_id, subject_member_id, user_id, after FROM audit.audit_log "
            "WHERE action = 'download' ORDER BY seq"
        )
    )
    return [dict(f) for f in filas.mappings().all()]


async def test_el_recibo_propio_sale_en_pdf_y_deja_una_fila_download(
    session: AsyncSession, datos: Datos
) -> None:
    pdf = await pedir(session, datos, datos.vigente)
    cuerpo = texto(pdf)
    assert pdf.startswith(b"%PDF-")
    assert "$ 60.000" in cuerpo and "EF-001" in cuerpo and "ANULADO" not in cuerpo
    filas = await descargas(session)
    assert len(filas) == 1
    assert filas[0]["record_id"] == datos.vigente
    assert filas[0]["user_id"] == datos.usuario_socio
    assert filas[0]["subject_member_id"] == datos.socio


async def test_dos_descargas_dejan_dos_filas(session: AsyncSession, datos: Datos) -> None:
    await pedir(session, datos, datos.vigente)
    await pedir(session, datos, datos.vigente)
    assert len(await descargas(session)) == 2


async def test_el_recibo_de_un_pago_ajeno_da_404_y_cero_filas(
    session: AsyncSession, datos: Datos
) -> None:
    with pytest.raises(PaymentNotFound):
        await pedir(session, datos, datos.ajeno)
    assert await descargas(session) == []


async def test_el_recibo_de_un_anulado_propio_da_404_y_cero_filas(
    session: AsyncSession, datos: Datos
) -> None:
    with pytest.raises(PaymentNotFound):
        await pedir(session, datos, datos.anulado)
    assert await descargas(session) == []


async def test_un_pago_inexistente_da_404_y_cero_filas(session: AsyncSession, datos: Datos) -> None:
    with pytest.raises(PaymentNotFound):
        await pedir(session, datos, uuid4())
    assert await descargas(session) == []


async def test_ajeno_anulado_e_inexistente_dan_el_mismo_error(
    session: AsyncSession, datos: Datos
) -> None:
    vistos = set()
    for pago in (datos.ajeno, datos.anulado, uuid4()):
        with pytest.raises(PaymentNotFound) as info:
            await pedir(session, datos, pago)
        vistos.add((type(info.value), str(info.value), info.value.args))
    assert len(vistos) == 1
