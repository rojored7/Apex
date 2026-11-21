"""`backup_check` y la firma del bus (S10-G3, US-196; S10-D5, S10-D17, S10-D56; ADR-008). # Rojo G3

Se corre por `runner.run_job` con los `JobSpec` reales de `JOBS`: primero `backup_sign` (cuando la
prueba necesita una firma) y luego `backup_check`. Contrato que fija el Rojo:
- con firma válida: `firma_bus = 1`, el estado no cambia y no hay alerta;
- firma ausente CON llave activa de `backup.signature`: `firma_bus = 0`, el estado no cambia (el
  juego sigue `ok`) y sale la alerta `backup_bus_signature_missing` con solo `job` y `result`;
- firma ausente SIN llave (instalación que aún no corrió `init-keys`): solo `firma_bus = 0`;
- firma inválida (hay fila y no verifica): el juego es `corrupt` y `firma_bus = 0`;
- una fila de OTRO juego con el mismo nombre de digest no cuenta (`check_manifest(name=)`);
- `firma_bus` es un entero de `DETAIL_KEYS`; las alertas y el log no llevan firmas ni digests;
- `backup_check` no carga keyring y comprueba con la pública de la fila (custodio sellado: igual);
- sin `BACKUP_SIGN_PUBKEY` la firma del bus se comprueba igual sobre los bytes leídos.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.backup_sign import BackupSignature
from app.core.clock import FrozenClock
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID
from app.core.crypto import bus
from app.core.crypto.keyring import configure_keyring, current_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from app.core.crypto.signature import format_signature
from app.core.jobs import DETAIL_KEYS, last_run
from app.worker import runner
from app.worker.jobs import JOBS, backup_check, backup_sign
from tests.core._cripto_apoyo import (
    GrabadoraDeAlertas,
    alertas,
    estado_de_recovery_limpio,
    proveedor_ctl,
)
from tests.factories.backup import make_backup_dir
from tests.factories.fake_provider import ProveedorControlable, inyectar_proveedor
from tests.factories.firma_real import llaves_de_firma, ops_de_firma
from tests.factories.minisign_signer import make_signing_key

__all__ = ["alertas", "estado_de_recovery_limpio", "proveedor_ctl"]

pytestmark = pytest.mark.usefixtures("estado_de_recovery_limpio")

Fabrica = async_sessionmaker[AsyncSession]
CLASE = "backup.signature"
LLAVE_MINISIGN = make_signing_key(43)
SPEC_FIRMA = next(s for s in JOBS if s.name == "backup_sign")
SPEC_CHECK = next(s for s in JOBS if s.name == "backup_check")
ALERTA_AUSENTE = "backup_bus_signature_missing"


@pytest.fixture(autouse=True)
def _proveedor(monkeypatch: pytest.MonkeyPatch, proveedor_ctl: ProveedorControlable) -> None:
    inyectar_proveedor(monkeypatch, proveedor_ctl)


@pytest.fixture
def carpeta(tmp_path: Path, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch) -> Path:
    destino = tmp_path / "backups"
    destino.mkdir()
    ajustes = settings_prueba.model_copy(
        update={"BACKUP_DIR": destino, "BACKUP_SIGN_PUBKEY": LLAVE_MINISIGN.pubkey}
    )
    monkeypatch.setattr(backup_sign, "get_settings", lambda: ajustes)
    monkeypatch.setattr(backup_check, "get_settings", lambda: ajustes)
    return destino


@pytest.fixture
async def base(
    session_factory: Fabrica, engine: AsyncEngine, proveedor_local: LocalFileProvider
) -> AsyncIterator[Fabrica]:
    async with llaves_de_firma(engine, proveedor_local, data_class=CLASE):
        yield session_factory


@pytest.fixture
async def base_sin_llave(
    session_factory: Fabrica, engine: AsyncEngine, proveedor_local: LocalFileProvider
) -> AsyncIterator[Fabrica]:
    async with llaves_de_firma(engine, proveedor_local, con_fila_sign=False, data_class=CLASE):
        yield session_factory


async def _firmar(fabrica: Fabrica, reloj: FrozenClock) -> None:
    salida = await runner.run_job(SPEC_FIRMA, clock=reloj, session_factory=fabrica)
    assert salida.result == "ok"


async def _verificar(fabrica: Fabrica, reloj: FrozenClock) -> runner.JobOutcome:
    return await runner.run_job(SPEC_CHECK, clock=reloj, session_factory=fabrica)


async def _detalles(fabrica: Fabrica) -> dict[str, Any]:
    async with fabrica() as sesion:
        fila = await last_run(sesion, "backup_check")
    assert fila is not None
    return {k: v for k, v in fila.details.items() if k != "attempts"}


def _juego(carpeta: Path, reloj: FrozenClock) -> Any:
    return make_backup_dir(carpeta, reloj.now_utc(), sign=LLAVE_MINISIGN)


def _del_bus(alertas: GrabadoraDeAlertas) -> list[tuple[str, dict[str, object]]]:
    return [(c, x) for c, x in alertas.enviadas if c.startswith("backup_bus")]


async def _sembrar_basura(fabrica: Fabrica, juego: Any, *, nombre: str | None = None) -> None:
    """Una fila para el digest del manifiesto con una firma de forma válida que NO verifica."""
    async with fabrica() as sesion:
        llave = (
            await sesion.scalars(
                select(CryptoKey).where(CryptoKey.data_class == CLASE, CryptoKey.state == "active")
            )
        ).one()
        sesion.add(
            BackupSignature(
                manifest_name=nombre or juego.name,
                manifest_sha256=bus.digest(juego.latest.read_bytes()),
                manifest_created_at=juego.created_at,
                signature=format_signature(llave.id, "ML-DSA-65", b"\x00" * 3309),
                key_id=llave.id,
                algorithm="ML-DSA-65",
                payload_version=1,
                signed_at=juego.created_at,
                created_by=SYSTEM_USER_ID,
            )
        )
        await sesion.commit()


# Registro ----------------------------------------------------------------------------------------


def test_firma_bus_es_una_clave_entera_de_details() -> None:
    assert "firma_bus" in DETAIL_KEYS


# Con firma ---------------------------------------------------------------------------------------


async def test_con_firma_valida_firma_bus_es_1_y_el_estado_sigue_ok(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    _juego(carpeta, reloj_worker)
    await _firmar(base, reloj_worker)

    salida = await _verificar(base, reloj_worker)

    detalles = await _detalles(base)
    assert salida.result == "ok"
    assert detalles["firma_bus"] == 1 and detalles["firma_verificada"] == 1
    assert set(detalles) <= DETAIL_KEYS and all(type(v) is int for v in detalles.values())
    assert _del_bus(alertas) == []
    assert ("verify", "ok") in await ops_de_firma(base, CLASE)


async def test_la_firma_valida_se_comprueba_con_el_custodio_sellado_y_sin_keyring(
    base: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    proveedor_ctl: ProveedorControlable,
) -> None:
    _juego(carpeta, reloj_worker)
    await _firmar(base, reloj_worker)
    proveedor_ctl.estado = "sealed"
    configure_keyring(None)

    salida = await _verificar(base, reloj_worker)

    assert salida.result == "ok" and (await _detalles(base))["firma_bus"] == 1
    with pytest.raises(Exception):  # noqa: B017 - sin keyring cargado
        current_keyring()


async def test_una_fila_de_otro_juego_no_cuenta_como_firma_de_este(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    juego = _juego(carpeta, reloj_worker)
    await _firmar(base, reloj_worker)
    async with base() as sesion:
        fila = (await sesion.scalars(select(BackupSignature))).one()
        sesion.add(
            BackupSignature(
                manifest_name="apex-20200101-000000",
                manifest_sha256="cd" * 32,
                manifest_created_at=juego.created_at,
                signature=fila.signature,
                key_id=fila.key_id,
                algorithm=fila.algorithm,
                payload_version=1,
                signed_at=juego.created_at,
                created_by=SYSTEM_USER_ID,
            )
        )
        await sesion.commit()

    salida = await _verificar(base, reloj_worker)

    assert salida.result == "ok" and (await _detalles(base))["firma_bus"] == 1
    assert _del_bus(alertas) == []


# Ausente -----------------------------------------------------------------------------------------


async def test_ausente_con_llave_alerta_y_no_cambia_el_estado(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    juego = _juego(carpeta, reloj_worker)

    salida = await _verificar(base, reloj_worker)

    detalles = await _detalles(base)
    assert salida.result == "ok" and detalles["firma_bus"] == 0
    (alerta,) = _del_bus(alertas)
    assert alerta[0] == ALERTA_AUSENTE
    assert set(alerta[1]) <= {"job", "result"} and alerta[1]["job"] == "backup_check"
    assert bus.digest(juego.latest.read_bytes()) not in repr(alerta)
    assert not any(c == "backup_unhealthy" for c in alertas.codigos)


async def test_ausente_sin_llave_solo_deja_el_detalle(
    base_sin_llave: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    alertas: GrabadoraDeAlertas,
) -> None:
    _juego(carpeta, reloj_worker)

    salida = await _verificar(base_sin_llave, reloj_worker)

    assert salida.result == "ok"
    assert (await _detalles(base_sin_llave))["firma_bus"] == 0
    assert _del_bus(alertas) == []


async def test_una_llave_decrypt_only_no_cuenta_como_llave_activa(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    _juego(carpeta, reloj_worker)
    async with base() as sesion:
        llave = (await sesion.scalars(select(CryptoKey).where(CryptoKey.data_class == CLASE))).one()
        llave.state = "decrypt_only"
        await sesion.commit()

    await _verificar(base, reloj_worker)

    assert _del_bus(alertas) == []


# Inválida ----------------------------------------------------------------------------------------


async def test_una_firma_invalida_vuelve_corrupt_el_juego(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    juego = _juego(carpeta, reloj_worker)
    await _sembrar_basura(base, juego)

    salida = await _verificar(base, reloj_worker)

    assert salida.result == "corrupt"
    assert (await _detalles(base))["firma_bus"] == 0
    assert ALERTA_AUSENTE not in alertas.codigos
    assert ("verify", "error") in await ops_de_firma(base, CLASE)


async def test_los_bytes_del_manifiesto_alterados_tras_firmar_dejan_de_coincidir(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    juego = _juego(carpeta, reloj_worker)
    await _firmar(base, reloj_worker)
    # Un manifiesto distinto (otra hora) tiene OTRO digest: no hay fila y la firma queda ausente.
    nuevo = make_backup_dir(
        carpeta, reloj_worker.now_utc() - timedelta(hours=1), sign=LLAVE_MINISIGN
    )

    salida = await _verificar(base, reloj_worker)

    assert nuevo.name != juego.name
    assert salida.result == "ok" and (await _detalles(base))["firma_bus"] == 0
    assert [c for c, _ in _del_bus(alertas)] == [ALERTA_AUSENTE]


# Sin BACKUP_SIGN_PUBKEY ---------------------------------------------------------------------------


async def test_sin_pubkey_la_firma_del_bus_se_comprueba_sobre_los_bytes_leidos(
    base: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    settings_prueba: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _juego(carpeta, reloj_worker)
    await _firmar(base, reloj_worker)
    ajustes = settings_prueba.model_copy(update={"BACKUP_DIR": carpeta, "BACKUP_SIGN_PUBKEY": None})
    monkeypatch.setattr(backup_check, "get_settings", lambda: ajustes)

    salida = await _verificar(base, reloj_worker)

    detalles = await _detalles(base)
    assert salida.result == "ok"
    assert detalles["firma_bus"] == 1 and detalles["firma_verificada"] == 0


# minisign mala: no se interpreta nada -------------------------------------------------------------


async def test_con_minisign_invalida_el_juego_es_corrupt_y_no_se_consulta_el_bus(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    make_backup_dir(carpeta, reloj_worker.now_utc(), sign=LLAVE_MINISIGN, tamper="signature")

    salida = await _verificar(base, reloj_worker)

    assert salida.result == "corrupt"
    assert "firma_bus" not in await _detalles(base)
    assert _del_bus(alertas) == []
