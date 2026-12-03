"""Rojo K4 · comandos de custodia con filas ML-KEM (US-198; S10-D53; S10-C10).

`migrate_provider` mueve primero la `kem` (semilla envuelta con la KEK), luego las DEK clásicas y
al final re-encapsula cada DEK `apxk1` con la misma `kem` (material nuevo, `provider` nuevo, mismo
`wrap_key_id`). Un fallo a mitad deja envolturas mezcladas que SIGUEN siendo legibles y se
reanuda. `rewrap_all` y `trim` solo miran las envolturas de Transit: nunca llaman `parse_version`
sobre bytes `apxk1`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import envelope as envelope_mod
from app.core.crypto.envelope import Unwrapper
from app.core.crypto.errors import CryptoError
from app.core.crypto.migration import (
    KeyRowView,
    MigrationResult,
    migrate_provider,
    plan_provider_migration,
    verify_provider,
)
from app.core.crypto.models import CryptoKey
from app.core.crypto.rotation import (
    rewrap_all,
    trim_kek_checked,
    trim_ready_version,
)
from app.core.crypto.service import CUSTODY_JOB_KINDS
from tests.crypto._kem import crear_dek_kem, crear_kem
from tests.crypto._migracion import (
    ACTOR,
    KEK_REF,
    Entorno,
    ProveedorEspia,
    Sembrada,
    filas_de_llaves,
    jobs_de,
)

pytestmark = pytest.mark.usefixtures("reloj")

CLASES_KEM = ("prueba.dek_kem_a", "prueba.dek_kem_b")


def _vista(
    id_: int, purpose: str, clase: str, alg: str, provider: str = "local", version: int = 1
) -> KeyRowView:
    return KeyRowView(UUID(int=id_), purpose, clase, version, "active", provider, alg)


# Plan (puro) -----------------------------------------------------------------------------------


def test_el_plan_pone_la_kem_primero_y_las_apxk1_al_final() -> None:
    filas = [
        _vista(1, "encrypt", "a.clase", "ML-KEM-768"),
        _vista(2, "encrypt", "b.clase", "A256GCMKW"),
        _vista(3, "kem", "key.wrap", "A256GCMKW"),
        _vista(4, "index", "a.clase", "A256GCMKW"),
    ]

    plan = plan_provider_migration(filas, "local")

    assert plan == (UUID(int=3), UUID(int=4), UUID(int=2), UUID(int=1))


def test_el_plan_solo_toma_las_filas_del_origen_tambien_las_apxk1() -> None:
    filas = [
        _vista(1, "kem", "key.wrap", "transit-aes256-gcm96", "openbao"),
        _vista(2, "encrypt", "a.clase", "ML-KEM-768", "openbao"),
        _vista(3, "encrypt", "b.clase", "A256GCMKW", "local"),
    ]

    assert plan_provider_migration(filas, "openbao") == (UUID(int=1), UUID(int=2))


def test_la_custodia_incluye_la_re_envoltura_de_dek_en_los_jobs_que_impiden_rotar() -> None:
    """Rotar desde la pantalla con `rewrap_dek` abierto da 409 (S10-C10; la migración, en R1)."""
    assert set(CUSTODY_JOB_KINDS) >= {"migrate_provider", "rewrap", "rewrap_dek"}


# Entorno con kem ------------------------------------------------------------------------------


async def _con_kem(e: Entorno) -> tuple[UUID, dict[UUID, bytes]]:
    """Una `kem` local y dos DEK `apxk1` bajo ella; devuelve el id de la `kem` y las DEK."""
    deks: dict[UUID, bytes] = {}
    async with e.fabrica() as sesion:
        with actor_scope(SYSTEM_USER_ID):
            fila_kem, semilla = await crear_kem(sesion, e.local)
            for clase in CLASES_KEM:
                fila, dek = await crear_dek_kem(
                    sesion, fila_kem, semilla, data_class=clase, state="decrypt_only"
                )
                deks[fila.id] = dek
            await sesion.commit()
    return fila_kem.id, deks


async def _filas(e: Entorno) -> dict[UUID, CryptoKey]:
    return {f.id: f for f in await filas_de_llaves(e.fabrica)}


async def _abre_todo(e: Entorno, deks: dict[UUID, bytes], resolver: Any) -> None:
    """Cada fila `encrypt|index` abre con el `Unwrapper` y da su DEK (clásicas y `apxk1`)."""
    abridor = Unwrapper(resolver)
    async with e.fabrica() as sesion:
        for fila in (await sesion.scalars(select(CryptoKey))).all():
            if fila.id in deks:
                assert await abridor.open_row(fila, session=sesion) == deks[fila.id]


async def _migrar(e: Entorno, de: str = "local", a: str = "openbao", **cambios: Any) -> Any:
    resolver = cambios.pop("resolver", None) or e.resolver()
    with actor_scope(ACTOR):
        return await migrate_provider(
            e.fabrica, from_=de, to=a, resolver=resolver, actor=ACTOR, **cambios
        )


# migrate_provider -----------------------------------------------------------------------------


async def test_migra_la_kem_primero_y_reencapsula_las_dek_apxk1(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    antes = await _filas(e)
    wrapped = [f for f in antes.values() if f.purpose in ("encrypt", "index", "kem")]

    resultado = await _migrar(e)

    assert resultado == MigrationResult(total=len(wrapped), done=len(wrapped), skipped=0)
    despues = await _filas(e)
    assert {f.provider for f in despues.values() if f.id in {w.id for w in wrapped}} == {"openbao"}
    kem = despues[kem_id]
    assert (kem.wrap_algorithm, bytes(kem.wrapped_material).startswith(b"vault:v1:")) == (
        "transit-aes256-gcm96",
        True,
    )
    for id_ in deks:
        nueva, vieja = despues[id_], antes[id_]
        assert nueva.wrap_algorithm == "ML-KEM-768" and nueva.wrap_key_id == kem_id
        assert nueva.provider == "openbao"
        assert bytes(nueva.wrapped_material) != bytes(vieja.wrapped_material)
        assert bytes(nueva.wrapped_material).startswith(b"apxk1")
    await _abre_todo(e, deks | sembrada.deks, e.resolver_sin_local())
    (job,) = await jobs_de(e.fabrica, "migrate_provider")
    assert (job.status, job.total, job.done) == ("done", len(wrapped), len(wrapped))


async def test_la_kem_se_migra_antes_que_cualquier_dek(sembrada: Sembrada) -> None:
    """Con el proveedor destino caído desde el primer `wrap`, solo la `kem` estaba en el plan al
    frente: nada se movió y todo sigue legible."""
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    caido = ProveedorEspia(e.openbao, fallar_wrap_en=1)

    primera = await _migrar(e, resolver=e.resolver(openbao=caido))

    assert primera.failed_key_id == kem_id and primera.done == 0
    assert {f.provider for f in (await _filas(e)).values()} <= {"local"}
    await _abre_todo(e, deks | sembrada.deks, e.resolver())


async def test_un_fallo_a_mitad_deja_envolturas_mezcladas_legibles_y_se_reanuda(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    caido = ProveedorEspia(e.openbao, fallar_wrap_en=4)  # la `kem` + 2 clásicas hechas

    primera = await _migrar(e, resolver=e.resolver(openbao=caido))

    assert primera.failed_key_id is not None and primera.done == 3
    mezcla = {f.provider for f in (await _filas(e)).values() if f.purpose != "sign"}
    assert mezcla == {"local", "openbao"}
    assert (await _filas(e))[kem_id].provider == "openbao"  # la `kem` ya cruzó; sus DEK no
    await _abre_todo(e, deks | sembrada.deks, e.resolver())  # mezcladas y legibles

    segunda = await _migrar(e)

    assert segunda.failed_key_id is None and segunda.done == segunda.total
    assert {f.provider for f in (await _filas(e)).values() if f.purpose != "sign"} == {"openbao"}
    await _abre_todo(e, deks | sembrada.deks, e.resolver_sin_local())
    (job,) = await jobs_de(e.fabrica, "migrate_provider")
    assert job.status == "done"


async def test_un_fallo_al_reencapsular_deja_las_apxk1_restantes_legibles_y_reanuda(
    sembrada: Sembrada, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    original = envelope_mod.kem_format.kem_seal
    llamadas = {"n": 0}

    def sellar(*args: Any, **kwargs: Any) -> bytes:
        llamadas["n"] += 1
        if llamadas["n"] == 2:
            raise CryptoError("unwrap_failed", "falla inyectada")
        return original(*args, **kwargs)

    monkeypatch.setattr(envelope_mod.kem_format, "kem_seal", sellar)

    primera = await _migrar(e)

    assert primera.failed_key_id in deks and primera.error == "unwrap_failed"
    filas = await _filas(e)
    assert sorted(filas[i].provider for i in deks) == ["local", "openbao"]
    await _abre_todo(e, deks | sembrada.deks, e.resolver())
    monkeypatch.undo()

    segunda = await _migrar(e)

    assert segunda.failed_key_id is None
    assert {f.provider for f in (await _filas(e)).values() if f.purpose != "sign"} == {"openbao"}
    assert {(await _filas(e))[i].wrap_key_id for i in deks} == {kem_id}
    await _abre_todo(e, deks | sembrada.deks, e.resolver_sin_local())


async def test_la_segunda_corrida_no_tiene_nada_que_migrar_y_verify_da_cero(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    _, deks = await _con_kem(e)
    await _migrar(e)
    instantanea = {i: bytes(f.wrapped_material) for i, f in (await _filas(e)).items()}

    otra = await _migrar(e)

    assert (otra.total, otra.done) == (0, 0)
    assert {i: bytes(f.wrapped_material) for i, f in (await _filas(e)).items()} == instantanea
    assert await verify_provider(e.fabrica, expected="openbao") == 0
    assert await verify_provider(e.fabrica, expected="local") > 0
    assert deks


async def test_dry_run_cuenta_la_kem_y_las_apxk1_y_no_escribe(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    _, deks = await _con_kem(e)
    antes = {i: (f.provider, bytes(f.wrapped_material)) for i, f in (await _filas(e)).items()}
    con_material = [f for f in antes.values()]

    resultado = await _migrar(e, dry_run=True)

    assert resultado.total >= len(deks) + 1 and resultado.done == 0
    assert {i: (f.provider, bytes(f.wrapped_material)) for i, f in (await _filas(e)).items()} == (
        antes
    )
    assert con_material


async def test_la_reversa_openbao_a_local_tambien_mueve_la_kem_y_las_apxk1(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    await _migrar(e)

    vuelta = await _migrar(e, "openbao", "local")

    assert vuelta.failed_key_id is None
    filas = await _filas(e)
    assert {f.provider for f in filas.values() if f.purpose != "sign"} == {"local"}
    assert filas[kem_id].wrap_algorithm == "A256GCMKW"
    assert all(filas[i].wrap_algorithm == "ML-KEM-768" for i in deks)
    await _abre_todo(e, deks | sembrada.deks, e.resolver())


# rotate-kek / --trim --------------------------------------------------------------------------


async def test_rewrap_all_re_envuelve_la_kem_y_no_toca_las_apxk1(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    kem_id, deks = await _con_kem(e)
    await _migrar(e)
    await e.openbao.rotate(KEK_REF)
    antes = await _filas(e)

    with actor_scope(ACTOR):
        resultado = await rewrap_all(e.fabrica, resolver=e.resolver(), actor=ACTOR)

    assert resultado.failed_key_id is None and resultado.done == resultado.total
    despues = await _filas(e)
    assert bytes(despues[kem_id].wrapped_material).startswith(b"vault:v2:")
    for id_ in deks:
        assert bytes(despues[id_].wrapped_material) == bytes(antes[id_].wrapped_material)
    await _abre_todo(e, deks | sembrada.deks, e.resolver_sin_local())


async def test_trim_con_dek_apxk1_presentes_no_lee_versiones_de_sus_bytes(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    _, deks = await _con_kem(e)
    await _migrar(e)
    await e.openbao.rotate(KEK_REF)
    with actor_scope(ACTOR):
        await rewrap_all(e.fabrica, resolver=e.resolver(), actor=ACTOR)

    version = await trim_ready_version(e.fabrica, resolver=e.resolver())

    assert version == e.transit.latest_version(KEK_REF)
    assert await trim_kek_checked(e.fabrica, resolver=e.resolver(), version=version) == version
    await _abre_todo(e, deks | sembrada.deks, e.resolver_sin_local())


async def test_verify_cuenta_una_apxk1_cuya_kem_sigue_fuera_del_destino(
    sembrada: Sembrada,
) -> None:
    """Revisión K4 (M1): la etiqueta `provider` de la DEK no basta; manda su `kem` (que sigue
    en `local` aunque la DEK diga `openbao`)."""
    from sqlalchemy import update

    e = sembrada.entorno
    _, deks = await _con_kem(e)
    id_ = next(iter(deks))
    antes = await verify_provider(e.fabrica, expected="openbao")
    async with e.fabrica() as sesion, sesion.begin():
        fila = await sesion.get(CryptoKey, id_)
        assert fila is not None
        material = bytes(fila.wrapped_material)[:-1] + bytes(1)
        with actor_scope(SYSTEM_USER_ID):
            await sesion.execute(
                update(CryptoKey)
                .where(CryptoKey.id == id_)
                .values(provider="openbao", wrapped_material=material)
            )

    # la fila ya dice `openbao`, pero su `kem` es `local`: sigue contando como fuera
    assert await verify_provider(e.fabrica, expected="openbao") == antes
