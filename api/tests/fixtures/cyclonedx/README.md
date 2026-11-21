# Esquemas de CycloneDX 1.6 (S10-Q1)

Copias sin cambios del repositorio oficial `CycloneDX/specification`, etiqueta `1.6`, carpeta
`schema/` (licencia Apache-2.0). Sirven para validar el CBOM en las pruebas SIN red; no se
distribuyen en la imagen.

Fuente: `https://raw.githubusercontent.com/CycloneDX/specification/1.6/schema/<archivo>`

| Archivo | SHA-256 |
|---|---|
| `bom-1.6.schema.json` | `3e92dddbc30cf7f6a02b80f0942b1a4cfd4fb1c26f1dfc4310afa9d613cafb93` |
| `spdx.schema.json` | `baa9d3bd1ed57b6751b0887edead6b5063ff53ff7429cf85d476c6c94af0166e` |
| `jsf-0.82.schema.json` | `8bae002c25e723db7ee1f26afde680ae1a2b1a8f6b4b4b0fd65dc3becb090aae` |

`tests/crypto/test_cbom_cyclonedx_pure.py` comprueba estos digests: un cambio a mano falla.
