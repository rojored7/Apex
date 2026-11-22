"""Cifrar con una DEK `apxk1`, proceso NUEVO, descifrar (S10-K3, US-198 CA8; S10-D51).

El proceso de la prueba crea la fila `kem`, arranca con `CRYPTO_WRAP_ALG=ML-KEM-768` (las DEK nacen
`apxk1`), cifra un valor y confirma. Un subproceso sin ningún estado compartido (solo la base, la
KEK y el blob) carga el keyring desde cero y descifra: la lectura decide por la fila, nunca por la
variable. Nada del claro ni de las llaves viaja por la salida del subproceso: solo `OK`.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.cli import key_paths_in
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import bus, oplog
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.keyring import configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from app.core.crypto.types import install_crypto_type_listeners
from tests.crypto._kem import crear_kem
from tests.crypto._rotacion import _limpiar_rotacion

SRC = Path(__file__).resolve().parents[2] / "src"
CLAVE = "member.phone"
AAD = b"registro-de-prueba"
CLARO = b"3001234567"

_HIJO = r"""
import asyncio, json, os, sys
sys.path.insert(0, os.environ["APEX_SRC"])
from pathlib import Path
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.core.crypto import bus
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider

async def main() -> None:
    datos = json.loads(sys.stdin.read())
    proveedor = LocalFileProvider(Path(datos["kek"]), None)
    motor = create_async_engine(os.environ["APEX_DB"])
    try:
        async with async_sessionmaker(motor)() as sesion:
            keyring = Keyring()
            await keyring.load_all(sesion, lambda _n: proveedor)
            configure_keyring(keyring)
            claro = bus.decrypt(datos["blob"], datos["aad"].encode())
        assert claro == bytes.fromhex(datos["claro"])
        assert not any(k.purpose == "kem" for k in keyring.keys())
        print("OK")
    finally:
        await motor.dispose()

asyncio.run(main())
"""


@pytest.fixture
async def base_limpia(engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    install_crypto_type_listeners()
    oplog.install_oplog_listeners()
    configure_keyring(None)
    await _limpiar_rotacion(engine)
    try:
        yield engine
    finally:
        oplog.reset_buffer()
        configure_keyring(None)
        await _limpiar_rotacion(engine)


async def test_cifrar_con_dek_apxk1_proceso_nuevo_descifra(
    base_limpia: AsyncEngine,
    proveedor_local: LocalFileProvider,
    claves_prueba: Path,
    test_database_url: str,
) -> None:
    fabrica = async_sessionmaker(base_limpia, expire_on_commit=False)
    async with fabrica() as sesion:
        fila_kem, _semilla = await crear_kem(sesion, proveedor_local)
        await sesion.commit()
    with actor_scope(SYSTEM_USER_ID):
        async with fabrica() as sesion, sesion.begin():
            await ensure_keys(
                sesion, proveedor_local, lambda _n: proveedor_local, wrap_alg="ML-KEM-768"
            )
            blob = bus.encrypt(CLAVE, CLARO, AAD)
    async with fabrica() as sesion:
        filas = (
            await sesion.scalars(
                select(CryptoKey).where(CryptoKey.purpose.in_(("encrypt", "index")))
            )
        ).all()
        assert filas and {(f.wrap_algorithm, f.wrap_key_id) for f in filas} == {
            ("ML-KEM-768", fila_kem.id)
        }
    configure_keyring(None)  # este proceso olvida todo: solo queda lo que hay en la base

    entrada = json.dumps(
        {
            "kek": str(key_paths_in(claves_prueba).kek),
            "blob": blob,
            "aad": AAD.decode(),
            "claro": CLARO.hex(),
        }
    )
    entorno = {
        "APEX_SRC": str(SRC),
        "APEX_DB": test_database_url,
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
    }
    hijo = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-I", "-c", _HIJO],
        input=entrada,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert hijo.returncode == 0, hijo.stderr[-2000:]
    assert hijo.stdout.strip() == "OK"
    assert CLARO.decode() not in hijo.stdout + hijo.stderr
