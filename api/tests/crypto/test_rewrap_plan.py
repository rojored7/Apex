"""Plan de la re-envoltura de las DEK (S10-R1, US-199; S10-D54, S10-C9). # Rojo R1

`plan_rewrap(rows, target, active_kem_id)` es pura: solo filas `encrypt|index` no retiradas; con
destino `ML-KEM-768` es pendiente la que no es `ML-KEM-768` o cuelga de OTRA `kem`; con destino
`classic`, la que es `ML-KEM-768`. El orden es `(data_class, purpose, version)`. La guarda de base
también es pura: solo los nombres `_test`, `_smoke` y `_ensayo` pasan sin la bandera.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from app.core.crypto.errors import CryptoError
from app.core.crypto.rewrap import (
    REWRAP_KIND,
    WrapRowView,
    database_error,
    plan_rewrap,
)

KEM_A = UUID(int=900)
KEM_B = UUID(int=901)


def _fila(
    id_: int,
    *,
    purpose: str = "encrypt",
    clase: str = "a.clase",
    version: int = 1,
    state: str = "active",
    alg: str = "A256GCMKW",
    kem: UUID | None = None,
    provider: str = "local",
) -> WrapRowView:
    return WrapRowView(UUID(int=id_), purpose, clase, version, state, provider, alg, kem)


def test_el_tipo_del_job_es_rewrap_dek_en_el_modelo_y_en_el_schema() -> None:
    from typing import get_args

    from app.core.crypto import models, schemas

    assert REWRAP_KIND == "rewrap_dek"
    assert "rewrap_dek" in models.JOB_KINDS
    assert "rewrap_dek" in get_args(models.JobKind) and "rewrap_dek" in get_args(schemas.JobKind)
    assert any(
        "rewrap_dek" in str(getattr(c, "sqltext", ""))
        for c in models.CryptoJob.__table__.constraints
    )


def test_hacia_ml_kem_toma_las_clasicas_y_las_de_otra_kem_en_el_orden_del_plan() -> None:
    filas = [
        _fila(1, clase="b.clase", alg="ML-KEM-768", kem=KEM_A),
        _fila(2, clase="b.clase", purpose="index"),
        _fila(3, clase="a.clase", version=2),
        _fila(4, clase="a.clase", alg="ML-KEM-768", kem=KEM_B),
        _fila(5, clase="a.clase", version=1, alg="transit-aes256-gcm96", provider="openbao"),
    ]

    plan = plan_rewrap(filas, "ML-KEM-768", KEM_A)

    # (data_class, purpose, version) y, a igual clave, el id: a.clase v1 (4, 5), v2 (3), b.index (2)
    assert plan == tuple(UUID(int=i) for i in (4, 5, 3, 2))


def test_hacia_ml_kem_no_toma_las_que_ya_cuelgan_de_la_kem_activa() -> None:
    filas = [
        _fila(1, alg="ML-KEM-768", kem=KEM_A),
        _fila(2, clase="z.clase", alg="ML-KEM-768", kem=KEM_A),
    ]

    assert plan_rewrap(filas, "ML-KEM-768", KEM_A) == ()


def test_hacia_classic_solo_toma_las_ml_kem() -> None:
    filas = [
        _fila(1),
        _fila(2, clase="b.clase", alg="ML-KEM-768", kem=KEM_A),
        _fila(3, clase="c.clase", alg="transit-aes256-gcm96", provider="openbao"),
    ]

    assert plan_rewrap(filas, "classic", KEM_A) == (UUID(int=2),)
    assert plan_rewrap(filas, "classic", None) == (UUID(int=2),)


@pytest.mark.parametrize("purpose", ["sign", "kem"])
def test_solo_entran_las_dek_encrypt_e_index(purpose: str) -> None:
    alg = "reference" if purpose == "sign" else "A256GCMKW"
    filas = [_fila(1, purpose=purpose, alg=alg)]

    assert plan_rewrap(filas, "ML-KEM-768", KEM_A) == ()


def test_una_llave_retirada_nunca_entra_en_ningun_sentido() -> None:
    filas = [_fila(1, state="retired"), _fila(2, state="retired", alg="ML-KEM-768", kem=KEM_A)]

    assert plan_rewrap(filas, "ML-KEM-768", KEM_A) == ()
    assert plan_rewrap(filas, "classic", KEM_A) == ()


def test_las_decrypt_only_si_entran() -> None:
    assert plan_rewrap([_fila(1, state="decrypt_only")], "ML-KEM-768", KEM_A) == (UUID(int=1),)


def test_hacia_ml_kem_sin_kem_activa_falla_cerrado() -> None:
    with pytest.raises(CryptoError) as error:
        plan_rewrap([_fila(1)], "ML-KEM-768", None)

    assert error.value.code == "kem_missing"


def test_un_destino_desconocido_falla_cerrado() -> None:
    with pytest.raises(CryptoError) as error:
        plan_rewrap([_fila(1)], "ML-DSA-65", KEM_A)

    assert error.value.code == "unsupported"


def test_el_plan_es_determinista_y_no_depende_del_orden_de_entrada() -> None:
    filas = [_fila(i, clase=f"c{i % 3}.clase", version=i) for i in range(1, 9)]

    assert plan_rewrap(filas, "ML-KEM-768", KEM_A) == plan_rewrap(
        list(reversed(filas)), "ML-KEM-768", KEM_A
    )


# Guarda de base (S10-D3) -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "nombre", ["apex_test", "apex_smoke", "apex_ensayo", "x_test", "a_b_smoke"]
)
def test_los_nombres_de_prueba_pasan_sin_la_bandera(nombre: str) -> None:
    assert database_error(nombre, allow_real=False) is None


@pytest.mark.parametrize(
    "nombre", ["apex", "apex_prod", "apex_demo", "test", "apex_test2", "apex_Test", "apex-test", ""]
)
def test_cualquier_otro_nombre_se_rechaza_sin_la_bandera(nombre: str) -> None:
    rechazo = database_error(nombre, allow_real=False)

    assert rechazo is not None
    assert "i-know" not in rechazo  # el rechazo nunca nombra la bandera
    assert "re-envoltura.md" in rechazo


def test_con_la_bandera_pasa_cualquier_nombre() -> None:
    assert database_error("apex", allow_real=True) is None


def test_un_nombre_nulo_se_rechaza() -> None:
    assert database_error(None, allow_real=False) is not None
