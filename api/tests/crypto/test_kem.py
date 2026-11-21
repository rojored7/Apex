"""S10-K0 (S10-D48, S10-D59, S10-D70 punto 11; H-1): formato `apxk1` de la envoltura ML-KEM-768.

El vector `tests/fixtures/crypto/kem_wrap_v1.json` es de respuesta conocida para ABRIR (la
encapsulación es aleatoria: no se puede comparar un sellado nuevo byte a byte). Se recalcula con
primitivas sueltas de `cryptography`, SIN importar `app.core.crypto.kem`, y se compara byte a byte.
Corre sin base ni red.
"""

from __future__ import annotations

import base64
import hashlib  # noqa: TID251 - recalculo independiente del vector (S10-D70, punto 11)
import hmac  # noqa: TID251
import inspect
import json
from pathlib import Path
from typing import Any, Final
from uuid import UUID

import pytest
from cryptography.hazmat.primitives import hashes, hpke, serialization  # noqa: TID251
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey  # noqa: TID251
from cryptography.hazmat.primitives.kdf.hkdf import HKDF  # noqa: TID251

from app.core.crypto import kem
from app.core.crypto.errors import CryptoError

VECTOR: Final = Path(__file__).resolve().parents[1] / "fixtures" / "crypto" / "kem_wrap_v1.json"
# SHA-256 de los bytes del archivo (LF). Va también al ADR-009: cambiarlo es cambiar el formato.
VECTOR_SHA256: Final = "24cd48501835ac2f49bbb0b60f3b8b6457a54b7226bf41bb1e7f0392bd415193"
SEMILLA: Final = bytes(range(64))
DEK: Final = bytes(range(32, 64))
KEY_ID: Final = UUID("11111111-2222-4333-8444-555555555555")
KEM_ID: Final = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
OTRA_FILA: Final = UUID("11111111-2222-4333-8444-555555555556")
OTRA_KEM: Final = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeef")
OTRA_SEMILLA: Final = bytes(reversed(range(64)))
LARGO: Final = 1173
RAW: Final = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _vector() -> dict[str, Any]:
    return json.loads(VECTOR.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _suite() -> hpke.Suite:
    return hpke.Suite(hpke.KEM.MLKEM768, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)


def _info(key_id: UUID = KEY_ID, kem_id: UUID = KEM_ID) -> bytes:
    return b"apx-dek-wrap-kem-v1\n" + str(key_id).encode("ascii") + b"\n" + str(kem_id).encode()


def _k_auth(semilla: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"apx-dek-wrap-auth-v1"
    ).derive(semilla)


def _sellar_suelto(semilla: bytes, dek: bytes, key_id: UUID, kem_id: UUID) -> bytes:
    """Envoltura `apxk1` armada solo con primitivas de `cryptography` (referencia independiente)."""
    privada = MLKEM768PrivateKey.from_seed_bytes(semilla)
    info = _info(key_id, kem_id)
    enc_ct = _suite().encrypt(dek, privada.public_key(), info)
    etiqueta = hmac.new(_k_auth(semilla), info + enc_ct, hashlib.sha256).digest()
    return b"apxk1" + enc_ct + etiqueta


def _mensaje_de_fallo(wrapped: bytes, **kw: Any) -> str:
    args: dict[str, Any] = {"seed": SEMILLA, "key_id": KEY_ID, "kem_id": KEM_ID} | kw
    with pytest.raises(CryptoError) as exc:
        kem.kem_open(args["seed"], wrapped, args["key_id"], args["kem_id"])
    assert exc.value.code == "unwrap_failed"
    return str(exc.value)


# El vector ---------------------------------------------------------------------------------------


def test_el_archivo_del_vector_esta_congelado_por_su_sha256() -> None:
    crudo = VECTOR.read_bytes()

    assert b"\r" not in crudo
    assert hashlib.sha256(crudo).hexdigest() == VECTOR_SHA256


def test_el_vector_trae_las_entradas_publicas_fijas_del_plan() -> None:
    v = _vector()

    assert bytes.fromhex(v["semilla_hex"]) == SEMILLA
    assert bytes.fromhex(v["dek_hex"]) == DEK
    assert UUID(v["key_id"]) == KEY_ID
    assert UUID(v["kem_id"]) == KEM_ID
    assert v["formato"] == "apxk1"
    assert v["wrapped_largo"] == LARGO


def test_recalculo_con_primitivas_sueltas_coincide_byte_a_byte_con_el_vector() -> None:
    """S10-D70 punto 11: `info`, `K_auth`, etiqueta, largo, prefijo y apertura HPKE."""
    v = _vector()
    wrapped = bytes.fromhex(v["wrapped_hex"])
    info = _info()
    k_auth = _k_auth(SEMILLA)
    enc_ct = wrapped[5:-32]

    assert bytes.fromhex(v["info_hex"]) == info
    assert bytes.fromhex(v["k_auth_hex"]) == k_auth
    assert len(wrapped) == LARGO
    assert wrapped[:5] == b"apxk1"
    assert len(enc_ct) == 1088 + 48
    assert wrapped[-32:] == hmac.new(k_auth, info + enc_ct, hashlib.sha256).digest()
    assert wrapped[-32:] == bytes.fromhex(v["etiqueta_hex"])
    privada = MLKEM768PrivateKey.from_seed_bytes(SEMILLA)
    assert _suite().decrypt(enc_ct, privada, info) == DEK
    publica = privada.public_key().public_bytes(*RAW)
    assert hashlib.sha256(publica).hexdigest() == v["publica_sha256"]


def test_la_semilla_fija_abre_el_wrapped_fijo_y_da_la_dek_fija() -> None:
    wrapped = bytes.fromhex(_vector()["wrapped_hex"])

    assert kem.kem_open(SEMILLA, wrapped, KEY_ID, KEM_ID) == DEK
    assert kem.kem_open(bytearray(SEMILLA), wrapped, KEY_ID, KEM_ID) == DEK


# Sellado -----------------------------------------------------------------------------------------


def test_el_sellado_mide_1173_bytes_con_prefijo_y_abre_ida_y_vuelta() -> None:
    wrapped = kem.kem_seal(SEMILLA, DEK, KEY_ID, KEM_ID)

    assert len(wrapped) == LARGO == kem.KEM_WRAPPED_LEN
    assert wrapped[:5] == kem.KEM_PREFIX == b"apxk1"
    assert kem.kem_open(SEMILLA, wrapped, KEY_ID, KEM_ID) == DEK


def test_el_sellado_es_aleatorio_y_ambos_abren() -> None:
    a = kem.kem_seal(SEMILLA, DEK, KEY_ID, KEM_ID)
    b = kem.kem_seal(SEMILLA, DEK, KEY_ID, KEM_ID)

    assert a != b
    assert kem.kem_open(SEMILLA, b, KEY_ID, KEM_ID) == DEK


def test_el_sellado_se_verifica_con_primitivas_sueltas() -> None:
    wrapped = kem.kem_seal(SEMILLA, DEK, KEY_ID, KEM_ID)
    enc_ct = wrapped[5:-32]
    info = _info()

    assert wrapped[-32:] == hmac.new(_k_auth(SEMILLA), info + enc_ct, hashlib.sha256).digest()
    assert _suite().decrypt(enc_ct, MLKEM768PrivateKey.from_seed_bytes(SEMILLA), info) == DEK


def test_kem_seal_recibe_la_semilla_y_ninguna_publica() -> None:
    """H-1: el sellado deriva la pública de la semilla y nunca confía en la columna."""
    params = list(inspect.signature(kem.kem_seal).parameters)

    assert params == ["seed", "dek", "key_id", "kem_id"]


def test_el_sellado_rechaza_una_dek_que_no_mide_32_bytes() -> None:
    for malo in (b"", DEK[:31], DEK + b"\x00"):
        with pytest.raises(CryptoError):
            kem.kem_seal(SEMILLA, malo, KEY_ID, KEM_ID)


def test_el_sellado_rechaza_una_semilla_que_no_mide_64_bytes() -> None:
    for mala in (b"", SEMILLA[:63], SEMILLA + b"\x00"):
        with pytest.raises(CryptoError):
            kem.kem_seal(mala, DEK, KEY_ID, KEM_ID)


# Autenticidad (H-1) ------------------------------------------------------------------------------


def test_una_envoltura_hecha_solo_con_la_publica_da_unwrap_failed() -> None:
    """Quien tiene solo la pública produce enc||ct válidos para HPKE, pero no puede etiquetar."""
    publica = MLKEM768PrivateKey.from_seed_bytes(SEMILLA).public_key()
    enc_ct = _suite().encrypt(bytes(32), publica, _info())
    for falsa_k in (b"\x00" * 32, hashlib.sha256(publica.public_bytes(*RAW)).digest()):
        etiqueta = hmac.new(falsa_k, _info() + enc_ct, hashlib.sha256).digest()
        _mensaje_de_fallo(b"apxk1" + enc_ct + etiqueta)
    _mensaje_de_fallo(b"apxk1" + enc_ct + b"\x00" * 32)


def test_la_etiqueta_de_otra_fila_no_abre() -> None:
    wrapped = _sellar_suelto(SEMILLA, DEK, OTRA_FILA, KEM_ID)

    _mensaje_de_fallo(wrapped)
    assert kem.kem_open(SEMILLA, wrapped, OTRA_FILA, KEM_ID) == DEK


def test_la_etiqueta_de_otra_kem_no_abre() -> None:
    wrapped = _sellar_suelto(SEMILLA, DEK, KEY_ID, OTRA_KEM)

    _mensaje_de_fallo(wrapped)
    assert kem.kem_open(SEMILLA, wrapped, KEY_ID, OTRA_KEM) == DEK


def test_una_envoltura_de_otra_semilla_no_abre() -> None:
    _mensaje_de_fallo(_sellar_suelto(OTRA_SEMILLA, DEK, KEY_ID, KEM_ID))


def test_una_envoltura_copiada_a_otra_fila_no_abre() -> None:
    wrapped = kem.kem_seal(SEMILLA, DEK, KEY_ID, KEM_ID)

    _mensaje_de_fallo(wrapped, key_id=OTRA_FILA)
    _mensaje_de_fallo(wrapped, kem_id=OTRA_KEM)


def test_un_encapsulado_alterado_no_abre() -> None:
    wrapped = bytearray(bytes.fromhex(_vector()["wrapped_hex"]))
    wrapped[100] ^= 1

    _mensaje_de_fallo(bytes(wrapped))


# Sin oráculo -------------------------------------------------------------------------------------


def test_prefijo_largo_y_etiqueta_distintos_dan_el_mismo_mensaje() -> None:
    bueno = bytes.fromhex(_vector()["wrapped_hex"])
    etiqueta_mala = bueno[:-1] + bytes([bueno[-1] ^ 1])
    casos = [
        b"apxk2" + bueno[5:],
        b"APXK1" + bueno[5:],
        b"\x00" * LARGO,
        b"",
        bueno[:-1],
        bueno + b"\x00",
        bueno[5:],
        etiqueta_mala,
    ]

    mensajes = {_mensaje_de_fallo(c) for c in casos}
    mensajes.add(_mensaje_de_fallo(bueno, seed=OTRA_SEMILLA))
    mensajes.add(_mensaje_de_fallo(bueno, seed=SEMILLA[:63]))

    assert len(mensajes) == 1


def test_el_mensaje_de_fallo_no_lleva_bytes_ni_hex_ni_ids() -> None:
    mensaje = _mensaje_de_fallo(b"apxk1" + b"\x01" * (LARGO - 5))

    assert "01010101" not in mensaje
    assert str(KEY_ID) not in mensaje
    assert str(KEM_ID) not in mensaje


# Orden: etiqueta ANTES de desencapsular ---------------------------------------------------------


class _DobleSuite:
    """Cuenta las llamadas a `decrypt` de HPKE y delega en la suite real."""

    llamadas = 0

    def __init__(self) -> None:
        self._real = _suite()

    def decrypt(self, *args: Any, **kw: Any) -> bytes:
        type(self).llamadas += 1
        return self._real.decrypt(*args, **kw)

    def encrypt(self, *args: Any, **kw: Any) -> bytes:
        return self._real.encrypt(*args, **kw)


def test_la_etiqueta_se_comprueba_antes_de_desencapsular(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kem, "_suite", _DobleSuite)
    bueno = bytes.fromhex(_vector()["wrapped_hex"])
    _DobleSuite.llamadas = 0

    _mensaje_de_fallo(bueno[:-1] + bytes([bueno[-1] ^ 1]))
    _mensaje_de_fallo(bueno, key_id=OTRA_FILA)
    _mensaje_de_fallo(bueno, kem_id=OTRA_KEM)
    _mensaje_de_fallo(bueno, seed=OTRA_SEMILLA)
    _mensaje_de_fallo(b"apxk2" + bueno[5:])
    _mensaje_de_fallo(bueno[:-1])
    assert _DobleSuite.llamadas == 0

    assert kem.kem_open(SEMILLA, bueno, KEY_ID, KEM_ID) == DEK
    assert _DobleSuite.llamadas == 1


# Ayudas puras ------------------------------------------------------------------------------------


def test_kem_info_son_los_bytes_fijos_del_formato() -> None:
    esperado = (
        b"apx-dek-wrap-kem-v1\n11111111-2222-4333-8444-555555555555\n"
        b"aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    )

    assert kem.kem_info(KEY_ID, KEM_ID) == esperado == _info()
    assert kem.kem_info(UUID(str(KEY_ID).upper()), KEM_ID) == esperado


def test_la_semilla_nueva_mide_64_bytes_es_bytearray_y_no_se_repite() -> None:
    a, b = kem.new_seed(), kem.new_seed()

    assert isinstance(a, bytearray)
    assert len(a) == kem.SEED_LEN == 64
    assert a != b


def test_la_publica_derivada_mide_1184_bytes_y_es_la_de_la_semilla() -> None:
    crudo = base64.b64decode(kem.public_from_seed(SEMILLA), validate=True)

    assert len(crudo) == kem.PUBLIC_LEN == 1184
    assert hashlib.sha256(crudo).hexdigest() == _vector()["publica_sha256"]
