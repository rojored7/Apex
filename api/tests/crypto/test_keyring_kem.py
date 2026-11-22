"""El keyring con filas `kem` y DEK `apxk1` (S10-K2, US-198; S10-D50, S10-D52; H-1, M-11). # Rojo K2

- Orden de carga: la `kem` se registra antes que las DEK que dependen de ella.
- M-11: la semilla NO es una `LoadedKey`. El keyring cargado no tiene ninguna entrada de propósito
  `kem` ni material de 64 bytes; de la `kem` solo guarda `id` y pública.
- La `kem` pasa el filtro `classes` del worker (`key.wrap` no está en la lista de `notify`).
- H-1: una `apxk1` sin etiqueta válida (insertada por quien solo tiene la pública, con una DEK
  conocida) no entra al keyring y deja `alert("kem_wrap_rejected")` sin ids.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import alerts
from app.core.crypto import kem
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import Keyring
from app.core.crypto.local_provider import LocalFileProvider
from tests.crypto._kem import crear_dek_kem, crear_kem


class _Captura:
    def __init__(self) -> None:
        self.enviadas: list[tuple[str, dict[str, object]]] = []

    def send(self, code: str, context: Any) -> None:
        self.enviadas.append((code, dict(context)))


@pytest.fixture
def captura() -> Iterator[_Captura]:
    sink = _Captura()
    alerts.register_sink(sink)  # type: ignore[arg-type]
    try:
        yield sink
    finally:
        alerts.unregister_sink(sink)  # type: ignore[arg-type]


async def _cargar(session: AsyncSession, proveedor: LocalFileProvider, **kw: Any) -> Keyring:
    keyring = Keyring()
    await keyring.load_all(session, lambda _n: proveedor, **kw)
    return keyring


async def test_la_dek_apxk1_se_carga_aunque_su_version_sea_menor_que_la_de_la_kem(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local, version=5)
    fila, dek = await crear_dek_kem(sin_llaves, fila_kem, semilla, version=1)

    keyring = await _cargar(sin_llaves, proveedor_local)

    cargada = keyring.get(fila.id)
    assert cargada is not None and bytes(cargada.material) == dek
    assert cargada.wrap_algorithm == "ML-KEM-768"
    assert keyring.active_for("encrypt", "member.phone") is cargada


async def test_la_kem_no_es_una_llave_cargada_ni_deja_material_de_64_bytes(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local)
    await crear_dek_kem(sin_llaves, fila_kem, semilla)
    await crear_dek_kem(sin_llaves, fila_kem, semilla, data_class="member.email", purpose="index")

    keyring = await _cargar(sin_llaves, proveedor_local)

    assert keyring.keys(), "debe haber DEK cargadas"
    assert all(k.purpose != "kem" for k in keyring.keys())
    assert all(len(k.material) != kem.SEED_LEN for k in keyring.keys())
    assert keyring.get(fila_kem.id) is None
    with pytest.raises(CryptoError):
        keyring.active_for("kem", "key.wrap")
    # Solo `id` y pública de la kem.
    assert [(r.id, r.public_key) for r in keyring.kem_refs()] == [
        (fila_kem.id, fila_kem.public_key)
    ]
    assert bytes(semilla) not in repr(vars(keyring)).encode()


async def test_la_kem_pasa_el_filtro_classes_del_worker(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local)
    propia, dek = await crear_dek_kem(sin_llaves, fila_kem, semilla, data_class="member.email")
    ajena, _ = await crear_dek_kem(sin_llaves, fila_kem, semilla, data_class="member.phone")

    keyring = await _cargar(sin_llaves, proveedor_local, classes=frozenset({"member.email"}))

    cargada = keyring.get(propia.id)
    assert cargada is not None and bytes(cargada.material) == dek
    assert keyring.get(ajena.id) is None
    assert [r.id for r in keyring.kem_refs()] == [fila_kem.id]


async def test_una_fila_apxk1_plantada_con_una_dek_conocida_no_entra_y_deja_alerta(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider, captura: _Captura
) -> None:
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local)
    buena, dek = await crear_dek_kem(sin_llaves, fila_kem, semilla, data_class="member.email")
    conocida = b"\x07" * 32
    plantada, _ = await crear_dek_kem(
        sin_llaves, fila_kem, kem.new_seed(), data_class="member.phone", dek=conocida
    )

    keyring = await _cargar(sin_llaves, proveedor_local)

    assert keyring.get(plantada.id) is None
    with pytest.raises(CryptoError):
        keyring.active_for("encrypt", "member.phone")
    cargada = keyring.get(buena.id)
    assert cargada is not None and bytes(cargada.material) == dek
    rechazos = [(c, ctx) for c, ctx in captura.enviadas if c == "kem_wrap_rejected"]
    assert rechazos == [("kem_wrap_rejected", {})]
    assert str(plantada.id) not in repr(captura.enviadas)


async def test_ensure_loaded_carga_una_dek_apxk1_nueva_de_otro_proceso(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    keyring = await _cargar(sin_llaves, proveedor_local)
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local)
    fila, dek = await crear_dek_kem(sin_llaves, fila_kem, semilla)

    cargada = await keyring.ensure_loaded(sin_llaves, proveedor_local, fila.id)

    assert cargada is not None and bytes(cargada.material) == dek


async def test_una_kem_retirada_no_se_registra_ni_sus_dek_retiradas_se_cargan(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    fila_kem, semilla = await crear_kem(sin_llaves, proveedor_local)
    fila, _ = await crear_dek_kem(sin_llaves, fila_kem, semilla)
    fila.state = "retired"  # primero la dependiente: la guarda impide retirar la kem antes
    await sin_llaves.flush()
    fila_kem.state = "retired"
    await sin_llaves.flush()

    keyring = await _cargar(sin_llaves, proveedor_local)

    assert keyring.get(fila.id) is None and keyring.kem_refs() == []
