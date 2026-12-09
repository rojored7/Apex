"""Re-envoltura de las DEK a ML-KEM-768 y de vuelta (S10-R1, US-199; S10-D54, S10-C9). # Rojo R1

`rewrap_keys` cambia SOLO la envoltura de cada DEK (`wrapped_material`, `wrap_algorithm`,
`wrap_key_id`, `provider`): ningún blob `apx1.` de una columna cifrada ni de `audit.audit_log`
cambia. Una transacción por llave, con la envoltura nueva abierta y comparada ANTES del `UPDATE`;
reanudable (el job `rewrap_dek` en `failed` o `running` se retoma); `max_keys` corta por tandas.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Text, cast, func, select, type_coerce

from app.core.audit import AuditEntry
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import kem as kem_mod
from app.core.crypto import migration as migration_mod
from app.core.crypto.digest import sha256_hex
from app.core.crypto.envelope import Unwrapper
from app.core.crypto.errors import CryptoError
from app.core.crypto.migration import MigrationInProgress, MigrationResult
from app.core.crypto.models import CryptoJob, CryptoKey, CryptoOp
from app.core.crypto.rewrap import REWRAP_KIND, rewrap_keys, wrap_counts
from app.core.crypto.types import Encrypted
from app.core.db import Base
from tests.crypto._kem import crear_kem
from tests.crypto._migracion import (
    ACTOR,
    Entorno,
    Sembrada,
    filas_de_llaves,
    jobs_de,
    llaves_envueltas,
)

pytestmark = pytest.mark.usefixtures("reloj")

KEM = "ML-KEM-768"


def _tablas_de_la_app() -> set[Any]:
    """Tablas de los modelos de `app.*`: otras pruebas declaran modelos sobre `Base` que solo
    existen dentro de su transacción (S10-D110) y no forman parte de la huella."""
    return {m.local_table for m in Base.registry.mappers if m.class_.__module__.startswith("app.")}


async def _huella(e: Entorno) -> str:
    """Hash de TODAS las columnas `Encrypted` de los modelos de la app y de los blobs de
    `audit_log`, leídos como texto crudo (sin descifrar)."""
    partes: list[str] = []
    propias = _tablas_de_la_app()
    async with e.fabrica() as sesion:
        for tabla in Base.metadata.sorted_tables:
            if tabla not in propias:
                continue
            columnas = [c for c in tabla.c if isinstance(c.type, Encrypted)]
            if not columnas:
                continue
            consulta = select(tabla.c.id, *(type_coerce(c, Text) for c in columnas)).order_by(
                tabla.c.id
            )
            partes.append(f"{tabla.fullname}:{(await sesion.execute(consulta)).all()!r}")
        auditoria = select(cast(AuditEntry.before, Text), cast(AuditEntry.after, Text)).order_by(
            AuditEntry.seq
        )
        partes.append(f"audit:{(await sesion.execute(auditoria)).all()!r}")
    return sha256_hex(chr(10).join(partes).encode("utf-8"))


async def _con_kem(e: Entorno, **cambios: Any) -> UUID:
    async with e.fabrica() as sesion:
        fila, _semilla = await crear_kem(sesion, e.local, **cambios)
        await sesion.commit()
        return fila.id


async def _rewrap(e: Entorno, target: str = KEM, **cambios: Any) -> MigrationResult:
    resolver = cambios.pop("resolver", None) or e.resolver()
    with actor_scope(ACTOR):
        return await rewrap_keys(
            e.fabrica, target=target, resolver=resolver, actor=ACTOR, **cambios
        )


async def _deks(e: Entorno) -> dict[UUID, bytes]:
    """La DEK de cada fila `encrypt|index`, abierta por su envoltura actual (cualquier formato)."""
    abridor = Unwrapper(e.resolver())
    async with e.fabrica() as sesion:
        filas = (
            await sesion.scalars(
                select(CryptoKey).where(CryptoKey.purpose.in_(("encrypt", "index")))
            )
        ).all()
        return {f.id: await abridor.open_row(f, session=sesion) for f in filas}


async def _cuadruplas(e: Entorno) -> dict[UUID, tuple[Any, ...]]:
    return {
        f.id: (f.provider, bytes(f.wrapped_material), f.wrap_algorithm, f.wrap_key_id, f.updated_at)
        for f in await filas_de_llaves(e.fabrica)
    }


# Camino feliz ----------------------------------------------------------------------------------


async def test_hacia_ml_kem_cambia_la_envoltura_y_deja_intactos_los_blobs(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    kem_id = await _con_kem(e)
    antes, deks_antes = await _huella(e), await _deks(e)
    envueltas = await llaves_envueltas(e.fabrica)

    resultado = await _rewrap(e)

    assert resultado == MigrationResult(total=len(envueltas), done=len(envueltas), skipped=0)
    assert await _huella(e) == antes
    assert await _deks(e) == deks_antes
    for fila in await llaves_envueltas(e.fabrica):
        assert (fila.wrap_algorithm, fila.wrap_key_id, fila.provider) == (KEM, kem_id, "local")
        assert bytes(fila.wrapped_material)[:5] == b"apxk1"
    contenido = {f.purpose for f in await filas_de_llaves(e.fabrica)}
    assert "kem" in contenido


async def test_no_toca_la_kem_ni_las_filas_sign(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    antes = await _cuadruplas(e)

    await _rewrap(e)

    despues = await _cuadruplas(e)
    for fila in await filas_de_llaves(e.fabrica):
        if fila.purpose in ("kem", "sign"):
            assert despues[fila.id] == antes[fila.id]


async def test_deja_un_job_done_y_filas_unwrap_y_wrap_con_su_batch_id(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    total = len(await llaves_envueltas(e.fabrica))

    await _rewrap(e)

    (job,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (job.status, job.total, job.done, job.error) == ("done", total, total, None)
    async with e.fabrica() as sesion:
        for verbo in ("unwrap", "wrap"):
            cuenta = await sesion.scalar(
                select(func.coalesce(func.sum(CryptoOp.count), 0)).where(
                    CryptoOp.batch_id == job.id, CryptoOp.verb == verbo
                )
            )
            assert cuenta == total
        leaks = await sesion.scalar(
            select(func.count()).select_from(CryptoOp).where(CryptoOp.batch_id == job.id)
        )
        assert leaks and leaks > 0


async def test_segunda_corrida_sin_pendientes_no_abre_job_ni_cambia_nada(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    await _rewrap(e)
    instantanea = await _cuadruplas(e)

    otra = await _rewrap(e)

    assert otra == MigrationResult(total=0, done=0, skipped=0)
    assert len(await jobs_de(e.fabrica, REWRAP_KIND)) == 1
    assert await _cuadruplas(e) == instantanea


async def test_dry_run_no_escribe_ni_abre_job(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    antes = await _cuadruplas(e)
    total = len(await llaves_envueltas(e.fabrica))

    resultado = await _rewrap(e, dry_run=True)

    assert resultado == MigrationResult(total=total, done=0, skipped=0)
    assert await jobs_de(e.fabrica, REWRAP_KIND) == []
    assert await _cuadruplas(e) == antes


async def test_ida_a_ml_kem_y_vuelta_a_classic_deja_todo_como_estaba(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    huella, deks = await _huella(e), await _deks(e)
    clasicas = {f.id: (f.provider, f.wrap_algorithm) for f in await llaves_envueltas(e.fabrica)}

    await _rewrap(e)
    vuelta = await _rewrap(e, "classic")

    assert vuelta.done == vuelta.total == len(clasicas)
    assert await _huella(e) == huella and await _deks(e) == deks
    for fila in await llaves_envueltas(e.fabrica):
        assert (fila.provider, fila.wrap_algorithm) == clasicas[fila.id]
        assert fila.wrap_key_id is None and bytes(fila.wrapped_material)[:5] == b"apxw1"
    assert len(await jobs_de(e.fabrica, REWRAP_KIND)) == 2


async def test_hacia_otra_kem_activa_re_encapsula_las_apxk1(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    primera = await _con_kem(e)
    await _rewrap(e)
    async with e.fabrica() as sesion, sesion.begin():
        fila = await sesion.get(CryptoKey, primera)
        assert fila is not None
        fila.state = "decrypt_only"
    segunda = await _con_kem(e, version=2)
    deks = await _deks(e)

    resultado = await _rewrap(e)

    assert resultado.done == resultado.total == len(await llaves_envueltas(e.fabrica))
    assert {f.wrap_key_id for f in await llaves_envueltas(e.fabrica)} == {segunda}
    assert await _deks(e) == deks


# Fallos, reanudación y tandas ------------------------------------------------------------------


def _fallar_en_la_llave(n: int, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """`migration._una_llave` falla con `CryptoError` en la llamada número `n` (1 = la primera)."""
    original = migration_mod._una_llave
    llamadas = {"n": 0}

    async def con_fallo(*args: Any, **kwargs: Any) -> bool:
        llamadas["n"] += 1
        if llamadas["n"] == n:
            raise CryptoError("unavailable", "boom-secreto-del-proveedor")
        return await original(*args, **kwargs)

    monkeypatch.setattr(migration_mod, "_una_llave", con_fallo)
    return lambda: monkeypatch.setattr(migration_mod, "_una_llave", original)


async def test_un_fallo_tras_n_llaves_deja_el_job_failed_y_todas_las_dek_abren(
    sembrada: Sembrada, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    deks, huella = await _deks(e), await _huella(e)
    total = len(await llaves_envueltas(e.fabrica))
    restaurar = _fallar_en_la_llave(4, monkeypatch)

    primera = await _rewrap(e)

    assert primera.failed_key_id is not None and primera.error == "unavailable"
    (job,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (job.status, job.done, job.error) == ("failed", 3, "unavailable")
    algoritmos = [f.wrap_algorithm for f in await llaves_envueltas(e.fabrica)]
    assert algoritmos.count(KEM) == 3 and len(algoritmos) == total
    assert await _deks(e) == deks and await _huella(e) == huella  # envolturas mezcladas legibles

    restaurar()
    segunda = await _rewrap(e)

    assert segunda.done == segunda.total == total and segunda.failed_key_id is None
    (mismo,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (mismo.id, mismo.status, mismo.done) == (job.id, "done", total)
    assert {f.wrap_algorithm for f in await llaves_envueltas(e.fabrica)} == {KEM}
    assert await _deks(e) == deks and await _huella(e) == huella


async def test_la_verificacion_fallida_deja_la_fila_intacta_incluida_la_etiqueta(
    sembrada: Sembrada, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    antes = await _cuadruplas(e)
    original = kem_mod.kem_seal

    def mala_etiqueta(*args: Any, **kwargs: Any) -> bytes:
        sellada = bytearray(original(*args, **kwargs))
        sellada[-1] ^= 1  # la etiqueta HMAC de H-1
        return bytes(sellada)

    monkeypatch.setattr(kem_mod, "kem_seal", mala_etiqueta)

    resultado = await _rewrap(e)

    assert resultado.failed_key_id is not None and resultado.error == "unwrap_failed"
    assert await _cuadruplas(e) == antes
    (job,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (job.status, job.done) == ("failed", 0)


async def test_max_keys_corta_la_tanda_deja_el_job_interrupted_y_se_reanuda(
    sembrada: Sembrada,
) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    total = len(await llaves_envueltas(e.fabrica))

    tanda = await _rewrap(e, max_keys=3)

    assert (tanda.total, tanda.done, tanda.error, tanda.failed_key_id) == (
        total,
        3,
        "interrupted",
        None,
    )
    (job,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (job.status, job.done, job.error) == ("failed", 3, "interrupted")
    assert [f.wrap_algorithm for f in await llaves_envueltas(e.fabrica)].count(KEM) == 3

    resto = await _rewrap(e)

    assert resto.done == resto.total == total
    (mismo,) = await jobs_de(e.fabrica, REWRAP_KIND)
    assert (mismo.id, mismo.status) == (job.id, "done")


async def test_max_keys_mayor_que_los_pendientes_termina_normal(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    total = len(await llaves_envueltas(e.fabrica))

    resultado = await _rewrap(e, max_keys=total + 10)

    assert resultado.error is None and resultado.done == resultado.total == total


# Rechazos --------------------------------------------------------------------------------------


async def test_sin_kem_activa_falla_cerrado_sin_abrir_job_ni_escribir(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    antes = await _cuadruplas(e)

    with pytest.raises(CryptoError) as error:
        await _rewrap(e)

    assert error.value.code == "kem_missing"
    assert await jobs_de(e.fabrica, REWRAP_KIND) == [] and await _cuadruplas(e) == antes


@pytest.mark.parametrize("kind", ["rewrap", "migrate_provider"])
async def test_otro_job_abierto_impide_re_envolver_y_no_toca_nada(
    sembrada: Sembrada, kind: str
) -> None:
    """Un `rewrap` (el de `rotate-kek`) o una migración en curso: código 2 en el CLI."""
    e = sembrada.entorno
    await _con_kem(e)
    async with e.fabrica() as sesion, sesion.begin():
        sesion.add(
            CryptoJob(kind=kind, status="running", total=5, done=1, created_by=SYSTEM_USER_ID)
        )
    antes = await _cuadruplas(e)

    with pytest.raises(MigrationInProgress):
        await _rewrap(e)

    assert await _cuadruplas(e) == antes and await jobs_de(e.fabrica, REWRAP_KIND) == []


async def test_una_rotacion_de_llave_pendiente_tambien_lo_impide(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    async with e.fabrica() as sesion, sesion.begin():
        sesion.add(
            CryptoJob(
                kind="rotate",
                data_class="member.document",
                status="failed",
                total=5,
                done=1,
                error="busy",
                created_by=SYSTEM_USER_ID,
            )
        )

    with pytest.raises(MigrationInProgress):
        await _rewrap(e)


async def test_destino_desconocido_falla_cerrado(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)

    with pytest.raises(CryptoError) as error:
        await _rewrap(e, "ML-DSA-65")

    assert error.value.code == "unsupported"


# Conteo ----------------------------------------------------------------------------------------


async def test_wrap_counts_cuenta_por_algoritmo_de_envoltura(sembrada: Sembrada) -> None:
    e = sembrada.entorno
    await _con_kem(e)
    async with e.fabrica() as sesion:
        antes = await wrap_counts(sesion)
    envueltas = len(await llaves_envueltas(e.fabrica))

    await _rewrap(e)

    async with e.fabrica() as sesion:
        despues = await wrap_counts(sesion)
    assert antes.get(KEM, 0) == 0 and antes["A256GCMKW"] == envueltas + 1  # + la semilla de la kem
    assert despues[KEM] == envueltas and despues["A256GCMKW"] == 1
