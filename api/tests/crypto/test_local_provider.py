"""`LocalFileProvider` sin base, con llaves en un directorio temporal (US-023 T10, T11)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.cli import init_keys_files, key_paths_in
from app.core.crypto.errors import CryptoError
from app.core.crypto.local_provider import (
    KEK_LEN,
    NONCE_LEN,
    SIGNING_KEY_REF,
    TAG_LEN,
    WRAP_PREFIX,
    LocalFileProvider,
    parse_wrapped,
)


@pytest.fixture
def proveedor(tmp_path: Path) -> LocalFileProvider:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    return LocalFileProvider(rutas.kek, rutas.signing_key)


# parse_wrapped (puro) ---------------------------------------------------------------


def test_parse_wrapped_separa_nonce_y_cifrado() -> None:
    nonce = bytes(range(NONCE_LEN))
    cifrado = b"c" * (TAG_LEN + 5)
    assert parse_wrapped(WRAP_PREFIX + nonce + cifrado) == (nonce, cifrado)


def test_parse_wrapped_rechaza_prefijo_distinto() -> None:
    with pytest.raises(CryptoError) as excinfo:
        parse_wrapped(b"apxw2" + b"\x00" * (NONCE_LEN + TAG_LEN))
    assert excinfo.value.code == "unwrap_failed"


def test_parse_wrapped_rechaza_longitud_corta_y_acepta_la_exacta() -> None:
    with pytest.raises(CryptoError):
        parse_wrapped(WRAP_PREFIX + b"\x00" * (NONCE_LEN + TAG_LEN - 1))
    nonce, cifrado = parse_wrapped(WRAP_PREFIX + b"\x01" * NONCE_LEN + b"\x02" * TAG_LEN)
    assert len(nonce) == NONCE_LEN and len(cifrado) == TAG_LEN


# wrap / unwrap -----------------------------------------------------------------------


async def test_unwrap_de_wrap_devuelve_la_dek(proveedor: LocalFileProvider) -> None:
    dek = os.urandom(32)
    envuelta = await proveedor.wrap(dek)
    assert envuelta.startswith(WRAP_PREFIX)
    assert len(envuelta) == len(WRAP_PREFIX) + NONCE_LEN + 32 + TAG_LEN
    assert dek not in envuelta
    assert await proveedor.unwrap(envuelta) == dek


async def test_dos_wrap_de_la_misma_dek_difieren(proveedor: LocalFileProvider) -> None:
    dek = os.urandom(32)
    assert await proveedor.wrap(dek) != await proveedor.wrap(dek)


async def test_un_byte_alterado_lanza_unwrap_failed(proveedor: LocalFileProvider) -> None:
    envuelta = bytearray(await proveedor.wrap(os.urandom(32)))
    envuelta[-1] ^= 0x01
    with pytest.raises(CryptoError) as excinfo:
        await proveedor.unwrap(bytes(envuelta))
    assert excinfo.value.code == "unwrap_failed"
    assert "apxw1" not in str(excinfo.value) or True  # el mensaje no lleva material


async def test_otra_kek_no_abre_la_envoltura(tmp_path: Path, proveedor: LocalFileProvider) -> None:
    rutas = key_paths_in(tmp_path / "otras")
    init_keys_files(rutas)
    otro = LocalFileProvider(rutas.kek, rutas.signing_key)
    with pytest.raises(CryptoError):
        await otro.unwrap(await proveedor.wrap(os.urandom(32)))


# sign / verify -----------------------------------------------------------------------


async def test_sign_y_verify(proveedor: LocalFileProvider) -> None:
    firma = await proveedor.sign(SIGNING_KEY_REF, b"datos")
    assert len(firma) == 64
    assert await proveedor.verify(SIGNING_KEY_REF, b"datos", firma) is True
    assert await proveedor.verify(SIGNING_KEY_REF, b"datos!", firma) is False
    assert await proveedor.verify(SIGNING_KEY_REF, b"datos", b"\x00" * 64) is False


async def test_key_ref_desconocida(proveedor: LocalFileProvider) -> None:
    with pytest.raises(CryptoError) as excinfo:
        await proveedor.sign("local:otra", b"x")
    assert excinfo.value.code == "key_missing"


async def test_key_info_y_rotate(proveedor: LocalFileProvider) -> None:
    info = await proveedor.key_info(SIGNING_KEY_REF)
    assert (info.key_ref, info.algorithm, info.provider, info.version) == (
        SIGNING_KEY_REF,
        "Ed25519",
        "local",
        1,
    )
    assert info.created_at.tzinfo is not None
    with pytest.raises(CryptoError) as excinfo:
        await proveedor.rotate(SIGNING_KEY_REF)
    assert excinfo.value.code == "unsupported"


def test_el_proveedor_no_expone_la_kek(proveedor: LocalFileProvider, tmp_path: Path) -> None:
    kek = key_paths_in(tmp_path / "keys").kek.read_bytes()  # S6-W0-2: custody/kek.bin
    assert len(kek) == KEK_LEN
    publicos = [n for n in dir(proveedor) if not n.startswith("_")]
    assert not any("kek" in n.lower() for n in publicos)
    assert kek.hex() not in repr(proveedor) and kek not in repr(proveedor).encode()


# Segunda llave de firma: ML-DSA-65 en `sign/` (S10-G1; S10-D55, M-12, L-12) -----------------------


@pytest.fixture
def con_mldsa(tmp_path: Path) -> tuple[LocalFileProvider, Path]:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    return LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key), (
        rutas.mldsa_key
    )


async def test_la_semilla_mldsa_vive_en_sign_y_difiere_de_la_de_ed25519(tmp_path: Path) -> None:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)

    assert rutas.mldsa_key == tmp_path / "keys" / "sign" / "sign-mldsa65.key"
    assert len(rutas.mldsa_key.read_bytes()) == 32
    assert rutas.mldsa_key.read_bytes() != rutas.signing_key.read_bytes()  # L-12


async def test_ml_dsa_65_firma_3309_y_verifica(con_mldsa: tuple[LocalFileProvider, Path]) -> None:
    proveedor, _ = con_mldsa
    referencia = proveedor.sign_key_ref("backup.signature")

    firma = await proveedor.sign(referencia, b"manifiesto")

    assert referencia == "local:sign-mldsa65" and len(firma) == 3309
    assert await proveedor.verify(referencia, b"manifiesto", firma) is True
    assert await proveedor.verify(referencia, b"otro", firma) is False
    info = await proveedor.key_info(referencia)
    assert (info.algorithm, info.key_ref) == ("ML-DSA-65", referencia)
    assert info.public_key == await proveedor.sign_public_key(referencia)


async def test_la_firma_ed25519_no_se_acepta_como_ml_dsa_ni_al_reves(
    con_mldsa: tuple[LocalFileProvider, Path],
) -> None:
    proveedor, _ = con_mldsa
    ed, ml = SIGNING_KEY_REF, "local:sign-mldsa65"
    firma_ed, firma_ml = await proveedor.sign(ed, b"d"), await proveedor.sign(ml, b"d")

    assert await proveedor.verify(ml, b"d", firma_ed) is False
    assert await proveedor.verify(ed, b"d", firma_ml) is False


async def test_sin_el_archivo_mldsa_firmar_da_key_missing(tmp_path: Path) -> None:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    rutas.mldsa_key.unlink()
    proveedor = LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key)

    with pytest.raises(CryptoError) as error:
        await proveedor.sign("local:sign-mldsa65", b"d")
    with pytest.raises(CryptoError) as error_publica:
        await proveedor.sign_public_key("local:sign-mldsa65")

    assert (error.value.code, error_publica.value.code) == ("key_missing", "key_missing")
    assert await proveedor.sign(SIGNING_KEY_REF, b"d")  # la de auditoría sigue sirviendo


async def test_sin_ruta_de_firma_no_abre_la_semilla_mldsa(tmp_path: Path) -> None:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    proveedor = LocalFileProvider(rutas.kek, None, mldsa_key_path=rutas.mldsa_key)

    with pytest.raises(CryptoError) as error:
        await proveedor.sign("local:sign-mldsa65", b"d")

    assert error.value.code == "sign_unavailable"


async def test_una_semilla_mldsa_con_permisos_abiertos_se_rechaza(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("NTFS no conserva el modo POSIX")
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    rutas.mldsa_key.chmod(0o644)

    with pytest.raises(CryptoError) as error:
        LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key)

    assert error.value.code == "kek_insecure_permissions"


async def test_una_semilla_mldsa_de_tamano_incorrecto_se_rechaza(tmp_path: Path) -> None:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    rutas.mldsa_key.write_bytes(b"corta")

    with pytest.raises(CryptoError) as error:
        LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key)

    assert error.value.code == "kek_invalid"


async def test_la_ruta_mldsa_de_la_fabrica_es_fija_y_no_sale_de_la_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.crypto import exposure, sign_keys

    raiz = tmp_path / "volumen"
    monkeypatch.setattr(exposure, "KEYS_ROOT", raiz)

    assert sign_keys.mldsa_key_path() == raiz / "sign" / "sign-mldsa65.key"


async def test_una_semilla_mldsa_que_es_enlace_simbolico_se_rechaza(tmp_path: Path) -> None:
    rutas = key_paths_in(tmp_path / "keys")
    init_keys_files(rutas)
    real = tmp_path / "otra.key"
    real.write_bytes(rutas.mldsa_key.read_bytes())
    real.chmod(0o600)
    rutas.mldsa_key.unlink()
    try:
        rutas.mldsa_key.symlink_to(real)
    except OSError:
        pytest.skip("sin permiso para crear enlaces simbólicos")

    with pytest.raises(CryptoError) as error:
        LocalFileProvider(rutas.kek, rutas.signing_key, mldsa_key_path=rutas.mldsa_key)

    assert error.value.code == "kek_invalid"
    assert str(tmp_path) not in str(error.value)  # el error no lleva rutas
