"""Políticas y arranque de OpenBao para la llave `apex-sign-backup` (S10-G1; L-11, S10-D55).

Pruebas de TEXTO sobre `infra/openbao/`: no abren ningún OpenBao. La llave de respaldos se crea no
exportable y sin respaldo en claro; el api nunca la nombra; el worker solo firma y verifica; las
herramientas pueden además leerla; y la guía avisa que `--reissue-tokens` cambia TODOS los tokens.
"""

from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
OPENBAO = RAIZ / "infra" / "openbao"
POLITICAS = OPENBAO / "policies"
GUIA = RAIZ / "docs" / "operacion" / "openbao.md"
LLAVE = "apex-sign-backup"


def _leer(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _sin_comentarios(texto: str) -> str:
    return "\n".join(linea for linea in texto.splitlines() if not linea.lstrip().startswith("#"))


def test_la_politica_del_api_no_nombra_la_llave_de_respaldos() -> None:
    assert LLAVE not in _leer(POLITICAS / "apex-api.hcl")


def test_el_worker_solo_firma_y_verifica_con_la_llave_de_respaldos() -> None:
    texto = _sin_comentarios(_leer(POLITICAS / "apex-worker.hcl"))
    assert f'path "transit/sign/{LLAVE}"' in texto
    assert f'path "transit/verify/{LLAVE}"' in texto
    assert f"transit/keys/{LLAVE}" not in texto
    assert f"transit/keys/{LLAVE}/rotate" not in texto


def test_tools_firma_verifica_y_lee_la_llave_de_respaldos_sin_rotarla() -> None:
    texto = _sin_comentarios(_leer(POLITICAS / "apex-tools.hcl"))
    assert f'path "transit/sign/{LLAVE}"' in texto
    assert f'path "transit/verify/{LLAVE}"' in texto
    assert f'path "transit/keys/{LLAVE}"' in texto
    assert f"transit/keys/{LLAVE}/rotate" not in texto and f"transit/keys/{LLAVE}/*" not in texto


def test_ninguna_politica_da_acceso_comodin_a_transit() -> None:
    for archivo in POLITICAS.glob("*.hcl"):
        texto = _sin_comentarios(_leer(archivo))
        assert 'path "transit/*"' not in texto and 'path "transit/sign/*"' not in texto, archivo


def test_el_bootstrap_crea_la_llave_mldsa_no_exportable_y_sin_respaldo_en_claro() -> None:
    texto = _leer(OPENBAO / "bootstrap.sh")
    assert "asegurar_llaves_transit" in texto
    bloque = texto[texto.index("asegurar_llaves_transit()") :]
    assert LLAVE in bloque and "mldsa-65" in bloque
    assert "exportable=false" in bloque and "allow_plaintext_backup=false" in bloque
    assert "exportable=true" not in texto and "allow_plaintext_backup=true" not in texto


def test_el_bootstrap_la_asegura_en_first_install_y_en_reissue_tokens() -> None:
    texto = _leer(OPENBAO / "bootstrap.sh")
    llamadas = [m.start() for m in re.finditer(r"^\s*asegurar_llaves_transit\s*$", texto, re.M)]
    assert len(llamadas) >= 2  # una por modo; la definición no cuenta (lleva paréntesis)
    assert "--first-install" in texto and "--reissue-tokens" in texto


def test_la_guia_avisa_que_reissue_tokens_cambia_todos_los_tokens() -> None:
    texto = _leer(GUIA)
    parrafo = next(p for p in texto.split("\n\n") if "--reissue-tokens" in p and "TODOS" in p)
    for servicio in ("api", "worker", "tools"):
        assert servicio in parrafo
    assert "recre" in parrafo  # recrear los servicios con los tokens nuevos
