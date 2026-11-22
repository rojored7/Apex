"""`core/crypto/kek_backup.py` (S4B-B3a, US-116; S4B-D58, S4B-D62).

- `verify_wrapped` con la misma KEK: `ok`, `total` = DEK `active` + `decrypt_only` (3), las
  `retired` no cuentan; con otra KEK todas las contadas fallan; el `bytearray` queda en ceros;
- `load_wrapped` solo lee: una sola sentencia `SELECT` sobre `crypto.crypto_keys`;
- `kek.backup` y el propósito `restore` de la bitácora (S4B-D74, S4B-D85).
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import kek_backup
from app.core.crypto.archive import VerifyKekResult
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.kek_backup import WrappedDek, load_wrapped, verify_wrapped
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import OP_PURPOSES
from tests.conftest import ContadorDeConsultas
from tests.crypto._migracion import Entorno, migrar_a_mano


def test_verify_wrapped_con_la_misma_kek_es_ok_y_cuenta_active_y_decrypt_only(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    resultado = verify_wrapped(bytearray(kek_tmp.read_bytes()), wrapped_de_prueba)

    assert resultado == VerifyKekResult(total=3, failed_key_ids=())
    assert resultado.ok is True


def test_verify_wrapped_excluye_las_retired(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    solo_retired = [d for d in wrapped_de_prueba if d.state == "retired"]

    resultado = verify_wrapped(bytearray(kek_tmp.read_bytes()), solo_retired)

    assert resultado.total == 0 and resultado.failed_key_ids == ()


def test_verify_wrapped_con_otra_kek_falla_en_todas_las_contadas(
    wrapped_de_prueba: list[WrappedDek],
) -> None:
    resultado = verify_wrapped(bytearray(os.urandom(32)), wrapped_de_prueba)

    contadas = [d.key_id for d in wrapped_de_prueba if d.state != "retired"]
    assert resultado.total == 3
    assert sorted(resultado.failed_key_ids) == sorted(contadas)
    assert resultado.ok is False


def test_verify_wrapped_con_una_sola_dek_ajena_falla_solo_en_esa(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    ajena = wrapped_de_prueba[3]  # `retired` con otra KEK, reetiquetada como `active`
    mezcla = [*wrapped_de_prueba[:2], WrappedDek(ajena.key_id, 1, "active", ajena.wrapped_material)]

    resultado = verify_wrapped(bytearray(kek_tmp.read_bytes()), mezcla)

    assert resultado.total == 3 and resultado.failed_key_ids == (ajena.key_id,)


def test_verify_wrapped_deja_el_bytearray_en_ceros(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    kek = bytearray(kek_tmp.read_bytes())

    verify_wrapped(kek, wrapped_de_prueba)

    assert len(kek) == 32 and kek == bytearray(32)


def test_verify_wrapped_deja_el_bytearray_en_ceros_aunque_falle(
    wrapped_de_prueba: list[WrappedDek],
) -> None:
    kek = bytearray(os.urandom(32))

    verify_wrapped(kek, wrapped_de_prueba)

    assert kek == bytearray(32)


def test_verify_wrapped_no_deja_la_kek_en_el_resultado_ni_en_su_repr(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    kek_bytes = kek_tmp.read_bytes()

    resultado = verify_wrapped(bytearray(kek_bytes), wrapped_de_prueba)

    assert kek_bytes.hex() not in repr(resultado)


def test_el_modulo_no_expone_un_lector_publico_de_la_kek() -> None:
    publicos = {n for n in dir(kek_backup) if not n.startswith("_")}
    assert not {n for n in publicos if "read_kek" in n or n == "get_kek"}


async def test_load_wrapped_devuelve_las_llaves_envueltas_con_un_solo_select(
    sin_llaves: AsyncSession,
    proveedor_local: LocalFileProvider,
    contador_de_consultas: ContadorDeConsultas,
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    with contador_de_consultas.midiendo():
        filas = await load_wrapped(sin_llaves)

    sentencias = [s for s in contador_de_consultas.sentencias if "crypto_keys" in s]
    assert len(sentencias) == 1 and sentencias[0].lstrip().upper().startswith("SELECT")
    # ocho DEK (S9-A1: +athlete.metric; S10-A2: +auth.login_email) y cuatro llaves de índice
    # (documento, teléfono, correo del socio y correo de acceso)
    assert len(filas) == 12
    assert all(isinstance(f, WrappedDek) and f.wrapped_material.startswith(b"apxw1") for f in filas)
    assert {f.state for f in filas} == {"active"}


async def test_load_wrapped_no_escribe_nada(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        await sin_llaves.flush()

    await load_wrapped(sin_llaves)

    assert not sin_llaves.new and not sin_llaves.dirty and not sin_llaves.deleted


def test_el_proposito_restore_existe_en_la_bitacora() -> None:
    """S4B-D74: `restore-kek` registra `export` con `purpose="restore"`; `oplog.record` rechaza
    los propósitos que no están en `OP_PURPOSES` (hoy no incluye `restore`)."""
    assert "restore" in OP_PURPOSES


# S5-D187: la KEK del respaldo se compara con el archivo que se borrará ---------------------------


def test_verify_wrapped_con_la_kek_viva_igual_la_confirma_y_deja_ambas_en_ceros(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    actual = bytearray(kek_tmp.read_bytes())
    kek = bytearray(kek_tmp.read_bytes())

    resultado = verify_wrapped(kek, wrapped_de_prueba, current=actual)

    assert resultado.ok and resultado.file_checked and resultado.file_matches
    assert kek == bytearray(32) and actual == bytearray(32)


def test_verify_wrapped_con_la_kek_viva_distinta_no_es_ok(
    kek_tmp: Path, wrapped_de_prueba: list[WrappedDek]
) -> None:
    actual = bytearray(os.urandom(32))

    resultado = verify_wrapped(bytearray(kek_tmp.read_bytes()), wrapped_de_prueba, current=actual)

    assert resultado.file_checked and resultado.file_matches is False
    assert resultado.ok is False
    assert actual == bytearray(32)


def test_verify_wrapped_sin_filas_y_con_archivo_igual_es_ok(kek_tmp: Path) -> None:
    resultado = verify_wrapped(
        bytearray(kek_tmp.read_bytes()), [], current=bytearray(kek_tmp.read_bytes())
    )

    assert resultado.total == 0 and resultado.ok and resultado.file_checked


async def test_load_wrapped_no_cuenta_ni_abre_las_filas_sign(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """Defecto heredado de A3: la fila `sign` (referencia, no DEK envuelta) nació después de
    `kek_backup.py` y hacía fallar `verify-kek-backup` (bloqueaba `retire-key`)."""
    from tests.crypto.conftest import fila_sign

    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        await sin_llaves.flush()
        antes = await load_wrapped(sin_llaves)
        await fila_sign(sin_llaves, proveedor_local)

    despues = await load_wrapped(sin_llaves)

    assert [d.key_id for d in despues] == [d.key_id for d in antes]


async def test_load_wrapped_solo_trae_las_filas_local(migracion_lista: Entorno) -> None:
    e = migracion_lista
    async with e.fabrica() as sesion:
        antes = await load_wrapped(sesion)
    assert len(antes) == 12  # S10-A2: +2 por `auth.login_email` (antes 10)

    await migrar_a_mano(e)

    async with e.fabrica() as sesion:
        assert await load_wrapped(sesion) == []


def _kek_copia(ruta: Path) -> bytearray:
    return bytearray(ruta.read_bytes())


# S10-K2: la prueba de la KEK recorre la cadena `kem` -> DEK `apxk1` -----------------------------


async def _cadena_kem(kek_tmp: Path, tmp_path: Path) -> list[WrappedDek]:
    """Una `kem` local (semilla atada a su id) y dos DEK `apxk1`: una buena y una plantada."""
    from uuid import uuid4

    from app.core.crypto import kem
    from app.core.crypto.envelope import seal_kem_seed

    semilla_firma = tmp_path / "keys" / "sign2.key"
    semilla_firma.write_bytes(os.urandom(32))
    semilla_firma.chmod(0o600)
    proveedor = LocalFileProvider(kek_tmp, semilla_firma)
    semilla, kem_id = kem.new_seed(), uuid4()
    sellada = await seal_kem_seed(proveedor, semilla, kem_id)
    filas = [WrappedDek(str(kem_id), 1, "active", sellada.material, "A256GCMKW", None, "kem")]
    for n, sembrada in enumerate((semilla, kem.new_seed())):  # la segunda la selló un atacante
        key_id = uuid4()
        material = kem.kem_seal(sembrada, os.urandom(32), key_id, kem_id)
        filas.append(
            WrappedDek(str(key_id), n + 1, "active", material, "ML-KEM-768", str(kem_id), "encrypt")
        )
    return filas


async def test_verify_wrapped_abre_la_kem_con_la_kek_y_las_dek_apxk1_con_su_semilla(
    kek_tmp: Path, tmp_path: Path
) -> None:
    filas = await _cadena_kem(kek_tmp, tmp_path)

    resultado = verify_wrapped(_kek_copia(kek_tmp), filas[:2])

    assert resultado == VerifyKekResult(total=2, failed_key_ids=())


async def test_verify_wrapped_marca_la_dek_plantada_y_solo_esa(
    kek_tmp: Path, tmp_path: Path
) -> None:
    filas = await _cadena_kem(kek_tmp, tmp_path)

    resultado = verify_wrapped(_kek_copia(kek_tmp), filas)

    assert resultado.total == 3 and resultado.failed_key_ids == (filas[2].key_id,)
    assert resultado.ok is False


async def test_verify_wrapped_con_otra_kek_falla_la_kem_y_las_dek_que_cuelgan_de_ella(
    kek_tmp: Path, tmp_path: Path
) -> None:
    filas = await _cadena_kem(kek_tmp, tmp_path)

    resultado = verify_wrapped(bytearray(os.urandom(32)), filas[:2])

    assert sorted(resultado.failed_key_ids) == sorted(f.key_id for f in filas[:2])


async def test_verify_wrapped_no_acepta_la_semilla_de_una_kem_copiada_a_otro_id(
    kek_tmp: Path, tmp_path: Path
) -> None:
    from uuid import uuid4

    filas = await _cadena_kem(kek_tmp, tmp_path)
    copiada = WrappedDek(
        str(uuid4()), 2, "decrypt_only", filas[0].wrapped_material, "A256GCMKW", None, "kem"
    )

    resultado = verify_wrapped(_kek_copia(kek_tmp), [copiada])

    assert resultado.failed_key_ids == (copiada.key_id,)


async def test_load_wrapped_incluye_la_fila_kem_local_y_sus_dek(
    session: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    from tests.crypto._kem import crear_dek_kem, crear_kem

    fila_kem, semilla = await crear_kem(session, proveedor_local)
    fila, _ = await crear_dek_kem(
        session, fila_kem, semilla, data_class="member.document", version=9
    )

    cargadas = {f.key_id: f for f in await load_wrapped(session)}

    assert cargadas[str(fila_kem.id)].purpose == "kem"
    assert cargadas[str(fila_kem.id)].wrap_algorithm == "A256GCMKW"
    assert cargadas[str(fila.id)].wrap_algorithm == "ML-KEM-768"
    assert cargadas[str(fila.id)].wrap_key_id == str(fila_kem.id)
    assert "wrapped_material" not in repr(cargadas[str(fila.id)])
