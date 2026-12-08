"""`sign-backup` y `verify-backup` (S10-G3, US-196; S10-D5, S10-D17, S10-D56; ADR-008). # Rojo G3

Por la CLI real (`CliRunner`) con commit real y una carpeta de respaldos temporal. `--manifest` es
la ruta de un `latest.json` (su `.minisig` va al lado); por omisión `BACKUP_DIR/latest.json`.
Contrato (stdout y stderr juntos en `.output`):
- `sign-backup`: 0 firmó o no había novedades (segunda corrida: una sola fila); 1 si minisign no
  avala el manifiesto o la firma falla; 2 con el custodio sellado («desellar OpenBao»), sin
  `BACKUP_SIGN_PUBKEY`, con un `--manifest` que no se llama `latest.json` o, con
  `ENV=production`, sin `--as`. No escribe en la carpeta de respaldos y nunca imprime firmas ni
  digests;
- `verify-backup` (solo lectura; no necesita keyring ni custodio): 0 si minisign, los digests de
  los archivos y la firma del bus son válidos; 1 si algo no verifica (minisign mala, archivo
  alterado, firma del bus inválida); 3 si minisign y digests están bien y no hay fila de firma del
  bus (lo esperado tras restaurar el respaldo N: su firma quedó en el N+1); 2 sin llave pública.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from click.testing import Result
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.cli import app
from app.core.backup_sign import BackupSignature
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID
from app.core.crypto import bus
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from app.core.crypto.signature import format_signature
from tests.cli._apoyo import correr
from tests.cli._apoyo_firma import admin, con_proveedor
from tests.core._cripto_apoyo import proveedor_ctl
from tests.factories.backup import BackupSet, make_backup_dir
from tests.factories.fake_provider import ProveedorControlable
from tests.factories.firma_real import llaves_de_firma, ops_de_firma
from tests.factories.minisign_signer import make_signing_key

__all__ = ["admin", "proveedor_ctl"]

pytestmark = pytest.mark.usefixtures("reloj")
Fabrica = async_sessionmaker[AsyncSession]
CLASE = "backup.signature"
LLAVE = make_signing_key(47)
SELLADO = "desellar OpenBao"
SECRETO_DEL_PROVEEDOR = "https://openbao.interno:8200 token=s.NoDebeSalir"


@pytest.fixture(autouse=True)
def _proveedor(monkeypatch: pytest.MonkeyPatch, proveedor_ctl: ProveedorControlable) -> None:
    con_proveedor(monkeypatch, proveedor_ctl)


@pytest.fixture
async def firma_lista(
    limpiar_demo: Fabrica, engine: AsyncEngine, proveedor_local: LocalFileProvider
) -> AsyncIterator[Fabrica]:
    async with llaves_de_firma(engine, proveedor_local, data_class=CLASE) as fabrica:
        yield fabrica


@pytest.fixture
def carpeta(tmp_path: Path) -> Path:
    destino = tmp_path / "backups"
    destino.mkdir()
    return destino


def _juego(carpeta: Path, **kw: Any) -> BackupSet:
    from datetime import UTC, datetime

    return make_backup_dir(carpeta, datetime.now(UTC), sign=LLAVE, **kw)


def _ajustes(base: Settings, carpeta: Path, pubkey: str | None = LLAVE.pubkey) -> Settings:
    return base.model_copy(update={"BACKUP_DIR": carpeta, "BACKUP_SIGN_PUBKEY": pubkey})


def _firmar(
    base: Settings, monkeypatch: pytest.MonkeyPatch, carpeta: Path, *args: str, env: Any = "dev"
) -> Result:
    return correr(
        app, ["sign-backup", *args], env, base=_ajustes(base, carpeta), monkeypatch=monkeypatch
    )


def _verificar(
    base: Settings,
    monkeypatch: pytest.MonkeyPatch,
    carpeta: Path,
    *args: str,
    pubkey: str | None = LLAVE.pubkey,
) -> Result:
    return correr(
        app,
        ["verify-backup", *args],
        "dev",
        base=_ajustes(base, carpeta, pubkey),
        monkeypatch=monkeypatch,
    )


async def _filas(fabrica: Fabrica) -> list[BackupSignature]:
    async with fabrica() as sesion:
        return list((await sesion.scalars(select(BackupSignature))).all())


def _huella(carpeta: Path) -> dict[str, str]:
    return {p.name: bus.digest(p.read_bytes()) for p in sorted(carpeta.iterdir()) if p.is_file()}


def _sin_secretos(salida: str, juego: BackupSet, filas: list[BackupSignature]) -> None:
    assert "apx1." not in salida and bus.digest(juego.latest.read_bytes()) not in salida
    assert all(f.signature not in salida for f in filas)


async def _sembrar_invalida(fabrica: Fabrica, juego: BackupSet) -> None:
    """Una fila de la llave activa para el digest del manifiesto cuya firma NO verifica."""
    async with fabrica() as sesion:
        llave = (await sesion.scalars(select(CryptoKey).where(CryptoKey.data_class == CLASE))).one()
        sesion.add(
            BackupSignature(
                manifest_name=juego.name,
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


# sign-backup -------------------------------------------------------------------------------------


async def test_firma_el_manifiesto_y_sale_0_sin_imprimir_firma_ni_digest(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    antes = _huella(carpeta)

    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    filas = await _filas(firma_lista)
    assert resultado.exit_code == 0, resultado.output
    assert len(filas) == 1 and filas[0].manifest_name == juego.name
    assert filas[0].manifest_sha256 == bus.digest(juego.latest.read_bytes())
    assert "sign-backup:" in resultado.output
    _sin_secretos(resultado.output, juego, filas)
    assert _huella(carpeta) == antes
    assert ("sign", "ok") in await ops_de_firma(firma_lista, CLASE)


async def test_la_segunda_corrida_no_agrega_otra_fila(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)

    segunda = _firmar(settings_prueba, monkeypatch, carpeta)

    assert segunda.exit_code == 0, segunda.output
    assert len(await _filas(firma_lista)) == 1


async def test_con_manifest_explicito_firma_ese_archivo(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)

    resultado = _firmar(settings_prueba, monkeypatch, carpeta, "--manifest", str(juego.latest))

    assert resultado.exit_code == 0, resultado.output
    assert len(await _filas(firma_lista)) == 1


async def test_una_firma_previa_invalida_de_la_misma_llave_sale_1_y_no_dice_sin_novedades(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Revisión de seguridad G3: `nothing_new` por una fila inválida no puede salir con 0."""
    juego = _juego(carpeta)
    await _sembrar_invalida(firma_lista, juego)

    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output
    assert "sin novedades" not in resultado.output
    assert len(await _filas(firma_lista)) == 1


