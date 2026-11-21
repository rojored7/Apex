"""`vapid-keys --out <archivo>` (S10-D6; S10-D38, M-7). # Rojo D6

Genera un par VAPID (P-256). La privada va SOLO al archivo `--out`, creado con `O_EXCL` y modo
600 (como `export-kek`); la salida estándar lleva únicamente la pública y la ruta. Nunca
sobrescribe, nunca imprime la privada y no toca la base ni el bus de cifrado.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from app.cli import app
from app.core.config_portal import valid_vapid_public
from app.core.crypto.vapid import public_from_private
from tests.cli._apoyo import correr

PRIVADA = "VAPID_PRIVATE_KEY="
PUBLICA = "VAPID_PUBLIC_KEY="


def _leer(salida: Path) -> dict[str, str]:
    lineas = salida.read_text(encoding="utf-8").strip().splitlines()
    return dict(linea.split("=", 1) for linea in lineas)


def test_el_comando_esta_registrado_en_la_ayuda() -> None:
    resultado = correr(app, ["--help"])
    assert resultado.exit_code == 0 and "vapid-keys" in resultado.output


def test_escribe_la_privada_en_el_archivo_y_la_publica_en_la_salida(tmp_path: Path) -> None:
    salida = tmp_path / "vapid.env"

    resultado = correr(app, ["vapid-keys", "--out", str(salida)])

    assert resultado.exit_code == 0, resultado.output
    contenido = _leer(salida)
    privada = contenido["VAPID_PRIVATE_KEY"]
    publica = contenido["VAPID_PUBLIC_KEY"]
    assert valid_vapid_public(publica)
    assert public_from_private(privada) == publica
    assert f"{PUBLICA}{publica}" in resultado.output


def test_la_privada_no_sale_por_la_salida_estandar_ni_por_el_error(tmp_path: Path) -> None:
    salida = tmp_path / "vapid.env"

    resultado = correr(app, ["vapid-keys", "--out", str(salida)])

    privada = _leer(salida)["VAPID_PRIVATE_KEY"]
    assert privada not in resultado.output
    assert PRIVADA not in resultado.output


@pytest.mark.skipif(sys.platform == "win32", reason="NTFS no tiene modos POSIX")
def test_el_archivo_nace_con_modo_600(tmp_path: Path) -> None:
    salida = tmp_path / "vapid.env"

    correr(app, ["vapid-keys", "--out", str(salida)])

    assert stat.S_IMODE(os.stat(salida).st_mode) == 0o600


def test_nunca_sobrescribe_un_archivo_existente(tmp_path: Path) -> None:
    salida = tmp_path / "vapid.env"
    salida.write_text("intacto", encoding="utf-8")

    resultado = correr(app, ["vapid-keys", "--out", str(salida)])

    assert resultado.exit_code == 2
    assert salida.read_text(encoding="utf-8") == "intacto"


def test_un_enlace_simbolico_como_salida_se_rechaza(tmp_path: Path) -> None:
    destino = tmp_path / "otro.env"
    enlace = tmp_path / "vapid.env"
    try:
        enlace.symlink_to(destino)
    except (OSError, NotImplementedError):
        pytest.skip("sin permiso para crear enlaces simbólicos")

    resultado = correr(app, ["vapid-keys", "--out", str(enlace)])

    assert resultado.exit_code == 2
    assert not destino.exists()


def test_una_carpeta_inexistente_sale_con_2_sin_traza(tmp_path: Path) -> None:
    resultado = correr(app, ["vapid-keys", "--out", str(tmp_path / "no" / "esta" / "v.env")])

    assert resultado.exit_code == 2
    assert "Traceback" not in resultado.output


def test_sin_out_es_un_error_de_uso() -> None:
    resultado = correr(app, ["vapid-keys"])

    assert resultado.exit_code == 2


def test_dos_corridas_dan_pares_distintos(tmp_path: Path) -> None:
    a, b = tmp_path / "a.env", tmp_path / "b.env"

    correr(app, ["vapid-keys", "--out", str(a)])
    correr(app, ["vapid-keys", "--out", str(b)])

    assert _leer(a)["VAPID_PRIVATE_KEY"] != _leer(b)["VAPID_PRIVATE_KEY"]
