"""`members.service.update_own` y `get_own` con PostgreSQL real (S10-D1, US-192; M-2, M-3, M-9).

- `update_own` con cada campo prohibido forzado (`model_construct` salta el `extra="forbid"`):
  `MemberFieldForbidden` sin `UPDATE` y sin cambios.
- Cambiar teléfono, correo o contacto recifra (nonce nuevo), reindexa y emite `MemberUpdated`;
  sin cambio efectivo no hay `UPDATE`, auditoría ni evento; no relee la ficha (ninguna fila
  `decrypt` con propósito `reveal`).
- Un teléfono ya usado por otro socio se acepta (CA4); uno con menos de 7 dígitos, 422.
- `get_own`: documento enmascarado (el completo no aparece en la salida), los otros cuatro en
  claro, una fila `reveal` con `fields` e `ip` y sin valores, y NINGUNA fila `decrypt` con
  propósito `reveal` de `member.document` (M-3).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import bus
from app.modules.members import service
from app.modules.members.exceptions import (
    MemberFieldForbidden,
    MemberIsDeactivated,
    MemberNotFound,
    MemberValidationError,
)
from app.modules.members.schemas import OwnPatch
from tests.conftest import CapturarEventos, ContadorDeConsultas, CrearUsuario, UsuarioPrueba
from tests.factories.members import KNOWN, make_member, unique_document
from tests.members._apoyo import auditoria_del_socio, descifrar, fila_socio, operaciones, peticion

TELEFONO_NUEVO = "+57 310 555 0000"
IP = "203.0.113.9"

PROHIBIDOS: list[tuple[str, object]] = [
    ("data_consent", True),
    ("document", "9998887776"),
    ("document_type", "CE"),
    ("birth_date", "2000-01-01"),
    ("first_name", "Otra"),
    ("last_name", "Persona"),
    ("sex", "x"),
]


@pytest.fixture
async def usuario(
    usuario_real: CrearUsuario, session: AsyncSession, bus_listo: object
) -> tuple[UsuarioPrueba, UUID]:
    socio = await make_member(session)
    return await usuario_real("member", member_id=socio.id), socio.id


def _updates_de_members(contador: ContadorDeConsultas) -> list[str]:
    return [s for s in contador.sentencias if s.lstrip().upper().startswith("UPDATE MEMBERS.")]


async def _editar(
    session: AsyncSession, quien: UsuarioPrueba, member_id: UUID, **campos: Any
) -> None:
    with peticion(session, quien.id):
        await service.update_own(session, member_id, OwnPatch.model_validate(campos), by=quien.id)
        await session.commit()


@pytest.mark.parametrize(("campo", "valor"), PROHIBIDOS)
async def test_un_campo_prohibido_forzado_se_rechaza_sin_update(
    campo: str,
    valor: object,
    session: AsyncSession,
    usuario: tuple[UsuarioPrueba, UUID],
    contador_de_consultas: ContadorDeConsultas,
    bus_listo: object,
) -> None:
    quien, member_id = usuario
    antes = await fila_socio(session, member_id)
    forzado = OwnPatch.model_construct(
        _fields_set={"phone", campo}, phone=TELEFONO_NUEVO, **{campo: valor}
    )
    with contador_de_consultas.midiendo(), pytest.raises(MemberFieldForbidden) as error:
        with peticion(session, quien.id):
            await service.update_own(session, member_id, forzado, by=quien.id)
    assert error.value.field == campo
    assert _updates_de_members(contador_de_consultas) == []
    await session.rollback()
    assert await fila_socio(session, member_id) == antes


async def test_cambiar_el_telefono_recifra_reindexa_y_emite_el_evento(
    session: AsyncSession,
    usuario: tuple[UsuarioPrueba, UUID],
    capturar_eventos: CapturarEventos,
    bus_listo: object,
) -> None:
    quien, member_id = usuario
    recibidos = capturar_eventos(service.MemberUpdated)
    antes = await fila_socio(session, member_id)
    await _editar(session, quien, member_id, phone=TELEFONO_NUEVO)
    despues = await fila_socio(session, member_id)
    assert despues["phone"] != antes["phone"]
    assert despues["phone"].split(".")[3] != antes["phone"].split(".")[3]
    assert despues["phone_idx"] == bus.blind_index("member.phone", "3105550000")
    assert descifrar(despues["phone"], member_id) == TELEFONO_NUEVO
    for columna in ("document", "email", "first_name", "birth_date", "data_consent_at"):
        assert despues[columna] == antes[columna], columna
    assert await service.search_ids(session, "3105550000") == {member_id}
    assert [e.changed_fields for e in recibidos] == [("phone",)]


async def test_cambiar_correo_y_contacto_recifra_y_reindexa_el_correo(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    antes = await fila_socio(session, member_id)
    await _editar(
        session,
        quien,
        member_id,
        email="Nuevo.Correo@Dominio.co",
        emergency_contact={"name": "Pedro", "phone": "3105550111", "relationship": "hermano"},
    )
    despues = await fila_socio(session, member_id)
    assert despues["email_idx"] == bus.blind_index("member.email", "nuevo.correo@dominio.co")
    assert despues["email"] != antes["email"] and despues["emergency_contact"].startswith("apx1.")
    assert despues["emergency_contact"] != antes["emergency_contact"]


async def test_la_auditoria_registra_el_cambio_sin_el_valor_en_claro(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    await _editar(session, quien, member_id, phone=TELEFONO_NUEVO)
    filas = [f for f in await auditoria_del_socio(session, member_id) if f["action"] == "update"]
    assert len(filas) == 1
    # Solo los valores de datos: la fila trae marcas de tiempo y UUID que pueden coincidir.
    volcado = str({"before": filas[0]["before"], "after": filas[0]["after"]})
    assert TELEFONO_NUEVO not in volcado and "5550000" not in volcado


async def test_sin_cambio_efectivo_no_escribe_ni_audita_ni_emite(
    session: AsyncSession,
    usuario: tuple[UsuarioPrueba, UUID],
    capturar_eventos: CapturarEventos,
    contador_de_consultas: ContadorDeConsultas,
    bus_listo: object,
) -> None:
    quien, member_id = usuario
    recibidos = capturar_eventos(service.MemberUpdated)
    antes = len(await auditoria_del_socio(session, member_id))
    with contador_de_consultas.midiendo():
        await _editar(session, quien, member_id, phone=KNOWN["phone"])
    assert _updates_de_members(contador_de_consultas) == []
    assert len(await auditoria_del_socio(session, member_id)) == antes
    assert recibidos == []


async def test_no_relee_la_ficha_ni_descifra_el_documento(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    """M-9: ninguna fila `decrypt` con `reveal`, y el documento no se descifra para actualizar."""
    quien, member_id = usuario
    await _editar(session, quien, member_id, phone=TELEFONO_NUEVO)
    filas = await operaciones(session, record_id=member_id, verb="decrypt")
    assert [f for f in filas if f["purpose"] == "reveal"] == []
    assert [f for f in filas if f["data_class"] == "member.document"] == []
    assert await auditoria_del_socio(session, member_id, "reveal") == []


async def test_un_telefono_de_otro_socio_se_acepta(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    await make_member(session, document=unique_document(), phone=TELEFONO_NUEVO, email=None)
    await _editar(session, quien, member_id, phone=TELEFONO_NUEVO)
    fila = await fila_socio(session, member_id)
    assert fila["phone_idx"] == bus.blind_index("member.phone", "3105550000")


async def test_un_telefono_con_menos_de_siete_digitos_da_422(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    with pytest.raises(MemberValidationError) as error, peticion(session, quien.id):
        await service.update_own(
            session, member_id, OwnPatch.model_validate({"phone": "12345"}), by=quien.id
        )
    assert error.value.field == "phone"
    await session.rollback()


async def test_inexistente_y_dado_de_baja(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    datos = OwnPatch.model_validate({"phone": TELEFONO_NUEVO})
    with pytest.raises(MemberNotFound), peticion(session, quien.id):
        await service.update_own(session, UUID(int=7), datos, by=quien.id)
    await session.rollback()
    await session.execute(
        text("UPDATE members.members SET deleted_at = now(), status = 'inactive' WHERE id = :i"),
        {"i": member_id},
    )
    await session.commit()
    with pytest.raises(MemberIsDeactivated), peticion(session, quien.id):
        await service.update_own(session, member_id, datos, by=quien.id)
    await session.rollback()


# get_own ---------------------------------------------------------------------------------------


async def test_get_own_enmascara_el_documento_y_da_en_claro_los_otros_cuatro(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    with peticion(session, quien.id):
        perfil = await service.get_own(session, member_id, by=quien.id, ip=IP)
        await session.commit()
    assert perfil.document is not None and KNOWN["document"] not in perfil.document
    assert perfil.document.endswith("2046") and "•" in perfil.document
    assert KNOWN["document"] not in perfil.model_dump_json()
    assert perfil.phone == KNOWN["phone"] and perfil.email == KNOWN["email"]
    assert perfil.birth_date == KNOWN["birth_date"]
    assert perfil.emergency_contact is not None and perfil.emergency_contact.name == "Rosa"
    assert (perfil.first_name, perfil.document_type) == ("Lucía", "CC")


async def test_get_own_deja_una_fila_reveal_con_los_campos_sin_valores(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    with peticion(session, quien.id):
        await service.get_own(session, member_id, by=quien.id, ip=IP)
        await session.commit()
    filas = await auditoria_del_socio(session, member_id, "reveal")
    assert len(filas) == 1
    assert filas[0]["after"] == {
        "fields": ["birth_date", "email", "emergency_contact", "phone"],
        "ip": IP,
    }
    assert filas[0]["table_name"] == "members.members"
    datos = str({"before": filas[0]["before"], "after": filas[0]["after"]})
    assert KNOWN["document"] not in datos and "Rosa" not in datos


async def test_get_own_no_descifra_el_documento_para_reveal(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    """M-3: el documento solo se descifra en memoria para enmascarar (`mask`), nunca `reveal`."""
    quien, member_id = usuario
    with peticion(session, quien.id):
        await service.get_own(session, member_id, by=quien.id, ip=IP)
        await session.commit()
    filas = await operaciones(session, record_id=member_id, verb="decrypt")
    documento = [f for f in filas if f["data_class"] == "member.document"]
    assert [f["purpose"] for f in documento] == ["mask"]
    revelados = sorted(f["data_class"] for f in filas if f["purpose"] == "reveal")
    assert revelados == [
        "member.birth_date",
        "member.email",
        "member.emergency_contact",
        "member.phone",
    ]


async def test_get_own_con_campos_vacios_no_los_lista_ni_descifra(
    session: AsyncSession, usuario_real: CrearUsuario, bus_listo: object
) -> None:
    socio = await make_member(
        session,
        document=unique_document(),
        phone=None,
        email=None,
        emergency_contact=None,
        birth_date=None,
    )
    quien = await usuario_real("member", member_id=socio.id)
    with peticion(session, quien.id):
        perfil = await service.get_own(session, socio.id, by=quien.id, ip=IP)
        await session.commit()
    vacios = (perfil.phone, perfil.email, perfil.birth_date, perfil.emergency_contact)
    assert vacios == (None, None, None, None)
    fila = (await auditoria_del_socio(session, socio.id, "reveal"))[0]
    assert fila["after"] == {"fields": [], "ip": IP}


async def test_get_own_de_un_socio_inexistente_o_dado_de_baja(
    session: AsyncSession, usuario: tuple[UsuarioPrueba, UUID], bus_listo: object
) -> None:
    quien, member_id = usuario
    with pytest.raises(MemberNotFound), peticion(session, quien.id):
        await service.get_own(session, UUID(int=9), by=quien.id, ip=IP)
    await session.rollback()
    await session.execute(
        text("UPDATE members.members SET deleted_at = now(), status = 'inactive' WHERE id = :i"),
        {"i": member_id},
    )
    await session.commit()
    with pytest.raises(MemberNotFound), peticion(session, quien.id):
        await service.get_own(session, member_id, by=quien.id, ip=IP)
    await session.rollback()
