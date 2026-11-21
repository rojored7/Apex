"""Reglas y plantillas por disparador, con PostgreSQL real (S10-D5, US-195 CA1; S10-D41). # Rojo D5

- `create_rule` / `update_rule` validan la plantilla contra el disparador RESULTANTE: una regla de
  vencimiento no admite `{movimiento}` ni `{marca}`; una de récord no admite `{plan}`, `{vence}`
  ni `{dias}`. 422 con `field = "template_id"`.
- `update_template` rechaza (422, `field = "body"` o `"subject"`) un texto con una variable que no
  vale para ALGUNA regla (activa o no) que usa la plantilla; sin reglas rige la unión.
- Una regla de récord se crea con canal `push` y desfase 0; con otro canal u otro desfase es 422.
- Por HTTP: 201 con el contrato intacto y 422 con el `field` del primer defecto.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.modules.notifications import service
from app.modules.notifications.exceptions import RuleValidationError, TemplateError
from app.modules.notifications.schemas import RulePatch, TemplatePatch
from tests.conftest import Cabeceras, CrearUsuario, UsuarioPrueba
from tests.factories.notifications import make_rule, make_template
from tests.notifications._apoyo import (
    REGLAS,
    T_PLANTILLAS,
    T_REGLAS,
    cuerpo_regla,
    en_peticion,
    fila,
    plantilla_in,
    regla_in,
)

CUERPO_VENCE = "Hola {nombre}, tu plan {plan} vence el {vence} (en {dias} días)."
CUERPO_RECORD = "¡{nombre}! Nuevo récord en {movimiento}: {marca}"
REGLA_RECORD: dict[str, Any] = {
    "name": "Récord nuevo",
    "trigger": "personal_record_set",
    "offset_days": 0,
    "channel": "push",
}


@pytest.fixture
async def admin(usuario_real: CrearUsuario, reloj: FrozenClock) -> UsuarioPrueba:
    return await usuario_real("admin")


# create_rule ------------------------------------------------------------------------------------


async def test_una_regla_de_record_con_su_plantilla_se_crea_con_push_y_desfase_cero(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    entrada = regla_in(plantilla.id, **REGLA_RECORD)
    salida = await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert (salida.trigger, salida.offset_days, salida.channel) == (
        "personal_record_set",
        0,
        "push",
    )
    assert (await fila(session, T_REGLAS, salida.id))["channel"] == "push"


async def test_una_regla_de_vencimiento_admite_el_canal_push(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session)
    entrada = regla_in(plantilla.id, channel="push")
    salida = await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert salida.channel == "push"


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"channel": "email"}, "channel"),
        ({"channel": "whatsapp_link"}, "channel"),
        ({"offset_days": -1}, "offset_days"),
        ({"offset_days": 2}, "offset_days"),
    ],
)
async def test_una_regla_de_record_con_otro_canal_o_desfase_es_422(
    session: AsyncSession, admin: UsuarioPrueba, cambios: dict[str, Any], campo: str
) -> None:
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    entrada = regla_in(plantilla.id, **{**REGLA_RECORD, **cambios})
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert capturado.value.field == campo


async def test_una_regla_de_record_con_plantilla_de_vencimiento_es_422_en_template_id(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, body=CUERPO_VENCE)
    entrada = regla_in(plantilla.id, **REGLA_RECORD)
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert (capturado.value.field, capturado.value.status) == ("template_id", 422)


@pytest.mark.parametrize(
    ("disparador", "desfase"), [("membership_expiring", -3), ("membership_expired", 7)]
)
async def test_una_regla_de_vencimiento_con_plantilla_de_record_es_422_en_template_id(
    session: AsyncSession, admin: UsuarioPrueba, disparador: str, desfase: int
) -> None:
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    entrada = regla_in(plantilla.id, trigger=disparador, offset_days=desfase)
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert capturado.value.field == "template_id"


async def test_el_asunto_tambien_cuenta_para_el_cruce_de_la_plantilla(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, subject="Récord de {nombre} en {movimiento}")
    entrada = regla_in(plantilla.id)
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.create_rule(session, entrada))
    assert capturado.value.field == "template_id"


# update_rule ------------------------------------------------------------------------------------


async def test_cambiar_la_regla_a_record_con_la_plantilla_vieja_es_422(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)  # vencimiento, plantilla con {plan}
    parche = RulePatch(trigger="personal_record_set", offset_days=0, channel="push")
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.update_rule(session, regla.id, parche))
    assert capturado.value.field == "template_id"
    assert (await fila(session, T_REGLAS, regla.id))["trigger"] == "membership_expiring"


async def test_cambiar_a_record_con_plantilla_de_record_en_el_mismo_parche_es_valido(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)
    nueva = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    parche = RulePatch(
        trigger="personal_record_set", offset_days=0, channel="push", template_id=nueva.id
    )
    salida = await en_peticion(
        session, admin.id, lambda: service.update_rule(session, regla.id, parche)
    )
    assert (salida.trigger, salida.channel, salida.template_id) == (
        "personal_record_set",
        "push",
        nueva.id,
    )


async def test_cambiar_la_plantilla_de_una_regla_a_una_incompatible_es_422(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)
    otra = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    parche = RulePatch(template_id=otra.id)
    with pytest.raises(RuleValidationError) as capturado:
        await en_peticion(session, admin.id, lambda: service.update_rule(session, regla.id, parche))
    assert capturado.value.field == "template_id"
    assert (await fila(session, T_REGLAS, regla.id))["template_id"] == regla.template_id


async def test_un_parche_que_no_toca_disparador_ni_plantilla_se_aplica(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)
    parche = RulePatch(name="Otro")
    salida = await en_peticion(
        session, admin.id, lambda: service.update_rule(session, regla.id, parche)
    )
    assert salida.name == "Otro"


# update_template --------------------------------------------------------------------------------


async def test_editar_una_plantilla_de_vencimiento_con_variable_de_record_es_422_en_body(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)
    parche = TemplatePatch(body="Hola {nombre}: {marca}")
    with pytest.raises(TemplateError) as capturado:
        await en_peticion(
            session,
            admin.id,
            lambda: service.update_template(session, regla.template_id, parche),
        )
    assert (capturado.value.field, capturado.value.status) == ("body", 422)
    assert (await fila(session, T_PLANTILLAS, regla.template_id))["body"] != parche.body


async def test_editar_el_asunto_se_valida_con_field_subject(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session)
    parche = TemplatePatch(subject="{movimiento}")
    with pytest.raises(TemplateError) as capturado:
        await en_peticion(
            session,
            admin.id,
            lambda: service.update_template(session, regla.template_id, parche),
        )
    assert capturado.value.field == "subject"


async def test_editar_una_plantilla_de_record_con_variable_de_vencimiento_es_422(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    await make_rule(session, plantilla, **REGLA_RECORD)
    parche = TemplatePatch(body="{nombre} vence el {vence}")
    with pytest.raises(TemplateError) as capturado:
        await en_peticion(
            session, admin.id, lambda: service.update_template(session, plantilla.id, parche)
        )
    assert capturado.value.field == "body"


async def test_una_regla_inactiva_tambien_protege_a_su_plantilla(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    regla = await make_rule(session, is_active=False)
    parche = TemplatePatch(body="{marca}")
    with pytest.raises(TemplateError):
        await en_peticion(
            session,
            admin.id,
            lambda: service.update_template(session, regla.template_id, parche),
        )


@pytest.mark.parametrize("cuerpo", ["{plan}", "{marca}"])
async def test_si_dos_disparadores_usan_la_plantilla_solo_valen_las_variables_comunes(
    session: AsyncSession, admin: UsuarioPrueba, cuerpo: str
) -> None:
    plantilla = await make_template(session, name="Mixta", body="Hola {nombre}")
    await make_rule(session, plantilla)
    await make_rule(session, plantilla, **REGLA_RECORD)
    with pytest.raises(TemplateError):
        await en_peticion(
            session,
            admin.id,
            lambda: service.update_template(session, plantilla.id, TemplatePatch(body=cuerpo)),
        )


async def test_si_dos_disparadores_usan_la_plantilla_una_comun_si_se_acepta(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, name="Mixta", body="Hola {nombre}")
    await make_rule(session, plantilla)
    await make_rule(session, plantilla, **REGLA_RECORD)
    parche = TemplatePatch(body="Hola {nombre}!")
    salida = await en_peticion(
        session, admin.id, lambda: service.update_template(session, plantilla.id, parche)
    )
    assert salida.body == "Hola {nombre}!"


async def test_una_plantilla_sin_reglas_admite_cualquier_variable_de_la_union(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    plantilla = await make_template(session, name="Suelta")
    parche = TemplatePatch(body="{nombre} {plan} {movimiento} {marca}")
    salida = await en_peticion(
        session, admin.id, lambda: service.update_template(session, plantilla.id, parche)
    )
    assert "{marca}" in salida.body


async def test_crear_una_plantilla_con_variables_de_record_es_valido(
    session: AsyncSession, admin: UsuarioPrueba
) -> None:
    entrada = plantilla_in(name="Récord nuevo", body=CUERPO_RECORD)
    salida = await en_peticion(session, admin.id, lambda: service.create_template(session, entrada))
    assert salida.body == CUERPO_RECORD


# HTTP -------------------------------------------------------------------------------------------


async def test_post_de_una_regla_de_record_da_201_y_el_filtro_la_encuentra(
    app_http: AsyncClient, usuario_real: CrearUsuario, cabeceras: Cabeceras, session: AsyncSession
) -> None:
    admin = await usuario_real("admin")
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    cuerpo = cuerpo_regla(plantilla.id, **REGLA_RECORD)
    r = await app_http.post(REGLAS, json=cuerpo, headers=cabeceras(admin))
    assert r.status_code == 201, r.text
    assert (r.json()["trigger"], r.json()["channel"]) == ("personal_record_set", "push")
    lista = await app_http.get(
        REGLAS,
        params={"trigger": "personal_record_set", "channel": "push"},
        headers=cabeceras(admin),
    )
    assert [x["id"] for x in lista.json()["items"]] == [r.json()["id"]]


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"channel": "email"}, "channel"),
        ({"offset_days": -2}, "offset_days"),
        ({"channel": "sms"}, "channel"),
    ],
)
async def test_post_de_una_regla_de_record_invalida_da_422_con_field(
    app_http: AsyncClient,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
    session: AsyncSession,
    cambios: dict[str, Any],
    campo: str,
) -> None:
    admin = await usuario_real("admin")
    plantilla = await make_template(session, name="Récord nuevo", body=CUERPO_RECORD)
    cuerpo = cuerpo_regla(plantilla.id, **{**REGLA_RECORD, **cambios})
    r = await app_http.post(REGLAS, json=cuerpo, headers=cabeceras(admin))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["field"] == campo


async def test_post_con_plantilla_incompatible_da_422_en_template_id(
    app_http: AsyncClient, usuario_real: CrearUsuario, cabeceras: Cabeceras, session: AsyncSession
) -> None:
    admin = await usuario_real("admin")
    plantilla = await make_template(session)  # variables de vencimiento
    r = await app_http.post(
        REGLAS, json=cuerpo_regla(plantilla.id, **REGLA_RECORD), headers=cabeceras(admin)
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["field"] == "template_id"


# Concurrencia (revisión de seguridad S10-D5, HIGH) ----------------------------------------------


async def test_crear_una_regla_espera_a_la_edicion_concurrente_de_su_plantilla(
    fabrica: async_sessionmaker[AsyncSession],
) -> None:
    """La edición toma `FOR UPDATE` de la plantilla y la alta de regla `FOR SHARE`: la segunda
    espera, ve el texto nuevo y se rechaza; sin el candado las dos validaciones se cruzaban."""
    from app.core.context import SYSTEM_USER_ID, actor_scope

    async with fabrica() as sesion:
        plantilla = await make_template(sesion, name="Récord nuevo", body="Hola {nombre}")
    entrada = regla_in(plantilla.id, **REGLA_RECORD)

    async with fabrica() as editora, fabrica() as creadora:
        with actor_scope(SYSTEM_USER_ID):
            await service.update_template(
                editora, plantilla.id, TemplatePatch(body="Vence el {vence}")
            )  # sin reglas todavía: pasa, y retiene el candado hasta confirmar

            async def crear() -> None:
                with actor_scope(SYSTEM_USER_ID):
                    await service.create_rule(creadora, entrada)

            tarea = asyncio.create_task(crear())
            await asyncio.sleep(0.5)
            assert not tarea.done()  # espera la confirmación de la edición
            await editora.commit()
            with pytest.raises(RuleValidationError) as capturado:
                await asyncio.wait_for(tarea, timeout=10)
    assert capturado.value.field == "template_id"
