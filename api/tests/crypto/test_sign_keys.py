"""Llave de firma por clase: pruebas puras de `sign_keys` (S10-G1; S10-D55; M-12, L-12)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.crypto.errors import CryptoError
from app.core.crypto.sign_keys import (
    SIGN_KEYS,
    mldsa_key_path,
    ref_is_valid,
    spec_for,
    spec_for_ref,
)


def test_las_dos_clases_de_firma_y_sus_referencias() -> None:
    assert set(SIGN_KEYS) == {"audit.signature", "backup.signature"}
    audit, backup = spec_for("audit.signature"), spec_for("backup.signature")
    assert (audit.local_ref, audit.local_file, audit.transit_key, audit.algorithms) == (
        "local:sign-ed25519", "sign-ed25519.key", "apex-sign-audit", ("Ed25519",)
    )  # fmt: skip
    assert (backup.local_ref, backup.local_file, backup.transit_key, backup.algorithms) == (
        "local:sign-mldsa65", "sign-mldsa65.key", "apex-sign-backup", ("ML-DSA-65", "Ed25519")
    )  # fmt: skip
    assert backup.default_algorithm == "ML-DSA-65" and audit.default_algorithm == "Ed25519"


def test_una_clase_sin_llave_de_firma_es_unknown_data_class() -> None:
    with pytest.raises(CryptoError) as error:
        spec_for("member.document")
    assert error.value.code == "unknown_data_class"


@pytest.mark.parametrize(
    ("proveedor", "clase", "referencia", "esperado"),
    [
        ("local", "audit.signature", "local:sign-ed25519", True),
        ("local", "backup.signature", "local:sign-mldsa65", True),
        ("local", "backup.signature", "local:sign-ed25519", False),  # referencia de otra clase
        ("local", "audit.signature", "local:sign-mldsa65", False),
        ("local", "audit.signature", "apex-sign-audit", False),  # una Transit no vale en local
        ("openbao", "audit.signature", "apex-sign-audit", True),
        ("openbao", "audit.signature", "apex-sign-audit-2", True),
        ("openbao", "backup.signature", "apex-sign-backup", True),
        ("openbao", "backup.signature", "apex-sign-audit", False),  # cruzada
        ("openbao", "audit.signature", "apex-sign-backup", False),
        ("openbao", "audit.signature", "apex-kek", False),
        ("openbao", "audit.signature", "APEX-SIGN-AUDIT", False),
        ("openbao", "audit.signature", "apex-sign-audit/../x", False),
        ("openbao", "backup.signature", "", False),
        ("local", "member.document", "local:sign-ed25519", False),
    ],
)
def test_ref_is_valid(proveedor: str, clase: str, referencia: str, esperado: bool) -> None:
    assert ref_is_valid(proveedor, clase, referencia) is esperado


def test_spec_for_ref_resuelve_la_clase_de_cada_referencia() -> None:
    assert spec_for_ref("local:sign-mldsa65").data_class == "backup.signature"
    assert spec_for_ref("apex-sign-audit").data_class == "audit.signature"
    with pytest.raises(CryptoError) as error:
        spec_for_ref("apex-kek")
    assert error.value.code == "key_missing"


def test_la_ruta_mldsa_es_fija_bajo_sign_de_la_raiz() -> None:
    assert mldsa_key_path(Path("/volumen")) == Path("/volumen") / "sign" / "sign-mldsa65.key"
