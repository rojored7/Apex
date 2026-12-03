"""Proceso hijo de `test_rewrap_process_death.py` (S10-R2; S10-D54): un proceso REAL, no un hilo.

Se lanza con `python -m tests.crypto._rewrap_child <modo> <pedido.json>`; la URL de la base va en
`REWRAP_CHILD_DATABASE_URL` (nunca en la línea de comandos). Modos:

- `reenvolver`: `rewrap_keys` hacia ML-KEM-768 bajo el candado de la KEK, igual que el comando. Con
  `muerte` en el pedido, el destino envuelto hace `os._exit(1)` al llegar a la llave `tras + 1`:
  `antes` (sin sellar) o `despues_de_sellar` (con la respuesta del destino ya en mano y antes del
  `COMMIT` de esa llave).
- `leer`: proceso NUEVO que carga el keyring (con `clases = worker` solo las de `notify`) y
  descifra los blobs del pedido. Cada resultado sale como `nombre=ok`; nada en claro.

La guarda de base (`rewrap.database_error`, S10-D3) corre ANTES de cargar llaves y la bandera de la
guía no existe aquí: una base que no es de prueba sale con 2.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import db
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import migration, oplog, rewrap, rotation
from app.core.crypto.bus import aad_for, decrypt
from app.core.crypto.envelope import Envelope, Sealed
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.provider import KeyProvider
from app.core.crypto.types import install_crypto_type_listeners

SALIDA_DE_LA_GUARDA = 2
MUERTE = 77


def _morir(donde: str) -> None:
    print(f"MUERE {donde}", flush=True)
    os._exit(MUERTE)


class DestinoQueMuere:
    """Envuelve el destino: en la llave `tras + 1` el proceso muere antes o después de sellar."""

    def __init__(self, interno: Envelope, tras: int, momento: str, cuenta: dict[str, int]) -> None:
        self._interno, self._tras, self._momento, self._cuenta = interno, tras, momento, cuenta

    async def seal(self, dek: bytes | bytearray, *, key_id: UUID) -> Sealed:
        self._cuenta["n"] += 1
        le_toca = self._cuenta["n"] > self._tras
        if le_toca and self._momento == "antes":
            _morir("antes_de_sellar")
        sellada = await self._interno.seal(dek, key_id=key_id)
        if le_toca and self._momento == "despues_de_sellar":
            _morir("despues_de_sellar")
        return sellada

    async def open(self, material: bytes, *, key_id: UUID) -> bytes:
        return await self._interno.open(material, key_id=key_id)


def _armar_muerte(muerte: dict[str, Any]) -> None:
    """Parchea `rewrap._reenvoltura` SOLO en este proceso: el destino pasa por `DestinoQueMuere`."""
    original, cuenta = rewrap._reenvoltura, {"n": 0}

    def con_muerte(*args: Any, **kwargs: Any) -> migration.Reenvoltura:
        base = original(*args, **kwargs)
        return replace(
            base,
            destino=lambda fila: DestinoQueMuere(
                base.destino(fila), int(muerte["tras"]), str(muerte["momento"]), cuenta
            ),
        )

    rewrap._reenvoltura = con_muerte  # type: ignore[assignment]


def _proveedor(pedido: dict[str, Any]) -> LocalFileProvider:
    return LocalFileProvider(Path(pedido["kek"]), None)


def _resolver(proveedor: KeyProvider) -> Any:
    def resolver(nombre: str) -> KeyProvider:
        if nombre != "local":
            raise CryptoError("kek_missing", "este hijo solo tiene el proveedor local")
        return proveedor

    return resolver


async def _guarda(pedido: dict[str, Any], fabrica: async_sessionmaker[AsyncSession]) -> str | None:
    async with fabrica() as session, session.begin():
        nombre = pedido.get("nombre_simulado") or await rewrap.current_database(session)
    rechazo = rewrap.database_error(nombre, allow_real=False)
    if rechazo is not None:
        print(rechazo, flush=True)
        return None
    print(f"base={nombre}", flush=True)
    return nombre


async def _reenvolver(pedido: dict[str, Any], fabrica: async_sessionmaker[AsyncSession]) -> int:
    if pedido.get("muerte"):
        _armar_muerte(pedido["muerte"])
    resolver = _resolver(_proveedor(pedido))
    with actor_scope(SYSTEM_USER_ID):
        async with rotation.kek_lock(fabrica):
            resultado = await rewrap.rewrap_keys(
                fabrica, target=rewrap.KEM_ALGORITHM, resolver=resolver, actor=SYSTEM_USER_ID
            )
    print(f"hecho={resultado.done}/{resultado.total} error={resultado.error}", flush=True)
    return 0 if resultado.error is None and resultado.failed_key_id is None else 1


async def _cargar(
    pedido: dict[str, Any], fabrica: async_sessionmaker[AsyncSession]
) -> tuple[Keyring, int]:
    clases = None
    if pedido["clases"] == "worker":
        from app.worker.runtime import worker_crypto_classes

        clases = worker_crypto_classes()
    keyring = Keyring()
    async with fabrica() as session, session.begin():
        with actor_scope(SYSTEM_USER_ID):
            await keyring.load_all(session, _resolver(_proveedor(pedido)), classes=clases)
    configure_keyring(keyring)
    return keyring, len(keyring.keys())


def _descifra(blob: str, aad: str, esperado: str) -> bool:
    return decrypt(blob, aad_for(UUID(aad))).decode("utf-8") == esperado


def _no_cargada(blob: str, aad: str) -> bool:
    try:
        decrypt(blob, aad_for(UUID(aad)))
    except CryptoError as error:
        return error.code == "key_missing"
    return False


async def _leer(pedido: dict[str, Any], fabrica: async_sessionmaker[AsyncSession]) -> int:
    _, cargadas = await _cargar(pedido, fabrica)
    print(f"llaves={cargadas}", flush=True)
    bien = True
    for nombre, (blob, aad, esperado) in pedido["lecturas"].items():
        ok = _descifra(blob, aad, esperado)
        bien &= ok
        print(f"{nombre}={'ok' if ok else 'mal'}", flush=True)
    for nombre, (blob, aad) in pedido.get("fuera", {}).items():
        ok = _no_cargada(blob, aad)
        bien &= ok
        print(f"{nombre}_fuera={'ok' if ok else 'mal'}", flush=True)
    return 0 if bien else 1


async def _principal(modo: str, pedido: dict[str, Any]) -> int:
    motor = create_async_engine(os.environ["REWRAP_CHILD_DATABASE_URL"], hide_parameters=True)
    db.configure_engine(motor)
    install_crypto_type_listeners()
    oplog.install_oplog_listeners()
    fabrica = async_sessionmaker(motor, expire_on_commit=False)
    try:
        if await _guarda(pedido, fabrica) is None:  # ANTES de cargar llaves (S10-D3)
            return SALIDA_DE_LA_GUARDA
        return await (_reenvolver if modo == "reenvolver" else _leer)(pedido, fabrica)
    finally:
        await motor.dispose()


def main(argv: list[str]) -> int:
    modo, ruta = argv[1], Path(argv[2])
    pedido = json.loads(ruta.read_text(encoding="utf-8"))
    return asyncio.run(_principal(modo, pedido))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
