"""Sonda S10-W0-5 (S10-D48, S10-D55): primitivas poscuanticas de `cryptography` 50.0.2.

Fija los supuestos del Bloque K y de G1 sin tocar codigo de producto: HPKE con ML-KEM-768,
la etiqueta HKDF/HMAC de `apxk1` y ML-DSA-65. Solo usa `cryptography`; corre sin base ni red.
"""

from __future__ import annotations

import hashlib  # noqa: TID251 - la sonda recalcula la etiqueta con primitivas sueltas (S10-D70, punto 11)
import hmac  # noqa: TID251

import pytest
from cryptography.exceptions import InvalidSignature, InvalidTag  # noqa: TID251 - sonda de primitivas (W0-5)
from cryptography.hazmat.primitives import hashes, hpke, serialization  # noqa: TID251 - sonda de primitivas (W0-5)
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey, MLDSA65PublicKey  # noqa: TID251 - sonda de primitivas (W0-5)
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey  # noqa: TID251 - sonda de primitivas (W0-5)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF  # noqa: TID251 - sonda de primitivas (W0-5)

KEY_ID = "11111111-2222-4333-8444-555555555555"
KEM_ID = "99999999-8888-4777-8666-555555555555"
INFO = b"apx-dek-wrap-kem-v1\n" + KEY_ID.encode() + b"\n" + KEM_ID.encode()
INFO_OTRA_FILA = INFO.replace(b"5555", b"5556", 1)
SEMILLA = bytes(range(64))
DEK = bytes(range(32, 64))
ENC_CT = 1136  # 1.088 de encapsulado + 32 de DEK + 16 de etiqueta AEAD
RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _suite() -> hpke.Suite:
    return hpke.Suite(hpke.KEM.MLKEM768, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)


def test_hpke_mlkem768_ida_y_vuelta_con_enc_ct_de_1136_bytes() -> None:
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)

    sellado = _suite().encrypt(DEK, privada.public_key(), INFO)
    abierto = _suite().decrypt(sellado, privada, INFO)

    assert len(sellado) == ENC_CT
    assert abierto == DEK


def test_hpke_con_info_distinto_no_abre() -> None:
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)
    sellado = _suite().encrypt(DEK, privada.public_key(), INFO)

    with pytest.raises(InvalidTag):
        _suite().decrypt(sellado, privada, INFO_OTRA_FILA)


def test_hpke_con_otra_llave_no_abre() -> None:
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)
    otra = MLKEM768PrivateKey.from_seed_bytes(bytes(reversed(range(64))))
    sellado = _suite().encrypt(DEK, privada.public_key(), INFO)

    with pytest.raises(InvalidTag):
        _suite().decrypt(sellado, otra, INFO)


def test_publica_mlkem768_mide_1184_bytes_y_la_semilla_es_determinista() -> None:
    a = MLKEM768PrivateKey.from_seed_bytes(SEMILLA).public_key().public_bytes(*RAW)
    b = MLKEM768PrivateKey.from_seed_bytes(SEMILLA).public_key().public_bytes(*RAW)

    assert len(a) == 1184
    assert a == b
    assert hashlib.sha256(a).hexdigest() == (
        "0b7934c83125c788995e2ba6bd761e33046b3e40571be53e023309a29f398cc9"
    )


def _k_auth(semilla: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"apx-dek-wrap-auth-v1"
    ).derive(semilla)


def test_hkdf_de_la_etiqueta_es_determinista_de_32_bytes_y_depende_de_la_semilla() -> None:
    k = _k_auth(SEMILLA)

    assert len(k) == 32
    assert k == _k_auth(SEMILLA)
    assert k != _k_auth(bytes(reversed(SEMILLA)))
    assert k != SEMILLA[:32]


def test_etiqueta_hmac_sha256_y_largo_total_de_apxk1_es_1173() -> None:
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)
    enc_ct = _suite().encrypt(DEK, privada.public_key(), INFO)
    k_auth = _k_auth(SEMILLA)

    etiqueta = hmac.new(k_auth, INFO + enc_ct, hashlib.sha256).digest()
    wrapped = b"apxk1" + enc_ct + etiqueta

    assert len(etiqueta) == 32
    assert len(wrapped) == 5 + ENC_CT + 32 == 1173
    assert hmac.compare_digest(etiqueta, hmac.new(k_auth, INFO + enc_ct, hashlib.sha256).digest())


def test_etiqueta_cambia_si_cambia_info_el_encapsulado_o_la_semilla() -> None:
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)
    enc_ct = _suite().encrypt(DEK, privada.public_key(), INFO)
    k_auth = _k_auth(SEMILLA)
    base = hmac.new(k_auth, INFO + enc_ct, hashlib.sha256).digest()

    otro_info = hmac.new(k_auth, INFO_OTRA_FILA + enc_ct, hashlib.sha256).digest()
    alterado = bytearray(enc_ct)
    alterado[0] ^= 1
    otro_enc = hmac.new(k_auth, INFO + bytes(alterado), hashlib.sha256).digest()
    otra_semilla = hmac.new(_k_auth(bytes(reversed(SEMILLA))), INFO + enc_ct, hashlib.sha256)

    assert len({base, otro_info, otro_enc, otra_semilla.digest()}) == 4


def test_mldsa65_firma_y_verifica_con_firma_de_3309_y_publica_de_1952() -> None:
    privada = MLDSA65PrivateKey.generate()
    publica = privada.public_key()
    mensaje = b"apex-audit-sig-v1 sonda"

    firma = privada.sign(mensaje)
    crudo = publica.public_bytes(*RAW)

    assert len(firma) == 3309
    assert len(crudo) == 1952
    publica.verify(firma, mensaje)
    MLDSA65PublicKey.from_public_bytes(crudo).verify(firma, mensaje)


def test_mldsa65_rechaza_mensaje_o_firma_alterados() -> None:
    privada = MLDSA65PrivateKey.generate()
    publica = privada.public_key()
    firma = privada.sign(b"original")

    with pytest.raises(InvalidSignature):
        publica.verify(firma, b"otro")
    alterada = bytearray(firma)
    alterada[10] ^= 1
    with pytest.raises(InvalidSignature):
        publica.verify(bytes(alterada), b"original")
