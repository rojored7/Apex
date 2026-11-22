"""`init-keys --data-class key.wrap [--as]` crea la fila `kem` (S10-K2, US-198; S10-D50). Rojo K2.

La clase `key.wrap` no cifra ni firma: su única fila es la `kem` (`purpose = 'kem'`, `ML-KEM-768`),
con la pública (1.184 bytes en base64) derivada de la semilla y la semilla envuelta con la KEK del
proveedor vigente, ATADA a su fila: el texto claro es `id (16 bytes) || semilla (64)` y la apertura
compara ese id (S10-D91). Idempotente, auditada sin material y sin `crypto_ops` de la clase.
"""

from __future__ import annotations

import base64
from typing import Any
from uuid import UUID

import pytest
from click.testing import Result
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli import app
from app.core.audit import AuditEntry
from app.core.config import Settings
from app.core.crypto import kem
from app.core.crypto.envelope import Unwrapper
from app.core.crypto.errors import CryptoError
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from tests.cli._apoyo import correr
from tests.cli._apoyo_firma import admin, sin_fila_sign

__all__ = ["admin", "sin_fila_sign"]

pytestmark = pytest.mark.usefixtures("reloj")
Fabrica = async_sessionmaker[AsyncSession]


def _crear(settings: Settings, mp: pytest.MonkeyPatch, *args: str, env: Any = "dev") -> Result:
    return correr(app, ["init-keys", "--data-class", *args], env, base=settings, monkeypatch=mp)


async def _kems(fabrica: Fabrica) -> list[CryptoKey]:
    async with fabrica() as sesion:
        filas = await sesion.scalars(select(CryptoKey).where(CryptoKey.purpose == "kem"))
        return list(filas)


async def test_crea_la_fila_kem_con_la_publica_derivada_y_la_semilla_atada_a_su_id(
    settings_prueba: Settings,
    sin_fila_sign: Fabrica,
    proveedor_local: LocalFileProvider,
    admin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resultado = _crear(settings_prueba, monkeypatch, "key.wrap", "--as", admin.email)

    assert resultado.exit_code == 0, resultado.output
    assert not isinstance(resultado.exception, NotImplementedError)
    (fila,) = await _kems(sin_fila_sign)
    assert (fila.data_class, fila.version, fila.state) == ("key.wrap", 1, "active")
    assert (fila.algorithm, fila.provider) == ("ML-KEM-768", "local")
    assert (fila.wrap_algorithm, fila.wrap_key_id) == ("A256GCMKW", None)
    assert fila.public_key is not None and len(base64.b64decode(fila.public_key)) == 1184
    semilla = await Unwrapper(lambda _n: proveedor_local).open_kem_seed(fila)
    assert isinstance(semilla, bytearray) and len(semilla) == kem.SEED_LEN
    assert kem.public_from_seed(semilla) == fila.public_key
    assert fila.public_key not in resultado.output
    assert "local" in resultado.output and "ML-KEM-768" in resultado.output


async def test_la_semilla_envuelta_para_otra_fila_no_abre(
    settings_prueba: Settings,
    sin_fila_sign: Fabrica,
    proveedor_local: LocalFileProvider,
    admin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S10-D91: copiar el `wrapped_material` de una `kem` a otra fila no la abre."""
    assert _crear(settings_prueba, monkeypatch, "key.wrap", "--as", admin.email).exit_code == 0
    (fila,) = await _kems(sin_fila_sign)
    ajena = CryptoKey(
        id=UUID(int=7),
        purpose="kem",
        data_class="key.wrap",
        algorithm="ML-KEM-768",
        provider=fila.provider,
        version=2,
        state="decrypt_only",
        wrapped_material=fila.wrapped_material,
        wrap_algorithm=fila.wrap_algorithm,
        public_key=fila.public_key,
    )
    with pytest.raises(CryptoError) as error:
        await Unwrapper(lambda _n: proveedor_local).open_kem_seed(ajena)
    assert error.value.code == "unwrap_failed"


async def test_la_segunda_corrida_dice_ya_existe_y_no_escribe(
    settings_prueba: Settings, sin_fila_sign: Fabrica, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _crear(settings_prueba, monkeypatch, "key.wrap", "--as", admin.email)
    (primera,) = await _kems(sin_fila_sign)

    segunda = _crear(settings_prueba, monkeypatch, "key.wrap", "--as", admin.email)

    assert segunda.exit_code == 0, segunda.output
    assert "ya existe" in segunda.output
    (misma,) = await _kems(sin_fila_sign)
    assert misma.id == primera.id and misma.wrapped_material == primera.wrapped_material


async def test_audita_un_insert_sin_material_y_no_escribe_crypto_ops_de_la_clase(
    settings_prueba: Settings, sin_fila_sign: Fabrica, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    resultado = _crear(settings_prueba, monkeypatch, "key.wrap", "--as", admin.email)

    assert resultado.exit_code == 0, resultado.output
    (fila,) = await _kems(sin_fila_sign)
    async with sin_fila_sign() as sesion:
        (entrada,) = (
            await sesion.scalars(
                select(AuditEntry).where(
                    AuditEntry.action == "insert", AuditEntry.record_id == fila.id
                )
            )
        ).all()
        ops = await sesion.scalar(
            text("SELECT count(*) FROM crypto.crypto_ops WHERE data_class = 'key.wrap'")
        )
    assert entrada.user_id == admin.id and entrada.table_name == "crypto.crypto_keys"
    assert "wrapped_material" not in (entrada.after or {})
    assert "public_key" not in (entrada.after or {})
    assert ops == 0


async def test_algorithm_no_vale_para_la_kem(
    settings_prueba: Settings, sin_fila_sign: Fabrica, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    resultado = _crear(
        settings_prueba, monkeypatch, "key.wrap", "--algorithm", "Ed25519", "--as", admin.email
    )
    assert resultado.exit_code == 2, resultado.output
    assert await _kems(sin_fila_sign) == []


def test_el_rechazo_previo_acepta_key_wrap_y_sigue_rechazando_lo_demas() -> None:
    from app.cli_ops.keys_data_class import data_class_error

    assert data_class_error("key.wrap") is None
    assert data_class_error("kek.backup") is not None


async def test_en_produccion_exige_as(
    settings_prueba: Settings, sin_fila_sign: Fabrica, monkeypatch: pytest.MonkeyPatch
) -> None:
    resultado = _crear(settings_prueba, monkeypatch, "key.wrap", env="production")
    assert resultado.exit_code == 2, resultado.output
    assert await _kems(sin_fila_sign) == []
