"""`core/backup_sign.py`: firma del manifiesto de respaldo por el bus (S10-G2; S10-D56). # Rojo

- `signature_payload(name, sha256, version=1)` = `b"apex-backup-sig-v1\\n" + name + b"\\n" + sha256`
  ASCII; entradas inválidas lanzan `CanonicalError` (como `audit_sign._payload_v1`);
- `sign_manifest`: `sha256 = bus.digest(bytes)`; firma con la llave ACTIVA de `backup.signature`
  (ML-DSA-65), inserta una fila y deja `crypto_ops(sign)`; no confirma; toma el candado asesor de
  transacción; idempotente por digest;
- fila previa inválida del mismo digest (S10-D56): alerta `backup_bus_signature_invalid` y, si la
  llave activa es otra, firma con ella; con la misma llave no puede insertar (único) y no firma;
- `check_manifest`: `valid` / `missing` / `invalid` con la clave pública de la FILA, en proceso: no
  llama al proveedor ni necesita keyring; deja `crypto_ops(verify)`.
Las alertas no llevan firmas ni digests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import backup_sign
from app.core.audit import CanonicalError
from app.core.backup_sign import BackupSignature
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey, CryptoOp
from app.core.crypto.signature import format_signature
from tests.core._cripto_apoyo import GrabadoraDeAlertas, alertas
from tests.crypto.conftest import fila_sign

__all__ = ["alertas"]

CLASE = "backup.signature"
NOMBRE = "apex-20261121-020000"
CREADO = datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
MANIFIESTO = b'{"format_version": 1, "name": "apex-20261121-020000"}\n'
HEX = "ab" * 32


@pytest.fixture
async def firmador(
    bus_listo: Keyring, proveedor_local: LocalFileProvider, session: AsyncSession
) -> AsyncIterator[Keyring]:
    """Bus listo y la fila `sign` activa de `backup.signature` (ML-DSA-65) en el keyring."""
    await fila_sign(session, proveedor_local, CLASE)
    await bus_listo.load_all(session, lambda _n: proveedor_local)
    with actor_scope(SYSTEM_USER_ID):
        yield bus_listo


async def _firmas(session: AsyncSession) -> list[BackupSignature]:
    filas = await session.scalars(select(BackupSignature).order_by(BackupSignature.signed_at))
    return list(filas.all())


async def _firmar(
    session: AsyncSession, datos: bytes = MANIFIESTO
) -> backup_sign.BackupSignOutcome:
    return await backup_sign.sign_manifest(
        session, name=NOMBRE, created_at=CREADO, manifest_bytes=datos
    )


# Payload ----------------------------------------------------------------------------------------


def test_el_payload_son_los_bytes_exactos_de_apex_backup_sig_v1() -> None:
    esperado = b"apex-backup-sig-v1\napex-20261121-020000\n" + HEX.encode("ascii")
    assert backup_sign.signature_payload(NOMBRE, HEX) == esperado
    assert backup_sign.signature_payload(NOMBRE, HEX, version=1) == esperado
    assert backup_sign.PAYLOAD_PREFIX == "apex-backup-sig-v"


@pytest.mark.parametrize(
    "nombre",
    ["latest", "apex-2026112-020000", "otro-20261121-020000", NOMBRE + "\n", "../" + NOMBRE, ""],
)
def test_un_nombre_fuera_de_patron_se_rechaza(nombre: str) -> None:
    with pytest.raises(CanonicalError):
        backup_sign.signature_payload(nombre, HEX)


@pytest.mark.parametrize("digest", ["A" * 64, "g" * 64, "a" * 63, "a" * 65, "", "a" * 63 + "\n"])
def test_un_digest_fuera_de_patron_se_rechaza(digest: str) -> None:
    with pytest.raises(CanonicalError):
        backup_sign.signature_payload(NOMBRE, digest)


def test_una_version_desconocida_se_rechaza() -> None:
    with pytest.raises(CanonicalError):
        backup_sign.signature_payload(NOMBRE, HEX, version=2)


@pytest.mark.parametrize("prefijo", ["apex", "pre-deploy", "pre-restore"])
def test_los_tres_prefijos_de_juego_son_validos(prefijo: str) -> None:
    nombre = f"{prefijo}-20261121-020000"
    assert backup_sign.signature_payload(nombre, HEX).startswith(
        b"apex-backup-sig-v1\n" + nombre.encode()
    )


# Firmar -----------------------------------------------------------------------------------------


async def test_firma_el_digest_del_manifiesto_con_el_payload_y_la_llave_activa(
    session: AsyncSession, firmador: Keyring
) -> None:
    salida = await _firmar(session)

    assert salida.kind == "signed" and salida.signature_id is not None
    (fila,) = await _firmas(session)
    llave = firmador.active_for("sign", CLASE)
    digest = bus.digest(MANIFIESTO)
    assert fila.id == salida.signature_id
    assert (fila.manifest_name, fila.manifest_sha256) == (NOMBRE, digest)
    assert fila.manifest_created_at == CREADO
    assert fila.key_id == llave.key_id and fila.algorithm == "ML-DSA-65"
    assert fila.payload_version == 1 and fila.created_by == SYSTEM_USER_ID
    assert fila.signed_at is not None
    assert fila.signature.startswith("apx1.") and fila.signature.split(".")[2] == "ML-DSA-65"
    payload = backup_sign.signature_payload(NOMBRE, digest)
    assert await bus.verify(CLASE, payload, fila.signature) is True


async def test_by_queda_en_created_by(session: AsyncSession, firmador: Keyring) -> None:
    quien = uuid4()

    await backup_sign.sign_manifest(
        session, name=NOMBRE, created_at=CREADO, manifest_bytes=MANIFIESTO, by=quien
    )

    (fila,) = await _firmas(session)
    assert fila.created_by == quien


async def test_deja_crypto_ops_sign_con_la_clase_y_la_llave(
    session: AsyncSession, firmador: Keyring
) -> None:
    await _firmar(session)
    await session.commit()

    llave = firmador.active_for("sign", CLASE)
    ops = list(
        (
            await session.scalars(
                select(CryptoOp).where(CryptoOp.verb == "sign", CryptoOp.data_class == CLASE)
            )
        ).all()
    )
    assert len(ops) == 1 and ops[0].key_id == llave.key_id and ops[0].result == "ok"


async def test_firmar_dos_veces_el_mismo_manifiesto_no_duplica(
    session: AsyncSession, firmador: Keyring
) -> None:
    primera = await _firmar(session)
    segunda = await _firmar(session)

    assert (primera.kind, segunda.kind) == ("signed", "nothing_new")
    assert segunda.signature_id is None
    assert len(await _firmas(session)) == 1


async def test_otro_manifiesto_da_otra_fila(session: AsyncSession, firmador: Keyring) -> None:
    await _firmar(session)
    salida = await _firmar(session, MANIFIESTO + b" ")

    assert salida.kind == "signed"
    assert len({f.manifest_sha256 for f in await _firmas(session)}) == 2


async def test_toma_el_candado_asesor_de_transaccion(
    session: AsyncSession, firmador: Keyring
) -> None:
    await _firmar(session)

    tomado = await session.scalar(
        text(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid() "
            "AND objid = :k AND granted"
        ),
        {"k": backup_sign.BACKUP_SIGN_LOCK_KEY},
    )
    assert tomado == 1
    assert backup_sign.BACKUP_SIGN_LOCK_KEY == 4_270_007


async def test_sin_llave_de_firma_activa_no_inserta_nada(
    session: AsyncSession, bus_listo: Keyring
) -> None:
    with actor_scope(SYSTEM_USER_ID), pytest.raises(Exception) as error:
        await _firmar(session)

    assert getattr(error.value, "code", None) in {"key_missing", "unknown_key"}
    assert await session.scalar(select(func.count()).select_from(BackupSignature)) == 0


# Fila previa inválida (S10-D56) ----------------------------------------------------------------


async def _llave_anterior(session: AsyncSession, proveedor: LocalFileProvider) -> CryptoKey:
    """Una fila `sign` `decrypt_only` (la «otra» llave) de la misma clase."""
    return await fila_sign(session, proveedor, CLASE, version=2, state="decrypt_only")


def _basura(llave: UUID) -> str:
    return format_signature(llave, "ML-DSA-65", b"\x00" * 3309)


async def test_con_una_fila_invalida_de_otra_llave_alerta_y_firma_con_la_activa(
    session: AsyncSession,
    firmador: Keyring,
    proveedor_local: LocalFileProvider,
    alertas: GrabadoraDeAlertas,
) -> None:
    anterior = await _llave_anterior(session, proveedor_local)
    session.add(
        BackupSignature(
            manifest_name=NOMBRE,
            manifest_sha256=bus.digest(MANIFIESTO),
            manifest_created_at=CREADO,
            signature=_basura(anterior.id),
            key_id=anterior.id,
            algorithm="ML-DSA-65",
            payload_version=1,
            signed_at=CREADO,
            created_by=SYSTEM_USER_ID,
        )
    )
    await session.flush()

    salida = await _firmar(session)

    assert salida.kind == "signed"
    filas = await _firmas(session)
    assert len(filas) == 2 and len({f.key_id for f in filas}) == 2
    assert alertas.codigos == ["backup_bus_signature_invalid"]
    contexto = alertas.enviadas[0][1]
    assert HEX not in repr(contexto) and bus.digest(MANIFIESTO) not in repr(contexto)
    assert all(f.signature not in repr(contexto) for f in filas)


async def test_con_una_fila_invalida_de_la_misma_llave_alerta_y_no_firma(
    session: AsyncSession, firmador: Keyring, alertas: GrabadoraDeAlertas
) -> None:
    activa = firmador.active_for("sign", CLASE)
    session.add(
        BackupSignature(
            manifest_name=NOMBRE,
            manifest_sha256=bus.digest(MANIFIESTO),
            manifest_created_at=CREADO,
            signature=_basura(activa.key_id),
            key_id=activa.key_id,
            algorithm="ML-DSA-65",
            payload_version=1,
            signed_at=CREADO,
            created_by=SYSTEM_USER_ID,
        )
    )
    await session.flush()

    salida = await _firmar(session)

    assert salida.kind == "nothing_new"
    assert len(await _firmas(session)) == 1
    assert alertas.codigos == ["backup_bus_signature_invalid"]


async def test_con_una_fila_valida_no_alerta_ni_firma(
    session: AsyncSession, firmador: Keyring, alertas: GrabadoraDeAlertas
) -> None:
    await _firmar(session)
    await _firmar(session)

    assert alertas.codigos == []


# Verificar --------------------------------------------------------------------------------------


async def test_check_manifest_valido_sin_keyring_ni_proveedor(
    session: AsyncSession, firmador: Keyring
) -> None:
    await _firmar(session)
    configure_keyring(None)  # sellado o sin llaves cargadas: la pública está en la fila

    with actor_scope(SYSTEM_USER_ID):
        assert await backup_sign.check_manifest(session, MANIFIESTO) == "valid"


async def test_check_manifest_con_otro_nombre_de_juego_es_missing(
    session: AsyncSession, firmador: Keyring
) -> None:
    await _firmar(session)

    assert await backup_sign.check_manifest(session, MANIFIESTO, name=NOMBRE) == "valid"
    otro = "apex-20261122-020000"
    assert await backup_sign.check_manifest(session, MANIFIESTO, name=otro) == "missing"


async def test_check_manifest_ausente_es_missing(session: AsyncSession, firmador: Keyring) -> None:
    await _firmar(session)

    assert await backup_sign.check_manifest(session, MANIFIESTO + b"x") == "missing"


async def test_check_manifest_con_firma_mala_es_invalid_y_deja_la_fila_verify_con_error(
    session: AsyncSession, firmador: Keyring
) -> None:
    activa = firmador.active_for("sign", CLASE)
    session.add(
        BackupSignature(
            manifest_name=NOMBRE,
            manifest_sha256=bus.digest(MANIFIESTO),
            manifest_created_at=CREADO,
            signature=_basura(activa.key_id),
            key_id=activa.key_id,
            algorithm="ML-DSA-65",
            payload_version=1,
            signed_at=CREADO,
            created_by=SYSTEM_USER_ID,
        )
    )
    await session.flush()

    assert await backup_sign.check_manifest(session, MANIFIESTO) == "invalid"
    await session.commit()

    ops = list(
        (
            await session.scalars(
                select(CryptoOp).where(CryptoOp.verb == "verify", CryptoOp.data_class == CLASE)
            )
        ).all()
    )
    assert [o.result for o in ops] == ["error"]


async def test_check_manifest_valido_deja_verify_ok(
    session: AsyncSession, firmador: Keyring
) -> None:
    await _firmar(session)

    assert await backup_sign.check_manifest(session, MANIFIESTO) == "valid"
    await session.commit()

    ops = list(
        (
            await session.scalars(
                select(CryptoOp).where(CryptoOp.verb == "verify", CryptoOp.data_class == CLASE)
            )
        ).all()
    )
    assert [o.result for o in ops] == ["ok"]


async def test_check_manifest_acepta_si_alguna_de_las_firmas_del_digest_verifica(
    session: AsyncSession,
    firmador: Keyring,
    proveedor_local: LocalFileProvider,
) -> None:
    anterior = await _llave_anterior(session, proveedor_local)
    session.add(
        BackupSignature(
            manifest_name=NOMBRE,
            manifest_sha256=bus.digest(MANIFIESTO),
            manifest_created_at=CREADO,
            signature=_basura(anterior.id),
            key_id=anterior.id,
            algorithm="ML-DSA-65",
            payload_version=1,
            signed_at=CREADO,
            created_by=SYSTEM_USER_ID,
        )
    )
    await session.flush()
    await _firmar(session)

    assert await backup_sign.check_manifest(session, MANIFIESTO) == "valid"


async def test_check_manifest_con_la_firma_de_otro_manifiesto_es_invalid(
    session: AsyncSession, firmador: Keyring
) -> None:
    """Una firma copiada de otro manifiesto no vale para este (el payload lleva el digest)."""
    await _firmar(session)
    (valida,) = await _firmas(session)
    otro = b'{"otro": true}\n'
    session.add(
        BackupSignature(
            manifest_name=NOMBRE,
            manifest_sha256=bus.digest(otro),
            manifest_created_at=CREADO,
            signature=valida.signature,
            key_id=valida.key_id,
            algorithm=valida.algorithm,
            payload_version=1,
            signed_at=CREADO,
            created_by=SYSTEM_USER_ID,
        )
    )
    await session.flush()

    assert await backup_sign.check_manifest(session, otro) == "invalid"
