"""`to_cyclonedx` pura (S10-Q1, US-197; S10-D57, L-9; blueprint cripto S10-C20). Rojo Q1.

El CBOM CycloneDX 1.6 se valida contra el esquema oficial SIN red, es determinista (reloj y número
de serie inyectados), lleva un componente por llave con `bom-ref` UUID y nunca material ni
referencias de llaves `sign`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.crypto.cbom_cyclonedx import SPEC_VERSION, to_cyclonedx
from app.core.crypto.digest import sha256_hex
from app.core.crypto.schemas import CryptoKeyOut, ProviderSummary
from tests.crypto._cyclonedx import CARPETA, ESQUEMAS, errores_de_esquema

AHORA = datetime(2026, 11, 21, 15, 0, tzinfo=UTC)
CREADA = datetime(2026, 10, 1, 12, 30, 5, tzinfo=UTC)
ROTADA = datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
SERIE = UUID("3e671687-395b-41f5-a30f-a58921a69b79")
ALGORITMO_POR_PROPOSITO = {"encrypt": "A256GCM", "index": "HMAC-SHA256", "sign": "Ed25519"}
SHA256_ESQUEMAS = {
    "bom-1.6.schema.json": "3e92dddbc30cf7f6a02b80f0942b1a4cfd4fb1c26f1dfc4310afa9d613cafb93",
    "spdx.schema.json": "baa9d3bd1ed57b6751b0887edead6b5063ff53ff7429cf85d476c6c94af0166e",
    "jsf-0.82.schema.json": "8bae002c25e723db7ee1f26afde680ae1a2b1a8f6b4b4b0fd65dc3becb090aae",
}


CLASICA = {"local": "A256GCMKW", "openbao": "transit-aes256-gcm96"}


def llave(
    data_class: str = "member.document",
    purpose: str = "encrypt",
    version: int = 1,
    *,
    state: str = "active",
    provider: str = "local",
    rotated_at: datetime | None = None,
) -> CryptoKeyOut:
    return CryptoKeyOut(
        id=uuid4(),
        purpose=purpose,  # type: ignore[arg-type]
        data_class=data_class,
        algorithm=ALGORITMO_POR_PROPOSITO[purpose],
        version=version,
        state=state,  # type: ignore[arg-type]
        provider=provider,  # type: ignore[arg-type]
        wrap_algorithm=(  # S10-K1: derivado, como el relleno de `0054`
            "reference" if purpose == "sign" else CLASICA[provider]  # type: ignore[arg-type]
        ),
        created_at=CREADA,
        rotated_at=rotated_at,
        age_days=41,
        records_count=1234,
    )


def mixtas() -> list[CryptoKeyOut]:
    return [
        llave("member.document", "encrypt", 1),
        llave("member.document", "encrypt", 2, state="decrypt_only", rotated_at=ROTADA),
        llave("member.document", "index", 1),
        llave("member.email", "encrypt", 3, state="retired", provider="openbao"),
        llave("audit.signature", "sign", 1),
    ]


def armar(
    llaves: list[CryptoKeyOut] | None = None,
    *,
    serial: UUID = SERIE,
    tls_declared: bool = False,
    app_version: str = "abc1234",
) -> dict[str, Any]:
    return to_cyclonedx(
        llaves if llaves is not None else mixtas(),
        app_version=app_version,
        generated_at=AHORA,
        serial=serial,
        provider=ProviderSummary(names=["local", "openbao"], state="ok"),
        tls_declared=tls_declared,
    )


def materiales(bom: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        c
        for c in bom["components"]
        if c["cryptoProperties"]["assetType"] == "related-crypto-material"
    ]


def algoritmos(bom: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in bom["components"] if c["cryptoProperties"]["assetType"] == "algorithm"]


def propiedades(componente: dict[str, Any]) -> dict[str, str]:
    return {p["name"]: p["value"] for p in componente["properties"]}


# Esquema ----------------------------------------------------------------------------------------


def test_los_esquemas_versionados_son_los_oficiales() -> None:
    for nombre in ESQUEMAS:
        digest = sha256_hex((CARPETA / nombre).read_bytes())
        assert digest == SHA256_ESQUEMAS[nombre], nombre


def test_el_bom_con_llaves_mixtas_cumple_el_esquema_1_6() -> None:
    assert errores_de_esquema(armar()) == []


def test_el_bom_sin_llaves_tambien_cumple_el_esquema() -> None:
    assert errores_de_esquema(armar([])) == []


def test_control_el_validador_si_rechaza_un_bom_roto() -> None:
    """Sin este control un validador vacío daría verde a todo."""
    roto = armar()
    roto["specVersion"] = 1.6
    roto["components"][0]["cryptoProperties"]["assetType"] = "inventado"
    assert len(errores_de_esquema(roto)) >= 2


def test_el_validador_no_sale_a_la_red(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def prohibido(*_a: object, **_k: object) -> None:
        raise AssertionError("el validador intentó abrir un socket")

    monkeypatch.setattr(socket.socket, "connect", prohibido)
    assert errores_de_esquema(armar()) == []


# Cabecera ---------------------------------------------------------------------------------------


def test_cabecera_del_documento() -> None:
    bom = armar(tls_declared=True, app_version="9f8e7d6")

    assert SPEC_VERSION == "1.6"
    assert bom["bomFormat"] == "CycloneDX"
    assert bom["specVersion"] == "1.6"
    assert bom["serialNumber"] == f"urn:uuid:{SERIE}"
    assert bom["version"] == 1
    assert bom["metadata"]["timestamp"] == "2026-11-21T15:00:00Z"
    app = bom["metadata"]["component"]
    assert app["type"] == "application" and app["name"] == "apex" and app["version"] == "9f8e7d6"
    props = {p["name"]: p["value"] for p in bom["metadata"]["properties"]}
    assert props["apex:provider_names"] == "local,openbao"
    assert props["apex:provider_state"] == "ok"
    assert props["apex:tls_declared"] == "true"


def test_tls_declarado_falso() -> None:
    props = {p["name"]: p["value"] for p in armar(tls_declared=False)["metadata"]["properties"]}
    assert props["apex:tls_declared"] == "false"


def test_la_fecha_sin_zona_se_toma_como_utc() -> None:
    naive = llave().model_copy(update={"created_at": datetime(2026, 10, 1, 12, 30, 5)})
    (m,) = materiales(armar([naive]))
    assert m["cryptoProperties"]["relatedCryptoMaterialProperties"]["creationDate"] == (
        "2026-10-01T12:30:05Z"
    )


# Determinismo -----------------------------------------------------------------------------------


def test_misma_entrada_mismos_bytes() -> None:
    llaves = mixtas()
    a = json.dumps(armar(llaves), sort_keys=False)
    b = json.dumps(armar(list(reversed(llaves))), sort_keys=False)
    assert a == b


def test_cambiar_el_serial_solo_cambia_el_serial() -> None:
    llaves = mixtas()
    uno = armar(llaves)
    otro = armar(llaves, serial=uuid4())
    assert uno["serialNumber"] != otro["serialNumber"]
    uno.pop("serialNumber")
    otro.pop("serialNumber")
    assert uno == otro


def test_las_llaves_van_ordenadas_por_clase_proposito_y_version() -> None:
    orden = [propiedades(m) for m in materiales(armar())]
    clave = [(p["apex:data_class"], p["apex:purpose"], int(p["apex:version"])) for p in orden]
    assert clave == sorted(clave)


# Algoritmos -------------------------------------------------------------------------------------


def test_un_componente_de_algoritmo_por_algoritmo_distinto_con_bom_ref_en_minusculas() -> None:
    refs = [c["bom-ref"] for c in algoritmos(armar())]

    assert len(refs) == len(set(refs))
    assert set(refs) == {
        "alg-a256gcm",
        "alg-hmac-sha256",
        "alg-ed25519",
        "alg-argon2id",
        "alg-sha-256",
        "alg-age",
    }


def test_sin_llaves_siguen_los_algoritmos_fijos_del_sistema() -> None:
    refs = {c["bom-ref"] for c in algoritmos(armar([]))}
    assert refs == {"alg-ed25519", "alg-argon2id", "alg-hmac-sha256", "alg-sha-256", "alg-age"}


def test_el_algoritmo_de_una_llave_nueva_aparece_sin_tocar_el_mapa() -> None:
    nueva = llave().model_copy(update={"algorithm": "ML-KEM-768"})
    refs = {c["bom-ref"] for c in algoritmos(armar([nueva]))}
    assert "alg-ml-kem-768" in refs
    assert errores_de_esquema(armar([nueva])) == []


@pytest.mark.parametrize(
    ("nombre", "primitiva"),
    [
        ("A256GCM", "ae"),
        ("HMAC-SHA256", "mac"),
        ("Ed25519", "signature"),
        ("argon2id", "kdf"),
        ("SHA-256", "hash"),
        ("age", "other"),
        ("ML-KEM-768", "kem"),
        ("ML-DSA-65", "signature"),
        ("raro", "unknown"),
    ],
)
def test_primitiva_del_algoritmo(nombre: str, primitiva: str) -> None:
    k = llave().model_copy(update={"algorithm": nombre})
    (c,) = [a for a in algoritmos(armar([k])) if a["name"] == nombre]
    assert c["type"] == "cryptographic-asset"
    assert c["cryptoProperties"]["algorithmProperties"]["primitive"] == primitiva


# Llaves -----------------------------------------------------------------------------------------


def test_un_componente_de_material_por_llave_con_bom_ref_uuid() -> None:
    llaves = mixtas()
    ms = materiales(armar(llaves))

    assert len(ms) == len(llaves)
    refs = [m["bom-ref"] for m in ms]
    assert set(refs) == {str(k.id) for k in llaves}
    for ref in refs:
        assert str(UUID(ref)) == ref


def test_el_bom_ref_no_lleva_prefijo_ni_base64_largo() -> None:
    for m in materiales(armar()):
        assert "/" not in m["bom-ref"] and len(m["bom-ref"]) == 36


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [("active", "active"), ("decrypt_only", "deactivated"), ("retired", "deactivated")],
)
def test_mapeo_de_estado_y_nunca_destroyed(estado: str, esperado: str) -> None:
    bom = armar([llave(state=estado)])
    (m,) = materiales(bom)
    datos = m["cryptoProperties"]["relatedCryptoMaterialProperties"]
    assert datos["state"] == esperado
    assert propiedades(m)["apex:state"] == estado
    assert "destroyed" not in json.dumps(bom)


@pytest.mark.parametrize(
    ("proposito", "tipo"),
    [("encrypt", "secret-key"), ("index", "secret-key"), ("sign", "private-key")],
)
def test_tipo_de_material_por_proposito(proposito: str, tipo: str) -> None:
    (m,) = materiales(armar([llave(purpose=proposito)]))
    assert m["cryptoProperties"]["relatedCryptoMaterialProperties"]["type"] == tipo


def test_datos_de_la_llave_y_referencia_al_algoritmo() -> None:
    k = llave(
        "member.email", "encrypt", 2, state="decrypt_only", provider="openbao", rotated_at=ROTADA
    )
    (m,) = materiales(armar([k]))
    datos = m["cryptoProperties"]["relatedCryptoMaterialProperties"]

    assert m["type"] == "cryptographic-asset"
    assert m["name"] == "member.email v2"
    assert datos["algorithmRef"] == "alg-a256gcm"
    assert datos["creationDate"] == "2026-10-01T12:30:05Z"
    assert "mechanism" in datos["securedBy"]
    assert propiedades(m) == {
        "apex:purpose": "encrypt",
        "apex:data_class": "member.email",
        "apex:provider": "openbao",
        "apex:version": "2",
        "apex:state": "decrypt_only",
        "apex:rotated_at": "2026-11-01T08:00:00Z",
        "apex:wrap_algorithm": "transit-aes256-gcm96",  # S10-K1
    }


def test_sin_rotacion_no_hay_propiedad_rotated_at() -> None:
    (m,) = materiales(armar([llave()]))
    assert "apex:rotated_at" not in propiedades(m)


def test_la_referencia_de_algoritmo_de_cada_llave_existe_en_el_bom() -> None:
    bom = armar()
    refs = {c["bom-ref"] for c in algoritmos(bom)}
    for m in materiales(bom):
        assert m["cryptoProperties"]["relatedCryptoMaterialProperties"]["algorithmRef"] in refs


def test_los_bom_ref_son_unicos_en_todo_el_documento() -> None:
    bom = armar()
    refs = [c["bom-ref"] for c in bom["components"]] + [bom["metadata"]["component"]["bom-ref"]]
    assert len(refs) == len(set(refs))


# Sin material (S6-D57) --------------------------------------------------------------------------


def test_nada_de_material_ni_referencias_ni_conteos() -> None:
    texto = json.dumps(armar())
    for prohibido in (
        "wrapped",
        "public_key",
        "publicKey",
        "vault:",
        "apex-sign",
        "local:",
        "records_count",
        "age_days",
        "wrap_key_id",
    ):
        assert prohibido not in texto, prohibido


def test_una_llave_sign_solo_trae_datos_de_inventario() -> None:
    (m,) = materiales(armar([llave("audit.signature", "sign", provider="openbao")]))
    assert set(m) == {"type", "bom-ref", "name", "cryptoProperties", "properties"}
    assert set(m["cryptoProperties"]) == {"assetType", "relatedCryptoMaterialProperties"}
    assert set(m["cryptoProperties"]["relatedCryptoMaterialProperties"]) == {
        "type",
        "state",
        "algorithmRef",
        "creationDate",
        "securedBy",
    }