async def test_con_minisign_invalida_sale_1_y_no_firma(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta, tamper="signature")

    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output
    assert "sign-backup:" in resultado.output
    assert await _filas(firma_lista) == []


async def test_sin_manifiesto_sale_1_y_no_firma(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output
    assert await _filas(firma_lista) == []


async def test_sin_llave_publica_sale_2(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta)
    ajustes = _ajustes(settings_prueba, carpeta, None)

    resultado = correr(app, ["sign-backup"], "dev", base=ajustes, monkeypatch=monkeypatch)

    assert resultado.exit_code == 2, resultado.output
    assert "BACKUP_SIGN_PUBKEY" in resultado.output
    assert await _filas(firma_lista) == []


async def test_un_manifest_que_no_se_llama_latest_json_sale_2(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    otro = carpeta / "otro.json"
    otro.write_bytes(juego.latest.read_bytes())

    resultado = _firmar(settings_prueba, monkeypatch, carpeta, "--manifest", str(otro))

    assert resultado.exit_code == 2, resultado.output
    assert await _filas(firma_lista) == []


async def test_si_la_firma_falla_sale_1_sin_texto_del_proveedor(
    settings_prueba: Settings,
    firma_lista: Fabrica,
    carpeta: Path,
    proveedor_ctl: ProveedorControlable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def explota(key_ref: str, data: bytes) -> bytes:
        raise RuntimeError(SECRETO_DEL_PROVEEDOR)

    monkeypatch.setattr(proveedor_ctl, "sign", explota)
    con_proveedor(monkeypatch, proveedor_ctl)
    _juego(carpeta)

    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output
    assert "NoDebeSalir" not in resultado.output and "openbao.interno" not in resultado.output
    assert await _filas(firma_lista) == []


async def test_con_el_custodio_sellado_sale_2_y_dice_desellar_openbao(
    settings_prueba: Settings,
    firma_lista: Fabrica,
    carpeta: Path,
    proveedor_ctl: ProveedorControlable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proveedor_ctl.estado = "sealed"
    con_proveedor(monkeypatch, proveedor_ctl)
    _juego(carpeta)

    resultado = _firmar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 2, resultado.output
    assert SELLADO in resultado.output
    assert await _filas(firma_lista) == []


async def test_en_produccion_sin_as_sale_2_y_con_as_firma(
    settings_prueba: Settings,
    firma_lista: Fabrica,
    carpeta: Path,
    admin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _juego(carpeta)

    sin = _firmar(settings_prueba, monkeypatch, carpeta, env="production")
    con = _firmar(settings_prueba, monkeypatch, carpeta, "--as", admin.email, env="production")

    assert sin.exit_code == 2 and "--as <correo> es obligatorio con ENV=production" in sin.output
    assert con.exit_code == 0, con.output
    assert len(await _filas(firma_lista)) == 1


# verify-backup -----------------------------------------------------------------------------------


async def test_verify_todo_valido_sale_0(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 0, resultado.output
    assert "verify-backup:" in resultado.output
    _sin_secretos(resultado.output, juego, await _filas(firma_lista))
    assert ("verify", "ok") in await ops_de_firma(firma_lista, CLASE)


async def test_verify_muestra_id_fecha_y_creador_de_la_llave_que_verifico(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SEC-L3 (V7, S10-D106): el operador ve CUÁL llave de `backup.signature` avaló la firma."""
    _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)
    async with firma_lista() as sesion:
        llave = (await sesion.scalars(select(CryptoKey).where(CryptoKey.data_class == CLASE))).one()
        llave_id, creada = llave.id, llave.created_at

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 0, resultado.output
    assert f"llave={llave_id}" in resultado.output
    assert f"creada={creada.astimezone(UTC).isoformat(timespec='seconds')}" in resultado.output
    assert "creador=sistema" in resultado.output


def test_el_creador_de_la_llave_sale_como_sistema_o_con_su_id_nunca_con_el_correo() -> None:
    """Revisión V7: el correo es dato personal; solo `sistema` o el id del usuario."""
    from app.cli_ops.backup_verify import creator_label

    quien = uuid4()
    assert creator_label(SYSTEM_USER_ID) == "sistema"
    assert creator_label(quien) == str(quien)


async def test_verify_sin_fila_de_firma_del_bus_sale_3(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta)

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 3, resultado.output
    assert "verify-backup:" in resultado.output


async def test_verify_con_un_archivo_alterado_sale_1_aunque_la_firma_del_bus_valga(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)
    (carpeta / juego.db_file).write_bytes(b"alterado" * 20)

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output


async def test_verify_con_un_archivo_ausente_sale_1(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)
    (carpeta / juego.uploads_file).unlink()

    assert _verificar(settings_prueba, monkeypatch, carpeta).exit_code == 1


async def test_verify_con_minisign_invalida_sale_1(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta, tamper="signature")

    assert _verificar(settings_prueba, monkeypatch, carpeta).exit_code == 1


async def test_verify_con_una_firma_del_bus_invalida_sale_1(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juego = _juego(carpeta)
    await _sembrar_invalida(firma_lista, juego)

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 1, resultado.output
    assert ("verify", "error") in await ops_de_firma(firma_lista, CLASE)


async def test_verify_sin_llave_publica_sale_2(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta)

    resultado = _verificar(settings_prueba, monkeypatch, carpeta, pubkey=None)

    assert resultado.exit_code == 2, resultado.output
    assert "BACKUP_SIGN_PUBKEY" in resultado.output


async def test_verify_funciona_con_el_custodio_sellado_y_no_carga_keyring(
    settings_prueba: Settings,
    firma_lista: Fabrica,
    carpeta: Path,
    proveedor_ctl: ProveedorControlable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)
    proveedor_ctl.estado = "sealed"
    abiertas = proveedor_ctl.unwrap_calls

    resultado = _verificar(settings_prueba, monkeypatch, carpeta)

    assert resultado.exit_code == 0, resultado.output
    assert proveedor_ctl.unwrap_calls == abiertas


async def test_verify_no_escribe_en_la_carpeta_ni_agrega_filas(
    settings_prueba: Settings, firma_lista: Fabrica, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _juego(carpeta)
    _firmar(settings_prueba, monkeypatch, carpeta)
    antes, filas = _huella(carpeta), len(await _filas(firma_lista))

    _verificar(settings_prueba, monkeypatch, carpeta)

    assert _huella(carpeta) == antes and len(await _filas(firma_lista)) == filas
