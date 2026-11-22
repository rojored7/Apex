"""`core/crypto/envelope.py`, solo la envoltura clásica (S10-K1; S10-D49, S10-D52). # Rojo K1

La puerta única de envolver y abrir una DEK:
- `Sealed(material, wrap_algorithm, wrap_key_id, provider)`;
- `ClassicEnvelope(provider)`: `seal` compone `provider.wrap` y declara `A256GCMKW` (local) o
  `transit-aes256-gcm96` (OpenBao), sin `wrap_key_id`; `open` compone `provider.unwrap`;
- `Unwrapper(resolver).open_row(fila)` decide por `fila.wrap_algorithm` y nunca por `provider`;
  la rama `ML-KEM-768` sin sesión es `unsupported` (K2 la abre con `session=`);
  `reference` (filas `sign`) no se abre;
- `envelope_for_new(creation)`: la envoltura de las DEK nuevas (hoy siempre la clásica).
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.crypto.envelope import ClassicEnvelope, Sealed, Unwrapper, envelope_for_new
from app.core.crypto.errors import CryptoError
from app.core.crypto.local_provider import LocalFileProvider


class _FalsoTransit:
    """Un `KeyProvider` mínimo con el nombre `openbao` y el prefijo `vault:v1:`."""

    name = "openbao"

    async def wrap(self, dek: bytes | bytearray) -> bytes:
        return b"vault:v1:" + bytes(dek)[::-1]

    async def unwrap(self, wrapped: bytes) -> bytes:
        assert wrapped.startswith(b"vault:v1:")
        return wrapped[len(b"vault:v1:") :][::-1]


def _fila(**campos: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "id": uuid4(),
        "provider": "local",
        "wrap_algorithm": "A256GCMKW",
        "wrapped_material": b"",
        "wrap_key_id": None,
    }
    base.update(campos)
    return SimpleNamespace(**base)


def _resolver(local: LocalFileProvider) -> Any:
    proveedores: dict[str, Any] = {"local": local, "openbao": _FalsoTransit()}
    return lambda nombre: proveedores[nombre]


async def test_seal_local_declara_a256gcmkw_sin_wrap_key_id(
    proveedor_local: LocalFileProvider,
) -> None:
    dek = bytearray(os.urandom(32))
    sellada = await ClassicEnvelope(proveedor_local).seal(dek, key_id=uuid4())
    assert isinstance(sellada, Sealed)
    assert (sellada.wrap_algorithm, sellada.wrap_key_id, sellada.provider) == (
        "A256GCMKW",
        None,
        "local",
    )
    assert sellada.material.startswith(b"apxw1") and bytes(dek) not in sellada.material


async def test_seal_openbao_declara_transit(proveedor_local: LocalFileProvider) -> None:
    sellada = await ClassicEnvelope(_FalsoTransit()).seal(os.urandom(32), key_id=uuid4())  # type: ignore[arg-type]
    assert (sellada.wrap_algorithm, sellada.wrap_key_id, sellada.provider) == (
        "transit-aes256-gcm96",
        None,
        "openbao",
    )
    assert sellada.material.startswith(b"vault:v")


async def test_seal_no_modifica_la_dek_y_open_la_devuelve(
    proveedor_local: LocalFileProvider,
) -> None:
    dek = bytearray(os.urandom(32))
    copia = bytes(dek)
    envoltura = ClassicEnvelope(proveedor_local)
    key_id = uuid4()
    sellada = await envoltura.seal(dek, key_id=key_id)
    assert bytes(dek) == copia
    assert await envoltura.open(sellada.material, key_id=key_id) == copia


async def test_open_row_abre_por_wrap_algorithm_local_y_transit(
    proveedor_local: LocalFileProvider,
) -> None:
    dek = os.urandom(32)
    local = await proveedor_local.wrap(dek)
    transit = await _FalsoTransit().wrap(dek)
    abridor = Unwrapper(_resolver(proveedor_local))
    assert await abridor.open_row(_fila(wrapped_material=local)) == dek
    fila_transit = _fila(
        provider="openbao", wrap_algorithm="transit-aes256-gcm96", wrapped_material=transit
    )
    assert await abridor.open_row(fila_transit) == dek


async def test_open_row_decide_por_el_algoritmo_y_no_por_el_proveedor(
    proveedor_local: LocalFileProvider,
) -> None:
    """Una fila `A256GCMKW` con `provider = openbao` es incoherente: no se abre con Transit."""
    transit = await _FalsoTransit().wrap(os.urandom(32))
    fila = _fila(provider="openbao", wrap_algorithm="A256GCMKW", wrapped_material=transit)
    with pytest.raises(CryptoError) as error:
        await Unwrapper(_resolver(proveedor_local)).open_row(fila)
    assert error.value.code == "unwrap_failed"


async def test_la_rama_ml_kem_sin_sesion_es_unsupported(proveedor_local: LocalFileProvider) -> None:
    fila = _fila(
        wrap_algorithm="ML-KEM-768",
        wrap_key_id=UUID(int=1),
        wrapped_material=b"apxk1" + b"\x00" * 8,
    )
    with pytest.raises(CryptoError) as error:
        await Unwrapper(_resolver(proveedor_local)).open_row(fila)
    assert error.value.code == "unsupported"


@pytest.mark.parametrize("algoritmo", ["reference", "desconocido", ""])
async def test_open_row_no_abre_referencias_ni_valores_desconocidos(
    proveedor_local: LocalFileProvider, algoritmo: str
) -> None:
    fila = _fila(wrap_algorithm=algoritmo, wrapped_material=b"local:sign-ed25519")
    with pytest.raises(CryptoError) as error:
        await Unwrapper(_resolver(proveedor_local)).open_row(fila)
    assert error.value.code in {"unsupported", "unwrap_failed"}


async def test_envelope_for_new_es_la_clasica_del_proveedor_de_creacion(
    proveedor_local: LocalFileProvider,
) -> None:
    envoltura = envelope_for_new(proveedor_local)
    assert isinstance(envoltura, ClassicEnvelope)
    sellada = await envoltura.seal(os.urandom(32), key_id=uuid4())
    assert sellada.wrap_algorithm == "A256GCMKW"


def test_sealed_no_muestra_el_material_en_su_repr() -> None:
    sellada = Sealed(b"secreto-envuelto", "A256GCMKW", None, "local")
    assert "secreto" not in repr(sellada)
