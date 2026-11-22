"""Los lectores de `wrapped_material` deciden por `wrap_algorithm` (S10-K1; bloqueante 2). # Rojo K1

Parte pura (sin base): `WrappedDek` lleva `wrap_algorithm` (por omisión `A256GCMKW`, así que las
construcciones de cuatro campos de hoy no cambian) y `wrap_key_id`; `verify_wrapped` abre solo las
`A256GCMKW` con la KEK local y lanza `unsupported` ante una `ML-KEM-768` hasta K2.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.crypto.errors import CryptoError
from app.core.crypto.kek_backup import WrappedDek, verify_wrapped
from app.core.crypto.local_provider import LocalFileProvider


def test_wrapped_dek_trae_el_algoritmo_clasico_por_omision() -> None:
    dek = WrappedDek("00000000-0000-0000-0000-000000000001", 1, "active", b"x")
    assert dek.wrap_algorithm == "A256GCMKW" and dek.wrap_key_id is None
    assert "wrapped_material" not in repr(dek)


async def test_verify_wrapped_con_a256gcmkw_explicito_es_igual_que_por_omision(
    kek_tmp: Path, tmp_path: Path
) -> None:
    semilla = tmp_path / "s.key"
    semilla.write_bytes(os.urandom(32))
    semilla.chmod(0o600)
    envuelta = await LocalFileProvider(kek_tmp, semilla).wrap(os.urandom(32))
    filas = [
        WrappedDek("00000000-0000-0000-0000-000000000001", 1, "active", envuelta),
        WrappedDek(
            "00000000-0000-0000-0000-000000000002", 1, "active", envuelta, "A256GCMKW", None
        ),
    ]
    resultado = verify_wrapped(_kek(kek_tmp), filas)
    assert resultado.total == 2 and resultado.failed_key_ids == ()


def test_verify_wrapped_con_una_fila_ml_kem_es_unsupported_hasta_k2(kek_tmp: Path) -> None:
    fila = WrappedDek(
        "00000000-0000-0000-0000-000000000003",
        1,
        "active",
        b"apxk1" + b"\x00" * 8,
        "ML-KEM-768",
        "00000000-0000-0000-0000-0000000000aa",
    )
    kek = bytearray(kek_tmp.read_bytes())
    with pytest.raises(CryptoError) as error:
        verify_wrapped(kek, [fila])
    assert error.value.code == "unsupported"
    assert bytes(kek) == bytes(len(kek))  # la KEK queda en ceros aunque falle


def _kek(ruta: Path) -> bytearray:
    return bytearray(ruta.read_bytes())
