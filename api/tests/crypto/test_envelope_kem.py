"""La envoltura `apxk1` de `core/crypto/envelope.py` (S10-K2, US-198; S10-D50, D52, D91). # Rojo K2

- H-1: `KemEnvelope.seal` sella con la pública DERIVADA de la semilla, aunque la `public_key` de la
  fila esté alterada; el keyring no confía en la columna.
- M-11: la semilla se abre bajo demanda (`bytearray`) y queda en ceros al terminar cada operación.
- S10-D91: la semilla clásica va atada a su fila (`id || semilla`); la envuelta para otra no abre.
- `Unwrapper.open_row(fila, session=)` abre una DEK `ML-KEM-768` con la fila `kem` de `wrap_key_id`;
  una etiqueta mala, una `kem` retirada o una fila que no es `kem` dan `unwrap_failed`.
Corre sin base: la sesión es un doble con `get`.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.crypto import kem
from app.core.crypto.envelope import (
    ClassicEnvelope,
    KemEnvelope,
    KemWrapRejected,
    Unwrapper,
    envelope_for_new,
    seal_kem_seed,
)
from app.core.crypto.errors import CryptoError
from app.core.crypto.local_provider import LocalFileProvider


class _Sesion:
    def __init__(self, *filas: Any) -> None:
        self._filas = {f.id: f for f in filas}
        self.pedidas: list[UUID] = []

    async def get(self, _modelo: Any, id_: UUID) -> Any:
        self.pedidas.append(id_)
        return self._filas.get(id_)


async def _fila_kem(
    proveedor: LocalFileProvider, semilla: bytearray, **cambios: Any
) -> SimpleNamespace:
    kem_id = uuid4()
    sellada = await seal_kem_seed(proveedor, semilla, kem_id)
    base: dict[str, Any] = {
        "id": kem_id,
        "purpose": "kem",
        "state": "active",
        "provider": sellada.provider,
        "wrap_algorithm": sellada.wrap_algorithm,
        "wrapped_material": sellada.material,
        "wrap_key_id": None,
        "public_key": kem.public_from_seed(semilla),
    }
    return SimpleNamespace(**(base | cambios))


def _cargador(semilla: bytearray) -> Any:
    entregadas: list[bytearray] = []

    async def cargar() -> bytearray:
        copia = bytearray(semilla)
        entregadas.append(copia)
        return copia

    cargar.entregadas = entregadas  # type: ignore[attr-defined]
    return cargar


def _resolver(local: LocalFileProvider) -> Any:
    return lambda _nombre: local


def _fila_dek(kem_id: UUID, material: bytes, **cambios: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "id": uuid4(),
        "provider": "local",
        "wrap_algorithm": "ML-KEM-768",
        "wrapped_material": material,
        "wrap_key_id": kem_id,
    }
    return SimpleNamespace(**(base | cambios))


async def test_seal_usa_la_semilla_y_declara_la_fila_kem() -> None:
    semilla = kem.new_seed()
    cargador = _cargador(semilla)
    kem_id, key_id, dek = uuid4(), uuid4(), bytearray(os.urandom(32))
    sellada = await KemEnvelope(kem_id, "local", cargador).seal(dek, key_id=key_id)

    assert (sellada.wrap_algorithm, sellada.wrap_key_id, sellada.provider) == (
        "ML-KEM-768",
        kem_id,
        "local",
    )
    assert len(sellada.material) == kem.KEM_WRAPPED_LEN
    assert kem.kem_open(semilla, sellada.material, key_id, kem_id) == bytes(dek)


async def test_una_fila_con_la_publica_alterada_igual_se_sella_con_la_derivada(
    proveedor_local: LocalFileProvider,
) -> None:
    semilla = kem.new_seed()
    alterada = kem.public_from_seed(kem.new_seed())
    fila = await _fila_kem(proveedor_local, semilla, public_key=alterada)
    abridor = Unwrapper(_resolver(proveedor_local))
    key_id, dek = uuid4(), bytearray(os.urandom(32))

    sellada = await abridor.kem_envelope(fila).seal(dek, key_id=key_id)

    assert kem.kem_open(semilla, sellada.material, key_id, fila.id) == bytes(dek)
    fila_dek = _fila_dek(fila.id, sellada.material, id=key_id)
    assert await abridor.open_row(fila_dek, session=_Sesion(fila)) == bytes(dek)


async def test_la_semilla_queda_en_ceros_tras_sellar_y_tras_abrir() -> None:
    semilla = kem.new_seed()
    cargador = _cargador(semilla)
    envoltura = KemEnvelope(uuid4(), "local", cargador)
    key_id, dek = uuid4(), bytearray(os.urandom(32))
    sellada = await envoltura.seal(dek, key_id=key_id)
    await envoltura.open(sellada.material, key_id=key_id)

    assert len(cargador.entregadas) == 2
    assert all(not any(copia) for copia in cargador.entregadas)
    assert any(semilla)  # la original del test sigue intacta


async def test_la_semilla_queda_en_ceros_aunque_el_sellado_falle() -> None:
    cargador = _cargador(kem.new_seed())
    with pytest.raises(CryptoError):
        await KemEnvelope(uuid4(), "local", cargador).seal(bytearray(b"corta"), key_id=uuid4())
    assert not any(cargador.entregadas[0])


async def test_open_row_abre_la_dek_con_la_semilla_de_la_kem(
    proveedor_local: LocalFileProvider,
) -> None:
    semilla = kem.new_seed()
    fila_kem = await _fila_kem(proveedor_local, semilla)
    dek, key_id = os.urandom(32), uuid4()
    material = kem.kem_seal(semilla, dek, key_id, fila_kem.id)
    sesion = _Sesion(fila_kem)

    abierta = await Unwrapper(_resolver(proveedor_local)).open_row(
        _fila_dek(fila_kem.id, material, id=key_id), session=sesion
    )

    assert abierta == dek and sesion.pedidas == [fila_kem.id]


@pytest.mark.parametrize("estropicio", ["etiqueta", "otra_fila", "otra_kem"])
async def test_una_envoltura_que_no_verifica_es_kem_wrap_rejected(
    proveedor_local: LocalFileProvider, estropicio: str
) -> None:
    semilla = kem.new_seed()
    fila_kem = await _fila_kem(proveedor_local, semilla)
    key_id = uuid4()
    material = bytearray(kem.kem_seal(semilla, os.urandom(32), key_id, fila_kem.id))
    fila_id = key_id
    if estropicio == "etiqueta":
        material[-1] ^= 1
    elif estropicio == "otra_fila":
        fila_id = uuid4()
    else:
        material = bytearray(kem.kem_seal(semilla, os.urandom(32), key_id, uuid4()))
    with pytest.raises(KemWrapRejected) as error:
        await Unwrapper(_resolver(proveedor_local)).open_row(
            _fila_dek(fila_kem.id, bytes(material), id=fila_id), session=_Sesion(fila_kem)
        )
    assert error.value.code == "unwrap_failed"


async def test_una_dek_sellada_por_quien_solo_tiene_la_publica_no_abre(
    proveedor_local: LocalFileProvider,
) -> None:
    """H-1: con solo la pública cualquiera produce un `enc || ct`; sin la etiqueta no entra."""
    semilla = kem.new_seed()
    fila_kem = await _fila_kem(proveedor_local, semilla)
    atacante = kem.new_seed()
    key_id = uuid4()
    plantada = kem.kem_seal(atacante, b"\x07" * 32, key_id, fila_kem.id)
    with pytest.raises(KemWrapRejected):
        await Unwrapper(_resolver(proveedor_local)).open_row(
            _fila_dek(fila_kem.id, plantada, id=key_id), session=_Sesion(fila_kem)
        )


@pytest.mark.parametrize("cambios", [{"state": "retired"}, {"purpose": "encrypt"}])
async def test_la_kem_retirada_o_que_no_es_kem_no_abre(
    proveedor_local: LocalFileProvider, cambios: dict[str, str]
) -> None:
    semilla = kem.new_seed()
    fila_kem = await _fila_kem(proveedor_local, semilla, **cambios)
    key_id = uuid4()
    material = kem.kem_seal(semilla, os.urandom(32), key_id, fila_kem.id)
    with pytest.raises(CryptoError) as error:
        await Unwrapper(_resolver(proveedor_local)).open_row(
            _fila_dek(fila_kem.id, material, id=key_id), session=_Sesion(fila_kem)
        )
    assert error.value.code == "unwrap_failed"


async def test_sin_la_fila_kem_o_sin_sesion_no_abre(proveedor_local: LocalFileProvider) -> None:
    abridor = Unwrapper(_resolver(proveedor_local))
    huerfana = _fila_dek(uuid4(), b"x" * kem.KEM_WRAPPED_LEN)
    with pytest.raises(CryptoError) as sin_fila:
        await abridor.open_row(huerfana, session=_Sesion())
    assert sin_fila.value.code == "unwrap_failed"
    with pytest.raises(CryptoError) as sin_sesion:
        await abridor.open_row(huerfana)
    assert sin_sesion.value.code == "unsupported"


async def test_la_semilla_clasica_va_atada_a_su_fila(proveedor_local: LocalFileProvider) -> None:
    """S10-D91: el texto claro es `id || semilla`; el material copiado a otra fila falla."""
    semilla = kem.new_seed()
    fila = await _fila_kem(proveedor_local, semilla)
    abridor = Unwrapper(_resolver(proveedor_local))
    assert bytes(await abridor.open_kem_seed(fila)) == bytes(semilla)
    copiada = SimpleNamespace(**(vars(fila) | {"id": uuid4()}))
    with pytest.raises(CryptoError) as error:
        await abridor.open_kem_seed(copiada)
    assert error.value.code == "unwrap_failed"
    material_sin_atar = await proveedor_local.wrap(bytes(semilla))
    sin_atar = SimpleNamespace(**(vars(fila) | {"wrapped_material": material_sin_atar}))
    with pytest.raises(CryptoError):
        await abridor.open_kem_seed(sin_atar)


async def test_envelope_for_new_usa_la_kem_si_se_la_dan(proveedor_local: LocalFileProvider) -> None:
    assert isinstance(envelope_for_new(proveedor_local), ClassicEnvelope)
    envoltura = KemEnvelope(uuid4(), "local", _cargador(kem.new_seed()))
    assert envelope_for_new(proveedor_local, kem=envoltura) is envoltura


async def test_la_semilla_copiada_a_una_fila_de_dek_no_se_carga(
    proveedor_local: LocalFileProvider,
) -> None:
    """Revisión K2 (M-11): `id || semilla` no es una DEK; ni la fila `kem` se abre como DEK."""
    semilla = kem.new_seed()
    fila_kem = await _fila_kem(proveedor_local, semilla)
    abridor = Unwrapper(_resolver(proveedor_local))
    copiada = SimpleNamespace(
        id=uuid4(),
        provider="local",
        wrap_algorithm="A256GCMKW",
        wrapped_material=fila_kem.wrapped_material,
        wrap_key_id=None,
        purpose="encrypt",
    )
    with pytest.raises(CryptoError) as largo:
        await abridor.open_row(copiada)
    assert largo.value.code == "unwrap_failed"
    with pytest.raises(CryptoError) as propia:
        await abridor.open_row(fila_kem)
    assert propia.value.code == "unwrap_failed"


async def test_una_kem_decrypt_only_abre_pero_no_sella(proveedor_local: LocalFileProvider) -> None:
    semilla = kem.new_seed()
    fila = await _fila_kem(proveedor_local, semilla, state="decrypt_only")
    envoltura = Unwrapper(_resolver(proveedor_local)).kem_envelope(fila)
    with pytest.raises(CryptoError) as error:
        await envoltura.seal(bytearray(os.urandom(32)), key_id=uuid4())
    assert error.value.code == "unsupported"


# S10-K3 (US-198; S10-D51): `envelope_for_new_dek` elige la envoltura de las DEK nuevas ----------


class _SesionConKem:
    """Doble de la sesión: `execute` entrega la fila `kem` activa (o ninguna)."""

    def __init__(self, fila: Any) -> None:
        self._fila = fila

    async def scalar(self, _consulta: Any) -> Any:
        return self._fila


async def test_envelope_for_new_dek_clasica_no_toca_la_sesion(
    proveedor_local: LocalFileProvider,
) -> None:
    from app.core.crypto.envelope import envelope_for_new_dek

    envoltura = await envelope_for_new_dek(
        None, proveedor_local, lambda _n: proveedor_local, "classic"
    )  # type: ignore[arg-type]

    assert isinstance(envoltura, ClassicEnvelope)


async def test_envelope_for_new_dek_ml_kem_sella_apxk1_con_la_kem_activa(
    proveedor_local: LocalFileProvider,
) -> None:
    from app.core.crypto.envelope import envelope_for_new_dek

    semilla = kem.new_seed()
    fila = await _fila_kem(proveedor_local, semilla)
    envoltura = await envelope_for_new_dek(
        _SesionConKem(fila),  # type: ignore[arg-type]
        proveedor_local,
        lambda _n: proveedor_local,
        "ML-KEM-768",
    )

    key_id = uuid4()
    sellada = await envoltura.seal(os.urandom(32), key_id=key_id)

    assert (sellada.wrap_algorithm, sellada.wrap_key_id) == ("ML-KEM-768", fila.id)
    assert sellada.material.startswith(b"apxk1")


async def test_envelope_for_new_dek_ml_kem_sin_kem_es_kem_missing(
    proveedor_local: LocalFileProvider,
) -> None:
    from app.core.crypto.envelope import envelope_for_new_dek

    with pytest.raises(CryptoError) as error:
        await envelope_for_new_dek(
            _SesionConKem(None),  # type: ignore[arg-type]
            proveedor_local,
            lambda _n: proveedor_local,
            "ML-KEM-768",
        )

    assert error.value.code == "kem_missing"


async def test_envelope_for_new_dek_rechaza_un_valor_desconocido(
    proveedor_local: LocalFileProvider,
) -> None:
    from app.core.crypto.envelope import envelope_for_new_dek

    with pytest.raises(CryptoError) as error:
        await envelope_for_new_dek(None, proveedor_local, lambda _n: proveedor_local, "hybrid")  # type: ignore[arg-type]

    assert error.value.code == "unsupported"


def test_configured_wrap_alg_lee_settings_y_sin_configuracion_es_clasica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.core.config import ConfigError
    from app.core.crypto import envelope

    monkeypatch.setattr(
        envelope, "get_settings", lambda: SimpleNamespace(CRYPTO_WRAP_ALG="ML-KEM-768")
    )
    assert envelope.configured_wrap_alg() == "ML-KEM-768"

    def sin_configuracion() -> None:
        raise ConfigError(missing=["DATABASE_URL"], invalid=[])

    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setattr(envelope, "get_settings", sin_configuracion)
    assert envelope.configured_wrap_alg() == "classic"  # solo en desarrollo (PY-L4)


@pytest.mark.parametrize("entorno", ["production", None, "otra-cosa"])
def test_en_produccion_una_configuracion_no_cargable_se_propaga(
    monkeypatch: pytest.MonkeyPatch, entorno: str | None
) -> None:
    """PY-L4 (V7, S10-D106): en producción (o con `ENV` ausente o inválido: falla cerrado) un
    `ConfigError` NO cae a `classic`: el proceso real ya cargó `Settings`; no poder es un error."""
    from app.core.config import ConfigError
    from app.core.crypto import envelope

    def sin_configuracion() -> None:
        raise ConfigError(missing=["DATABASE_URL"], invalid=[])

    from app.core.config_env import is_production_env

    monkeypatch.setattr(
        envelope, "is_production_env", is_production_env
    )  # la real, no la de conftest
    if entorno is None:
        monkeypatch.delenv("ENV", raising=False)
    else:
        monkeypatch.setenv("ENV", entorno)
    monkeypatch.chdir("/")  # sin `.env` que dé un `ENV`
    monkeypatch.setattr(envelope, "get_settings", sin_configuracion)
    with pytest.raises(ConfigError):
        envelope.configured_wrap_alg()


def test_configured_wrap_alg_no_traga_otros_errores(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.crypto import envelope

    def roto() -> None:
        raise RuntimeError("otro fallo")

    monkeypatch.setattr(envelope, "get_settings", roto)
    with pytest.raises(RuntimeError):
        envelope.configured_wrap_alg()
