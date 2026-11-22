"""El inventario de llaves nunca expone material ni referencias (S6-B1, US-143; S6-D13, L-5).

Dos recorridos: el contrato OpenAPI (ninguna propiedad `wrapped_material`, `key_ref`, `material`
ni `reference` alcanzable desde la respuesta de `GET /crypto/keys`) y una respuesta real con una
fila `sign` y otra `decrypt_only` (ninguna clave con esos nombres y ningún valor con prefijo
`vault:`, `apxw1`, `local:` ni `apex-sign-audit`). Los controles prueban el recorrido con
estructuras que sí deben fallar.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto.local_provider import LocalFileProvider
from app.main import create_app
from tests.conftest import Cabeceras, CrearUsuario
from tests.crypto._bitacora import JOBS_URL, OPS_URL, sembrar_jobs, sembrar_ops
from tests.crypto.conftest import KEYS_URL, llaves_mixtas

CLAVES_PROHIBIDAS = frozenset(
    {"wrapped_material", "key_ref", "material", "reference", "public_key", "wrap_key_id", "seed"}
)
PREFIJOS_PROHIBIDOS = ("vault:", "apxw1", "apxk1", "local:", "apex-sign-audit")
SCHEMA_REF = "#/components/schemas/"


def claves_prohibidas_en_esquema(esquema: dict[str, Any], raiz: Any) -> list[str]:
    """Propiedades prohibidas alcanzables desde `raiz` siguiendo `$ref`, `items`, `anyOf`..."""
    vistos: set[str] = set()
    halladas: list[str] = []

    def visitar(nodo: Any) -> None:
        if isinstance(nodo, list):
            for hijo in nodo:
                visitar(hijo)
        elif isinstance(nodo, dict):
            ref = nodo.get("$ref")
            if isinstance(ref, str) and ref.startswith(SCHEMA_REF):
                nombre = ref.removeprefix(SCHEMA_REF)
                if nombre not in vistos:
                    vistos.add(nombre)
                    visitar(esquema["components"]["schemas"][nombre])
            for propiedad, hijo in nodo.get("properties", {}).items():
                if propiedad in CLAVES_PROHIBIDAS:
                    halladas.append(propiedad)
                visitar(hijo)
            for clave, hijo in nodo.items():
                if clave != "properties":
                    visitar(hijo)

    visitar(raiz)
    return halladas


def problemas_en_json(valor: Any, ruta: str = "$") -> list[str]:
    """Claves y valores prohibidos en una respuesta JSON ya decodificada."""
    problemas: list[str] = []
    if isinstance(valor, dict):
        for clave, hijo in valor.items():
            if clave in CLAVES_PROHIBIDAS:
                problemas.append(f"{ruta}.{clave}: clave prohibida")
            problemas += problemas_en_json(hijo, f"{ruta}.{clave}")
    elif isinstance(valor, list):
        for n, hijo in enumerate(valor):
            problemas += problemas_en_json(hijo, f"{ruta}[{n}]")
    elif isinstance(valor, str) and valor.startswith(PREFIJOS_PROHIBIDOS):
        problemas.append(f"{ruta}: valor con prefijo prohibido")
    return problemas


def test_el_contrato_openapi_del_inventario_no_declara_material(settings_prueba: Settings) -> None:
    esquema = create_app(settings_prueba, run_migrations_on_startup=False).openapi()
    operacion = esquema["paths"][KEYS_URL]["get"]

    assert claves_prohibidas_en_esquema(esquema, operacion["responses"]) == []
    assert "KeysPage" in esquema["components"]["schemas"] or any(
        "Keys" in nombre for nombre in esquema["components"]["schemas"]
    )


async def test_una_respuesta_real_no_trae_claves_ni_valores_de_material(
    app_http: AsyncClient,
    session: AsyncSession,
    bus_listo: object,
    proveedor_local: object,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
) -> None:
    await llaves_mixtas(session, proveedor_local)  # type: ignore[arg-type]
    admin = await usuario_real("admin")

    r = await app_http.get(KEYS_URL, headers=cabeceras(admin))

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert any(i["purpose"] == "sign" for i in cuerpo["items"]), "la fila sign debe estar"
    assert problemas_en_json(cuerpo) == []


def test_control_el_recorrido_detecta_claves_y_valores_prohibidos() -> None:
    sucio = {"items": [{"wrapped_material": "x"}, {"a": "vault:transit/keys/k"}, {"b": "apxw1.x"}]}
    assert len(problemas_en_json(sucio)) == 3
    assert problemas_en_json({"items": [{"a": "local:/x"}, {"a": "apex-sign-audit"}]}) != []
    assert problemas_en_json({"items": [{"data_class": "member.document", "version": 1}]}) == []
    esquema = {
        "components": {
            "schemas": {
                "A": {"properties": {"hijo": {"$ref": f"{SCHEMA_REF}B"}}},
                "B": {"properties": {"key_ref": {"type": "string"}}},
            }
        }
    }
    assert claves_prohibidas_en_esquema(esquema, {"$ref": f"{SCHEMA_REF}A"}) == ["key_ref"]


# S6-B2: la bitacora y los trabajos tampoco exponen material ni el `error` del proveedor --------


def test_el_contrato_openapi_de_ops_y_jobs_no_declara_material(settings_prueba: Settings) -> None:
    esquema = create_app(settings_prueba, run_migrations_on_startup=False).openapi()

    for ruta in (OPS_URL, JOBS_URL):
        operacion = esquema["paths"][ruta]["get"]
        assert claves_prohibidas_en_esquema(esquema, operacion["responses"]) == [], ruta
    propiedades_job = esquema["components"]["schemas"]["CryptoJobOut"]["properties"]
    propiedades_op = esquema["components"]["schemas"]["CryptoOpOut"]["properties"]
    assert "error" not in propiedades_job
    assert not {"wrapped_material", "key_ref", "error", "detail"} & set(propiedades_op)


async def test_respuestas_reales_de_ops_y_jobs_no_traen_claves_ni_valores_de_material(
    app_http: AsyncClient,
    session: AsyncSession,
    bus_listo: object,
    proveedor_local: object,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
) -> None:
    await llaves_mixtas(session, proveedor_local)  # type: ignore[arg-type]
    await sembrar_ops(session)
    await sembrar_jobs(session)  # el trabajo 4 trae un `error` con `vault:` y un token
    admin = await usuario_real("admin")

    for ruta in (OPS_URL, JOBS_URL):
        r = await app_http.get(ruta, headers=cabeceras(admin))

        assert r.status_code == 200, (ruta, r.text)
        assert r.json()["items"], ruta
        assert problemas_en_json(r.json()) == [], ruta
        assert "SECRETO" not in r.text and "vault:" not in r.text, ruta


async def test_la_fila_kem_aparece_en_el_inventario_sin_publica_ni_semilla(
    app_http: AsyncClient,
    session: AsyncSession,
    bus_listo: object,
    proveedor_local: LocalFileProvider,
    usuario_real: CrearUsuario,
    cabeceras: Cabeceras,
) -> None:
    """S10-K2 (M-11): la `kem` se lista (propósito `kem`, `ML-KEM-768`), pero ni su pública
    ni su `wrap_key_id` ni la semilla envuelta salen en la respuesta."""
    from tests.crypto._kem import crear_dek_kem, crear_kem

    fila_kem, semilla = await crear_kem(session, proveedor_local)
    await crear_dek_kem(
        session, fila_kem, semilla, data_class="member.document", version=9, state="decrypt_only"
    )
    admin = await usuario_real("admin")

    r = await app_http.get(KEYS_URL, headers=cabeceras(admin))

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    kems = [i for i in cuerpo["items"] if i["purpose"] == "kem"]
    assert [(i["data_class"], i["algorithm"]) for i in kems] == [("key.wrap", "ML-KEM-768")]
    assert any(i["wrap_algorithm"] == "ML-KEM-768" for i in cuerpo["items"])
    assert problemas_en_json(cuerpo) == []
    assert fila_kem.public_key not in r.text and str(fila_kem.id) not in {
        str(i.get("wrap_key_id")) for i in cuerpo["items"]
    }
    assert "public_key" not in r.text and "wrap_key_id" not in r.text
