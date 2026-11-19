"""Variables `VAPID_*` y cubetas del portal en `Settings` (S10-W0-2; S10-D38, S10-D43, M-7).

El api arranca con la llave pública VAPID sola; la privada solo la reciben `worker` y `tools`, y la
regla «las tres o ninguna» rige en el arranque del worker cuando el push está encendido. Ningún
error nombra un valor: solo el nombre de la variable.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.config import ConfigError, Settings, load_settings
from tests.core.test_config import escribir_env

VAPID_NOMBRES = ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT")
OCHO_USER_PORTAL: dict[str, int] = {
    "USER_PORTAL_READ_LIMIT_PER_MIN": 120,
    "USER_PORTAL_WRITE_LIMIT_PER_MIN": 20,
    "USER_PORTAL_WRITE_LIMIT_PER_DAY": 200,
    "USER_PORTAL_REVEAL_LIMIT_PER_MIN": 10,
    "USER_PORTAL_REVEAL_LIMIT_PER_DAY": 100,
    "USER_PORTAL_RECEIPT_LIMIT_PER_MIN": 10,
    "USER_PORTAL_RECEIPT_LIMIT_PER_DAY": 50,
    "USER_PASSWORD_CHANGE_LIMIT_PER_15MIN": 5,
}


def _b64url(crudo: bytes) -> str:
    return base64.urlsafe_b64encode(crudo).rstrip(b"=").decode("ascii")


# Forma de una pública VAPID: punto P-256 sin comprimir (65 bytes, el primero 0x04) en base64url.
PUBLICA = _b64url(b"\x04" + bytes(range(64)))
PRIVADA = _b64url(bytes(range(200, 232)))
SUJETO = "mailto:operacion@ejemplo.co"


def _cargar(tmp_path: Path, **cambios: str | None) -> Settings:
    return load_settings(env_file=escribir_env(tmp_path, **cambios))


def test_config_portal_expone_las_reglas_puras() -> None:
    from app.core import config_portal

    assert config_portal.VAPID_NAMES == VAPID_NOMBRES
    assert callable(config_portal.vapid_problems)
    assert callable(config_portal.valid_vapid_subject)


def test_las_tres_vapid_son_campos_y_la_privada_es_secretstr_sin_valor_por_defecto() -> None:
    for nombre in VAPID_NOMBRES:
        assert nombre in Settings.model_fields, nombre
        assert Settings.model_fields[nombre].default is None, nombre
    assert Settings.model_fields["VAPID_PRIVATE_KEY"].annotation == SecretStr | None


def test_sin_ninguna_vapid_el_api_arranca(tmp_path: Path) -> None:
    s = _cargar(tmp_path)
    assert (s.VAPID_PUBLIC_KEY, s.VAPID_PRIVATE_KEY, s.VAPID_SUBJECT) == (None, None, None)


def test_el_api_arranca_con_la_publica_sola(tmp_path: Path) -> None:
    """M-7: el api solo sirve la pública; no exige la privada ni el sujeto."""
    s = _cargar(tmp_path, VAPID_PUBLIC_KEY=PUBLICA)
    assert s.VAPID_PUBLIC_KEY == PUBLICA
    assert s.VAPID_PRIVATE_KEY is None


def test_vapid_en_blanco_equivale_a_ausente(tmp_path: Path) -> None:
    """Compose interpola `${X:-}` como cadena vacía."""
    s = _cargar(tmp_path, VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="  ", VAPID_SUBJECT="")
    assert (s.VAPID_PUBLIC_KEY, s.VAPID_PRIVATE_KEY, s.VAPID_SUBJECT) == (None, None, None)


def test_las_tres_juntas_se_cargan_y_la_privada_no_sale_en_repr(tmp_path: Path) -> None:
    s = _cargar(tmp_path, VAPID_PUBLIC_KEY=PUBLICA, VAPID_PRIVATE_KEY=PRIVADA, VAPID_SUBJECT=SUJETO)
    assert isinstance(s.VAPID_PRIVATE_KEY, SecretStr)
    assert s.VAPID_PRIVATE_KEY.get_secret_value() == PRIVADA
    assert PRIVADA not in repr(s) and PRIVADA not in str(s)


def test_la_privada_sin_la_publica_falla_nombrando_la_publica_y_nunca_el_valor(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError) as excinfo:
        _cargar(tmp_path, VAPID_PRIVATE_KEY=PRIVADA)
    assert "VAPID_PUBLIC_KEY" in excinfo.value.missing
    assert PRIVADA not in str(excinfo.value)


@pytest.mark.parametrize("publica", ["no-es-base64!", "AAAA", _b64url(b"\x02" + bytes(64))])
def test_una_publica_con_mala_forma_es_invalida_sin_citar_el_valor(
    tmp_path: Path, publica: str
) -> None:
    with pytest.raises(ConfigError) as excinfo:
        _cargar(tmp_path, VAPID_PUBLIC_KEY=publica)
    assert "VAPID_PUBLIC_KEY" in excinfo.value.invalid
    assert publica not in str(excinfo.value)


@pytest.mark.parametrize(
    "sujeto",
    ["mailto:operacion@ejemplo.co", "https://ejemplo.co/contacto", "https://ejemplo.co"],
)
def test_vapid_subject_con_forma_se_acepta(tmp_path: Path, sujeto: str) -> None:
    assert _cargar(tmp_path, VAPID_PUBLIC_KEY=PUBLICA, VAPID_SUBJECT=sujeto).VAPID_SUBJECT == sujeto


@pytest.mark.parametrize(
    "sujeto",
    [
        "operacion@ejemplo.co",
        "http://ejemplo.co",
        "mailto:",
        "mailto:sin-arroba",
        "https://",
        "ftp://ejemplo.co",
        "https://usuario:clave@ejemplo.co",
    ],
)
def test_vapid_subject_sin_forma_es_invalido_sin_citar_el_valor(
    tmp_path: Path, sujeto: str
) -> None:
    with pytest.raises(ConfigError) as excinfo:
        _cargar(tmp_path, VAPID_PUBLIC_KEY=PUBLICA, VAPID_SUBJECT=sujeto)
    assert "VAPID_SUBJECT" in excinfo.value.invalid
    assert sujeto not in str(excinfo.value)


def test_vapid_problems_es_pura_y_solo_devuelve_nombres() -> None:
    from app.core.config_portal import vapid_problems

    assert vapid_problems(public=None, private=None, subject=None, require_all=False) == ([], [])
    assert vapid_problems(public=PUBLICA, private=None, subject=None, require_all=False) == ([], [])
    faltan, invalidas = vapid_problems(public=None, private=None, subject=None, require_all=True)
    assert faltan == list(VAPID_NOMBRES) and invalidas == []
    faltan, invalidas = vapid_problems(
        public="xx", private=PRIVADA, subject="http://x", require_all=True
    )
    assert faltan == [] and invalidas == ["VAPID_PUBLIC_KEY", "VAPID_SUBJECT"]
    faltan, _ = vapid_problems(public=None, private=PRIVADA, subject=None, require_all=False)
    assert faltan == ["VAPID_PUBLIC_KEY"]


@pytest.mark.parametrize("ausente", VAPID_NOMBRES)
def test_el_worker_con_push_encendido_y_sin_una_de_las_tres_falla_nombrandola(
    tmp_path: Path, ausente: str
) -> None:
    from app.core.config import check_vapid_for_worker

    valores = {
        "VAPID_PUBLIC_KEY": PUBLICA,
        "VAPID_PRIVATE_KEY": PRIVADA,
        "VAPID_SUBJECT": SUJETO,
    }
    valores[ausente] = ""
    try:
        s = _cargar(tmp_path, **valores)
    except ConfigError as exc:  # la privada sin la pública ya cae en el arranque común
        assert ausente == "VAPID_PUBLIC_KEY" and "VAPID_PUBLIC_KEY" in exc.missing
        return
    with pytest.raises(ConfigError) as excinfo:
        check_vapid_for_worker(s, push_enabled=True)
    assert excinfo.value.missing == [ausente]
    texto = str(excinfo.value)
    assert ausente in texto
    assert PRIVADA not in texto and PUBLICA not in texto and SUJETO not in texto


def test_el_worker_con_push_apagado_no_exige_ninguna(tmp_path: Path) -> None:
    from app.core.config import check_vapid_for_worker

    check_vapid_for_worker(_cargar(tmp_path), push_enabled=False)


def test_el_worker_con_push_encendido_y_las_tres_arranca(tmp_path: Path) -> None:
    from app.core.config import check_vapid_for_worker

    s = _cargar(tmp_path, VAPID_PUBLIC_KEY=PUBLICA, VAPID_PRIVATE_KEY=PRIVADA, VAPID_SUBJECT=SUJETO)
    check_vapid_for_worker(s, push_enabled=True)


def test_las_ocho_cubetas_del_portal_tienen_su_variable_con_el_tope_del_plan(
    tmp_path: Path,
) -> None:
    """S10-D43, S10-D77 (9): ocho variables `USER_*`, todas positivas."""
    s = _cargar(tmp_path)
    for nombre, tope in OCHO_USER_PORTAL.items():
        assert nombre in Settings.model_fields, nombre
        assert getattr(s, nombre) == tope, nombre
    for nombre in OCHO_USER_PORTAL:
        for malo in ("0", "-1"):
            with pytest.raises(ConfigError) as excinfo:
                _cargar(tmp_path, **{nombre: malo})
            assert nombre in excinfo.value.invalid


def test_config_py_no_pasa_de_800_lineas() -> None:
    import app.core.config as modulo

    lineas = Path(modulo.__file__).read_text(encoding="utf-8").count("\n")
    assert lineas <= 800, lineas
