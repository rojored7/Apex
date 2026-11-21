"""CBOM en CycloneDX 1.6: formato adicional de `GET /crypto/cbom` y del CLI `cbom` (S10-Q1,
US-197; S10-D57, L-9; S10-C20).

`to_cyclonedx` es pura y determinista: sin sesión, reloj, entorno ni proveedor (la fecha y el
número de serie los inyecta quien llama) y sin importar `app.modules` ni `core.audit*`. No cambia
el JSON de `build_cbom` (US-146).

Qué sale:

- un componente `cryptographic-asset` / `algorithm` por algoritmo distinto (los de las llaves más
  los fijos del sistema), con `bom-ref = alg-<nombre en minúsculas>`;
- un componente `cryptographic-asset` / `related-crypto-material` por llave, con `bom-ref` = el
  UUID de la fila (sin prefijo: un prefijo largo dispara el detector de base64 de
  `test_cbom_no_key_material.py`), `type` `secret-key` (`encrypt`, `index`) o `private-key`
  (`sign`, `kem`), la fecha de creación, el estado NIST y `securedBy`.

Estado: `active` -> `active`; `decrypt_only` y `retired` -> `deactivated`, nunca `destroyed` (las
llaves no se borran, ADR-002); el estado real viaja en `apex:state`.

Nunca salen material, referencias de llaves `sign`, claves públicas, conteos de registros ni la
edad (S6-D57): el componente se arma campo por campo desde `CryptoKeyOut`, no por volcado.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal
from uuid import UUID

from app.core.crypto.cbom import CBOM_FORMAT, FIXED_ALGORITHMS, _iso, build_cbom
from app.core.crypto.schemas import CryptoKeyOut, ProviderSummary

BOM_FORMAT: Final = "CycloneDX"
SPEC_VERSION: Final = "1.6"
AUDIT_FORMAT: Final = "CycloneDX/1.6"
MEDIA_TYPE: Final = "application/vnd.cyclonedx+json; version=1.6"
APP_REF: Final = "apex"
UNSPECIFIED: Final = "unspecified"

_NO_REF: Final = re.compile(r"[^a-z0-9._-]+")

_ESTADO_NIST: Final = {"active": "active", "decrypt_only": "deactivated", "retired": "deactivated"}
_TIPO_DE_MATERIAL: Final = {
    "encrypt": "secret-key",
    "index": "secret-key",
    "sign": "private-key",
    "kem": "private-key",
}
_PRIMITIVA: Final = {
    "a256gcm": "ae",
    "hmac-sha256": "mac",
    "ed25519": "signature",
    "argon2id": "kdf",
    "sha-256": "hash",
    "age": "other",
}
_PRIMITIVA_POR_PREFIJO: Final = (("ml-kem", "kem"), ("ml-dsa", "signature"))


def _ref_algoritmo(nombre: str) -> str:
    return "alg-" + _NO_REF.sub("-", nombre.lower()).strip("-")


def _primitiva(nombre: str) -> str:
    minusculas = nombre.lower()
    if minusculas in _PRIMITIVA:
        return _PRIMITIVA[minusculas]
    for prefijo, primitiva in _PRIMITIVA_POR_PREFIJO:
        if minusculas.startswith(prefijo):
            return primitiva
    return "unknown"


def _algoritmo(nombre: str) -> dict[str, Any]:
    return {
        "type": "cryptographic-asset",
        "bom-ref": _ref_algoritmo(nombre),
        "name": nombre,
        "cryptoProperties": {
            "assetType": "algorithm",
            "algorithmProperties": {"primitive": _primitiva(nombre)},
        },
    }


def _propiedad(nombre: str, valor: str) -> dict[str, str]:
    return {"name": nombre, "value": valor}


def _material(k: CryptoKeyOut) -> dict[str, Any]:
    # `wrap_algorithm` llega con S10-K1; hasta entonces el mecanismo no está especificado.
    envoltura: str | None = getattr(k, "wrap_algorithm", None)
    propiedades = [
        _propiedad("apex:purpose", k.purpose),
        _propiedad("apex:data_class", k.data_class),
        _propiedad("apex:provider", k.provider),
        _propiedad("apex:version", str(k.version)),
        _propiedad("apex:state", k.state),
    ]
    if envoltura:
        propiedades.append(_propiedad("apex:wrap_algorithm", envoltura))
    if k.rotated_at is not None:
        propiedades.append(_propiedad("apex:rotated_at", str(_iso(k.rotated_at))))
    return {
        "type": "cryptographic-asset",
        "bom-ref": str(k.id),
        "name": f"{k.data_class} v{k.version}",
        "cryptoProperties": {
            "assetType": "related-crypto-material",
            "relatedCryptoMaterialProperties": {
                "type": _TIPO_DE_MATERIAL.get(k.purpose, "key"),
                "state": _ESTADO_NIST[k.state],
                "algorithmRef": _ref_algoritmo(k.algorithm),
                "creationDate": _iso(k.created_at),
                "securedBy": {"mechanism": envoltura or UNSPECIFIED},
            },
        },
        "properties": propiedades,
    }


def to_cyclonedx(
    keys: Sequence[CryptoKeyOut],
    *,
    app_version: str,
    generated_at: datetime,
    serial: UUID,
    provider: ProviderSummary,
    tls_declared: bool,
) -> dict[str, Any]:
    ordenadas = sorted(keys, key=lambda k: (k.data_class, k.purpose, k.version, str(k.id)))
    nombres = {a["algorithm"] for a in FIXED_ALGORITHMS} | {k.algorithm for k in ordenadas}
    por_ref: dict[str, str] = {}
    for nombre in sorted(nombres, key=lambda n: (n.lower(), n)):
        ref = _ref_algoritmo(nombre)
        if por_ref.setdefault(ref, nombre) != nombre:  # un `bom-ref` repetido invalida el BOM
            raise ValueError(f"dos algoritmos distintos comparten el bom-ref {ref}")
    algoritmos = [_algoritmo(nombre) for _, nombre in sorted(por_ref.items())]
    return {
        "bomFormat": BOM_FORMAT,
        "specVersion": SPEC_VERSION,
        "serialNumber": f"urn:uuid:{serial}",
        "version": 1,
        "metadata": {
            "timestamp": _iso(generated_at),
            "component": {
                "type": "application",
                "bom-ref": APP_REF,
                "name": "apex",
                "version": app_version,
            },
            "properties": [
                _propiedad("apex:provider_names", ",".join(provider.names)),
                _propiedad("apex:provider_state", provider.state),
                _propiedad("apex:tls_declared", "true" if tls_declared else "false"),
            ],
        },
        "components": [*algoritmos, *(_material(k) for k in ordenadas)],
    }


CbomFormat = Literal["json", "cyclonedx"]


@dataclass(frozen=True, slots=True)
class RenderedCbom:
    """El cuerpo ya serializado y lo que la ruta y el CLI necesitan para entregarlo y auditarlo."""

    body: bytes
    audit_format: str
    extension: str
    media_type: str


def render_cbom(
    formato: CbomFormat,
    keys: Sequence[CryptoKeyOut],
    *,
    app_version: str,
    generated_at: datetime,
    serial: UUID,
    provider: ProviderSummary,
    tls_declared: bool,
) -> RenderedCbom:
    """Arma y serializa el CBOM en `formato`; es el único sitio que une los dos formatos, para
    que la ruta y el CLI (S10-Q1) no puedan divergir. `serial` solo se usa en `cyclonedx`."""
    if formato == "cyclonedx":
        documento = to_cyclonedx(
            keys,
            app_version=app_version,
            generated_at=generated_at,
            serial=serial,
            provider=provider,
            tls_declared=tls_declared,
        )
        etiqueta, extension, tipo = AUDIT_FORMAT, "cdx.json", MEDIA_TYPE
    else:
        documento = build_cbom(
            keys,
            app_version=app_version,
            generated_at=generated_at,
            provider=provider,
            tls_declared=tls_declared,
        )
        etiqueta, extension, tipo = CBOM_FORMAT, "json", "application/json; charset=utf-8"
    cuerpo = json.dumps(documento, ensure_ascii=False, indent=2).encode("utf-8")
    return RenderedCbom(body=cuerpo, audit_format=etiqueta, extension=extension, media_type=tipo)
