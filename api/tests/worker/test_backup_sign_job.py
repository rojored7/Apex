"""Job `backup_sign`: firma por el bus el manifiesto que minisign ya verificó (S10-G2, US-196;
S10-D5, S10-D17, S10-D56). # Rojo G2

Se corre por `runner.run_job` con el `JobSpec` real de `JOBS` y commit real (`llaves_de_firma` con
la clase `backup.signature`). Contrato que fija el Rojo:
- registrado justo ANTES de `backup_check` (07:00, 300 s) con `crypto_classes = {backup.signature}`;
- firma el digest de los bytes EXACTOS de `latest.json` que `verified_manifest_bytes` leyó (con
  `BACKUP_SIGN_PUBKEY`); la firma se guarda en la base y el job NO escribe en `backups`;
- idempotente: la segunda corrida con el mismo manifiesto da `nada_nuevo = 1`;
- sin manifiesto, sin `BACKUP_SIGN_PUBKEY` o con minisign inválida: no firma y devuelve `ok` con
  `omitida = 1` (esa alarma es de `backup_check`);
- custodio sellado: `RETRY_WAITS_S = (2, 4, 8)`, `ok = False`, `reintentos = 3`, `sellado = 1` y
  `alert("backup_sign_failed", job, result, error_type, attempts=4)`;
- otro `CryptoError` (sin llave de firma): sin reintento (`attempts = 1`);
- `details` solo enteros de `DETAIL_KEYS`; alertas y logs sin firmas ni digests;
- el keyring que carga contiene solo `backup.signature` y no abre ninguna DEK.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.backup_sign import BackupSignature
from app.core.clock import FrozenClock
from app.core.config import Settings
from app.core.crypto import bus, recovery
from app.core.crypto.keyring import configure_keyring, current_keyring
from app.core.crypto.local_provider import LocalFileProvider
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
from tests.factories.minisign_signer import SigningKey, make_signing_key

__all__ = ["alertas", "estado_de_recovery_limpio", "proveedor_ctl"]

pytestmark = pytest.mark.usefixtures("estado_de_recovery_limpio")

Fabrica = async_sessionmaker[AsyncSession]
CLASE = "backup.signature"
LLAVE_MINISIGN = make_signing_key(41)
SPEC = next((s for s in JOBS if s.name == "backup_sign"), None)


class EsperaFalsa:
    """Sustituye `backup_sign.sleep`: anota las esperas."""

    def __init__(self) -> None:
        self.esperas: list[float] = []

    async def __call__(self, segundos: float) -> None:
        self.esperas.append(segundos)


@pytest.fixture
def espera_falsa(monkeypatch: pytest.MonkeyPatch) -> EsperaFalsa:
    falsa = EsperaFalsa()
    monkeypatch.setattr(backup_sign, "sleep", falsa)
    return falsa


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
def sin_pubkey(carpeta: Path, settings_prueba: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    ajustes = settings_prueba.model_copy(update={"BACKUP_DIR": carpeta, "BACKUP_SIGN_PUBKEY": None})
    monkeypatch.setattr(backup_sign, "get_settings", lambda: ajustes)


@pytest.fixture
def custodio_sellado(proveedor_ctl: ProveedorControlable) -> ProveedorControlable:
    proveedor_ctl.estado = "sealed"
    configure_keyring(None)
    recovery.reset()
    return proveedor_ctl


@pytest.fixture
async def base(
    session_factory: Fabrica, engine: AsyncEngine, proveedor_local: LocalFileProvider
) -> AsyncIterator[Fabrica]:
    async with llaves_de_firma(engine, proveedor_local, data_class=CLASE):
        yield session_factory


async def _correr(fabrica: Fabrica, reloj: FrozenClock) -> runner.JobOutcome:
    assert SPEC is not None, "backup_sign no está en JOBS"
    return await runner.run_job(SPEC, clock=reloj, session_factory=fabrica)


async def _detalles(fabrica: Fabrica) -> dict[str, Any]:
    async with fabrica() as sesion:
        fila = await last_run(sesion, "backup_sign")
    assert fila is not None
    return {k: v for k, v in fila.details.items() if k != "attempts"}


async def _filas(fabrica: Fabrica) -> list[BackupSignature]:
    async with fabrica() as sesion:
        return list((await sesion.scalars(select(BackupSignature))).all())


def _huella(carpeta: Path) -> dict[str, str]:
    return {p.name: bus.digest(p.read_bytes()) for p in sorted(carpeta.iterdir()) if p.is_file()}


def _del_job(alertas: GrabadoraDeAlertas) -> list[tuple[str, dict[str, object]]]:
    return [(c, x) for c, x in alertas.enviadas if c.startswith("backup_")]


def _manifiesto(carpeta: Path, reloj: FrozenClock, **kw: Any) -> Any:
    firma: SigningKey = LLAVE_MINISIGN
    return make_backup_dir(carpeta, reloj.now_utc(), sign=firma, **kw)


# Registro ----------------------------------------------------------------------------------------


def test_backup_sign_esta_registrado_justo_antes_de_backup_check() -> None:
    assert SPEC is not None and SPEC.run is backup_sign.run
    assert (SPEC.hour, SPEC.minute, SPEC.timeout_s) == (7, 0, 300)
    assert backup_sign.NAME == "backup_sign"
    assert backup_sign.CRYPTO_CLASSES == frozenset({CLASE})
    assert SPEC.crypto_classes == frozenset({CLASE})
    assert backup_sign.RETRY_WAITS_S == (2, 4, 8)
    assert backup_sign.ATTEMPT_TIMEOUT_S <= 10
    nombres = [s.name for s in JOBS]
    assert nombres.index("backup_sign") + 1 == nombres.index("backup_check")


def test_omitida_es_una_clave_entera_de_details() -> None:
    assert "omitida" in DETAIL_KEYS


# Firmar ------------------------------------------------------------------------------------------


async def test_firma_el_digest_de_los_bytes_exactos_de_latest_json(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    juego = _manifiesto(carpeta, reloj_worker)

    salida = await _correr(base, reloj_worker)

    assert salida.result == "ok"
    (fila,) = await _filas(base)
    assert fila.manifest_sha256 == bus.digest(juego.latest.read_bytes())
    assert fila.manifest_name == juego.name and fila.algorithm == "ML-DSA-65"
    assert fila.manifest_created_at is not None and fila.created_by is not None
    detalles = await _detalles(base)
    assert detalles["firmadas"] == 1 and detalles.get("omitida", 0) == 0
    assert set(detalles) <= DETAIL_KEYS and all(type(v) is int for v in detalles.values())
    assert _del_job(alertas) == []
    assert ("sign", "ok") in await ops_de_firma(base, CLASE)


async def test_no_escribe_nada_en_la_carpeta_de_respaldos(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    _manifiesto(carpeta, reloj_worker)
    antes = _huella(carpeta)

    await _correr(base, reloj_worker)

    assert _huella(carpeta) == antes


async def test_dos_corridas_con_el_mismo_manifiesto_no_duplican_la_firma(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    _manifiesto(carpeta, reloj_worker)
    await _correr(base, reloj_worker)

    segunda = await _correr(base, reloj_worker)

    detalles = await _detalles(base)
    assert segunda.result == "ok"
    assert detalles["nada_nuevo"] == 1 and detalles.get("firmadas", 0) == 0
    assert len(await _filas(base)) == 1


async def test_un_manifiesto_nuevo_da_una_segunda_fila(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    _manifiesto(carpeta, reloj_worker)
    await _correr(base, reloj_worker)
    _manifiesto(carpeta, reloj_worker, created_at=reloj_worker.now_utc() - timedelta(hours=1))

    await _correr(base, reloj_worker)

    assert len(await _filas(base)) == 2


async def test_el_keyring_del_job_contiene_solo_backup_signature_y_no_abre_ninguna_dek(
    base: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    proveedor_ctl: ProveedorControlable,
) -> None:
    _manifiesto(carpeta, reloj_worker)

    await _correr(base, reloj_worker)

    assert {llave.data_class for llave in current_keyring().keys()} == {CLASE}
    assert proveedor_ctl.unwrap_calls == 0


# No firma (omitida) ------------------------------------------------------------------------------


async def test_sin_manifiesto_no_firma_y_no_falla(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    salida = await _correr(base, reloj_worker)

    assert salida.result == "ok"
    assert (await _detalles(base))["omitida"] == 1
    assert await _filas(base) == [] and _del_job(alertas) == []


async def test_con_minisign_invalida_no_firma_y_deja_la_alarma_a_backup_check(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path, alertas: GrabadoraDeAlertas
) -> None:
    _manifiesto(carpeta, reloj_worker, tamper="signature")

    salida = await _correr(base, reloj_worker)

    assert salida.result == "ok"
    assert (await _detalles(base))["omitida"] == 1
    assert await _filas(base) == [] and _del_job(alertas) == []


async def test_con_el_manifiesto_alterado_despues_de_firmar_no_firma(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    juego = _manifiesto(carpeta, reloj_worker)
    juego.latest.write_bytes(juego.latest.read_bytes() + b"\n")

    await _correr(base, reloj_worker)

    assert (await _detalles(base))["omitida"] == 1 and await _filas(base) == []


@pytest.mark.usefixtures("sin_pubkey")
async def test_sin_la_llave_publica_de_minisign_no_hay_con_que_verificar_y_no_firma(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    _manifiesto(carpeta, reloj_worker)

    salida = await _correr(base, reloj_worker)

    assert salida.result == "ok"
    assert (await _detalles(base))["omitida"] == 1 and await _filas(base) == []


async def test_un_manifiesto_con_nombre_fuera_de_patron_no_firma(
    base: Fabrica, reloj_worker: FrozenClock, carpeta: Path
) -> None:
    _manifiesto(carpeta, reloj_worker, prefix="otro")

    await _correr(base, reloj_worker)

    assert (await _detalles(base))["omitida"] == 1 and await _filas(base) == []


# Custodio sellado --------------------------------------------------------------------------------


async def test_con_el_custodio_sellado_reintenta_2_4_8_y_falla_sin_firmar(
    base: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    espera_falsa: EsperaFalsa,
    alertas: GrabadoraDeAlertas,
    custodio_sellado: ProveedorControlable,
) -> None:
    juego = _manifiesto(carpeta, reloj_worker)

    salida = await _correr(base, reloj_worker)

    detalles = await _detalles(base)
    assert salida.result == "error"
    assert espera_falsa.esperas == [2, 4, 8]
    assert (detalles["reintentos"], detalles["sellado"]) == (3, 1)
    assert await _filas(base) == []
    (codigo, contexto) = _del_job(alertas)[0]
    assert codigo == "backup_sign_failed" and len(_del_job(alertas)) == 1
    assert contexto["job"] == "backup_sign" and contexto["attempts"] == 4
    assert contexto["error_type"] == "crypto_unavailable"
    assert bus.digest(juego.latest.read_bytes()) not in repr(contexto)


async def test_si_el_custodio_se_desella_a_mitad_firma_en_el_reintento(
    base: Fabrica,
    reloj_worker: FrozenClock,
    carpeta: Path,
    alertas: GrabadoraDeAlertas,
    custodio_sellado: ProveedorControlable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _manifiesto(carpeta, reloj_worker)

    async def desellar(_segundos: float) -> None:
        custodio_sellado.estado = "ok"

    monkeypatch.setattr(backup_sign, "sleep", desellar)

    salida = await _correr(base, reloj_worker)

    assert salida.result == "ok" and len(await _filas(base)) == 1
    detalles = await _detalles(base)
    assert detalles["firmadas"] == 1 and detalles["reintentos"] == 1
    assert _del_job(alertas) == []


async def test_sin_llave_de_firma_falla_sin_reintento(
    session_factory: Fabrica,
    engine: AsyncEngine,
    proveedor_local: LocalFileProvider,
    reloj_worker: FrozenClock,
    carpeta: Path,
    espera_falsa: EsperaFalsa,
    alertas: GrabadoraDeAlertas,
) -> None:
    _manifiesto(carpeta, reloj_worker)
    async with llaves_de_firma(engine, proveedor_local, con_fila_sign=False):
        salida = await _correr(session_factory, reloj_worker)

        assert salida.result == "error"
        assert espera_falsa.esperas == []
        (codigo, contexto) = _del_job(alertas)[0]
        assert codigo == "backup_sign_failed" and contexto["attempts"] == 1
        async with session_factory() as sesion:
            total = await sesion.scalar(select(func.count()).select_from(BackupSignature))
        assert total == 0
