"""`signing_key_exposed` detecta CUALQUIER `sign-*.key` (S10-G1; M-12, S10-D31)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.crypto import exposure
from app.main import StartupError, _forbid_exposed_signing_key


@pytest.mark.parametrize("nombre", ["sign-mldsa65.key", "sign-ed25519.key", "sign-otra.key"])
def test_cualquier_llave_de_firma_en_custody_es_exposicion(tmp_path: Path, nombre: str) -> None:
    (tmp_path / "custody").mkdir()
    (tmp_path / "custody" / nombre).write_bytes(b"s" * 32)

    assert exposure.signing_key_exposed(tmp_path) is True


def test_la_llave_mldsa_en_la_raiz_o_en_jwt_tambien(tmp_path: Path) -> None:
    (tmp_path / "jwt").mkdir()
    (tmp_path / "jwt" / "sign-mldsa65.key").write_bytes(b"s" * 32)

    assert exposure.signing_key_exposed(tmp_path) is True


def test_una_carpeta_con_el_nombre_de_la_llave_mldsa_cuenta(tmp_path: Path) -> None:
    (tmp_path / "custody" / "sign-mldsa65.key").mkdir(parents=True)

    assert exposure.signing_key_exposed(tmp_path) is True


def test_custody_y_jwt_sin_llaves_de_firma_no_son_exposicion(tmp_path: Path) -> None:
    (tmp_path / "custody").mkdir()
    (tmp_path / "custody" / "kek.bin").write_bytes(b"k" * 32)
    (tmp_path / "jwt").mkdir()
    (tmp_path / "jwt" / "jwt_ed25519.pem").write_bytes(b"p")

    assert exposure.signing_key_exposed(tmp_path) is False


def test_el_arranque_del_api_falla_con_sign_mldsa65_key_en_custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "custody").mkdir()
    (tmp_path / "custody" / "sign-mldsa65.key").write_bytes(b"s" * 32)
    monkeypatch.setattr(exposure, "KEYS_ROOT", tmp_path)

    with pytest.raises(StartupError, match="signing_key_exposed"):
        _forbid_exposed_signing_key()


@pytest.mark.parametrize("nombre", ["sign-ml-dsa-65.key", "sign-MLDSA65.key", "sign-mldsa_65.key"])
def test_cualquier_nombre_sign_guion_key_cuenta(tmp_path: Path, nombre: str) -> None:
    (tmp_path / "custody").mkdir()
    (tmp_path / "custody" / nombre).write_bytes(b"s" * 32)

    assert exposure.signing_key_exposed(tmp_path) is True
