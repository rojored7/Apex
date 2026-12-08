# ADR-009 · Envoltura ML-KEM-768 de las DEK: formato `apxk1`

## Estado

Aceptado el 2026-11-21 (Sprint 10, v1.0; S10-D2, S10-D18, S10-D48, S10-D59 y S10-D70; US-198; revisión de seguridad H-1). El formato `apxk1` queda congelado en S10-K0 y es irreversible en cuanto exista una fila con él: cambiar un byte del prefijo, del `info`, de la derivación de la etiqueta o del orden de los campos deja ilegibles las DEK ya envueltas. Cambiarlo, o cambiar la suite, exige detenerse y preguntar. La envoltura nace APAGADA: `CRYPTO_WRAP_ALG` vale `classic` por omisión (S10-D18) y ninguna base real tiene filas `apxk1` en v1.0. (Este ADR ocupa el número que el blueprint llamaba `ADR-008`; S10-D59.)

## Contexto

Hoy cada DEK se envuelve con la KEK del proveedor: `apxw1` con AES-256-GCM local o `vault:v<n>:` de OpenBao Transit. US-198 pide agilidad de algoritmo en el dato y un camino listo para un custodio con KEM nativo. OpenBao 2.7.2 firma con ML-DSA pero no ofrece ML-KEM (S10-D2, S10-D78), así que la envoltura ML-KEM la hace un adaptador propio en `core/crypto`. `cryptography` 50.0.2 trae ML-KEM-768 y un HPKE (RFC 9180) con ML-KEM-768 como KEM. Esa combinación no está en el RFC 9180 (que no define KEM poscuánticos): el formato depende de cómo la implementa `cryptography` 50.0.2, la versión queda fijada en `uv.lock` y lo que protege el formato ante un cambio de la biblioteca es el vector. `liboqs` no entra.

Fuerzas en juego:

- **Debilidad que se escribe aquí (S10-D18, N-48).** La privada ML-KEM es una semilla de 64 bytes que vive en una fila `kem` de `crypto_keys`, envuelta por la envoltura CLÁSICA del proveedor. Una DEK `apxk1` cae si cae AES-256-GCM con la KEK (se abre la semilla) o si cae ML-KEM-768 o el HKDF y el AES-256-GCM internos de HPKE. El cambio suma un supuesto a la cadena y no quita ninguno: **activarlo no sube la seguridad mientras la privada ML-KEM viva bajo la KEK simétrica, y no se recomienda en producción todavía.** Lo que da es agilidad (algoritmo en el dato, `wrap_algorithm`) y el camino para un custodio KEM futuro. Perder la KEK o la fila `kem` es perder todas las DEK con esta envoltura.
- **H-1: autenticidad.** HPKE en modo base es cifrado de llave pública: quien tiene la pública (que está en la misma tabla) fabrica una envoltura válida de la DEK que quiera. Sin más, quien pudiera insertar en `crypto_keys` (inyección SQL en el api, respaldo alterado) plantaría una DEK conocida. Hoy solo la produce quien tiene la KEK. La envoltura debe autenticarse con algo que solo tenga el custodio.
- HPKE de `cryptography` no tiene AAD: lo único que ata el cifrado a su contexto es `info`.

## Decisión

**Suite.** `hpke.Suite(KEM.MLKEM768, KDF.HKDF_SHA256, AEAD.AES_256_GCM)`, modo base, de `cryptography`. No se arma un KEM más HKDF más AEAD a mano. `mlkem` y `hpke` solo los importa `core/crypto/kem.py` (prueba de arquitectura). El blob de datos `apx1.` no cambia: re-envolver no toca ningún dato.

**Formato byte a byte** (`wrapped_material`, 1.173 bytes fijos):

| Offset | Largo | Campo |
|---|---|---|
| 0 | 5 | prefijo `apxk1` (`61 70 78 6b 31`) |
| 5 | 1.088 | `enc`: encapsulado ML-KEM-768 |
| 1.093 | 48 | `ct`: DEK de 32 bytes cifrada con AES-256-GCM (incluye su etiqueta de 16) |
| 1.141 | 32 | `tag`: HMAC-SHA-256 |

`enc || ct` es exactamente la salida de `Suite.encrypt` (1.136 bytes). La DEK mide siempre 32 bytes.

**`info`** (ASCII; ambos UUID en minúscula, 36 caracteres):

`b"apx-dek-wrap-kem-v1\n" + key_id + b"\n" + kem_id`

`key_id` es el `id` de la fila de la DEK; `kem_id` es el `id` de la fila `kem` cuya semilla la envolvió. Una envoltura copiada a otra fila, o abierta contra otra `kem`, no abre. Se usa igual como `info` de HPKE y como prefijo del dato autenticado.

**Etiqueta.**

- `K_auth = HKDF-SHA-256(semilla, salt = ninguno, info = b"apx-dek-wrap-auth-v1", largo = 32)`
- `tag = HMAC-SHA-256(K_auth, info || enc || ct)`

`K_auth` sale de la SEMILLA, que solo tiene quien abre la envoltura de la fila `kem`: una envoltura la produce quien puede abrir la semilla. Se renuncia a «envolver sin el custodio» (basta la pública) a cambio de autenticidad (H-1).

**Sellado (`kem_seal(seed, dek, key_id, kem_id)`).** Recibe la SEMILLA, no la pública: deriva de ella la pública con la que encapsula y nunca confía en la columna `public_key`, que un atacante con acceso a la tabla puede alterar.

**Apertura (`kem_open(seed, wrapped, key_id, kem_id)`).** En este orden: (1) largo exacto 1.173 y semilla de 64 bytes; (2) prefijo `apxk1`; (3) etiqueta recalculada y comparada con `hmac.compare_digest`; (4) solo entonces se desencapsula; (5) la DEK debe medir 32. TODO fallo (prefijo, largo, etiqueta, `InvalidTag`, semilla) da el mismo `CryptoError("unwrap_failed", ...)` con el mismo texto, sin oráculo. La etiqueta se comprueba antes de desencapsular, de modo que un texto cifrado hostil de quien no tiene la semilla nunca llega a ML-KEM ni a AES-GCM.

**Versionado.** El prefijo versiona suite, `info` y derivación: otra suite sería `apxk2`, con otro valor de `wrap_algorithm` y OBLIGATORIAMENTE otros `INFO_PREFIX` y `AUTH_INFO` (el prefijo no entra en la etiqueta; la separación entre versiones la dan las cadenas `-v1` de `info` y de `K_auth`) (`ML-KEM-768` en la columna de `crypto_keys`, K1 y K2).

**Vector de prueba** (`api/tests/fixtures/crypto/kem_wrap_v1.json`; entradas públicas de prueba, no material real):

- semilla `bytes(range(64))`; DEK `bytes(range(32, 64))`;
- `key_id` `11111111-2222-4333-8444-555555555555`; `kem_id` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`;
- el archivo trae `info`, `K_auth`, la etiqueta y el `wrapped` de 1.173 bytes, y es de respuesta conocida para ABRIR (la encapsulación es aleatoria, un sellado nuevo no se compara byte a byte);
- SHA-256 del archivo (LF): `24cd48501835ac2f49bbb0b60f3b8b6457a54b7226bf41bb1e7f0392bd415193`.

La prueba recalcula `info`, `K_auth` y la etiqueta con primitivas sueltas de `cryptography`, sin importar `kem.py`, y compara byte a byte.

**Apagado por defecto.** `CRYPTO_WRAP_ALG: Literal["classic", "ML-KEM-768"] = "classic"` (K3). Solo afecta a las DEK NUEVAS; la lectura decide por la fila. Sin fila `kem` activa y con `ML-KEM-768` el arranque falla cerrado. No se activa fuera de bases de prueba, humo y ensayo (S10-D3).

## Alternativas descartadas

- **HPKE sin etiqueta propia.** Es lo que describía el blueprint inicial (1.141 bytes). Descartada por H-1: la pública está en la tabla y cualquiera con `INSERT` plantaría una DEK conocida.
- **Autenticar con HPKE modo `auth` o `auth_psk`.** `cryptography` solo ofrece el modo base para esta suite; el PSK sería otro secreto que custodiar.
- **KEM, HKDF y AEAD armados a mano.** Más código que auditar que HPKE estándar.
- **`MLKEM768_X25519` híbrido** y **`liboqs`.** Descartados por decisión del usuario (P2, S10-D2).
- **Guardar la semilla fuera de la base (archivo en `custody/`).** Crea un secreto nuevo que custodiar y no viaja con el respaldo; la fila `kem` sirve igual con `local` y `openbao`.
- **Un `info` solo con `key_id`.** No ata la envoltura a la `kem` que la hizo (cambio de `kem` no detectado).

## Consecuencias

- Cuesta un adaptador puro de pocas líneas y obliga a que los tres sitios que crean DEK tengan la semilla a mano (apertura bajo demanda, en `bytearray`, puesta en ceros al terminar; S10-D50).
- No hay ganancia de seguridad hoy (ver Contexto): el valor es la agilidad y el camino a un custodio KEM. Por eso nace apagado.
- Una semilla comprometida compromete todas las DEK `apxk1` de esa `kem` y permite fabricar nuevas; la rotación de la `kem` queda fuera de v1.0.
- Una semilla distinta o una fila `kem` distinta no abre lo anterior: las pruebas de custodia (`migrate-provider`, `rotate-kek`, `rewrap-keys`) deben tratar las envolturas `apxk1` aparte (K4, R1).
- - **Una semilla, dos usos (decisión consciente).** La misma semilla de 64 bytes es entrada de ML-KEM-768 (SHA-3/SHAKE) y de HKDF-SHA-256 con `info` propio; la separación de dominios es por funciones y etiquetas distintas, sin reducción formal. Se acepta para no cambiar la semántica de la fila `kem`; una semilla maestra con dos derivaciones sería otro formato.
- La autenticidad de la envoltura descansa también en que la envoltura clásica de la semilla esté atada a su fila `kem` (contexto o AAD con su `id`): se comprueba en K2.
- Poner la semilla y la DEK en ceros es de mejor esfuerzo (aceptado en la revisión de Fase 4, PY-L2 y SEC-L2, S10-D106): `bytes(seed)`, `K_auth`, la privada y la DEK devuelta son copias inmutables de Python que no se pueden borrar.
- El vector se recalcula con la misma biblioteca (`cryptography`), no con otra implementación de ML-KEM/HPKE: es independiente de `kem.py`, no de `cryptography`.
- La etiqueta no cubre la DEK en claro ni el prefijo por separado: el prefijo se comprueba a mano antes de la etiqueta y el resto va dentro de la etiqueta y del AEAD.
- El cambio de `ADR-002` (sección «1 ter», ML-DSA-65 en uso, `oqs` sigue prohibido) va en K2.

## Cómo se verifica

- `tests/crypto/test_kem.py`: el vector abre y da la DEK fija; recalculo de `info`, `K_auth` y etiqueta con primitivas sueltas; 1.173 bytes; una envoltura hecha solo con la pública da `unwrap_failed`; etiqueta de otra fila o de otra `kem` no abre; prefijo y largo distintos dan el mismo mensaje; la etiqueta se comprueba antes de desencapsular (doble que cuenta llamadas); `kem_seal` no recibe pública.
- `tests/crypto/test_pq_primitives.py`: HPKE con ML-KEM-768 (1.136 bytes de `enc || ct`), `info` distinto no abre, HKDF y HMAC de la etiqueta y largo total 1.173.
- `tests/architecture/test_banned_imports.py`: `mlkem` y `hpke` solo en `core/crypto/kem.py`.
- `tests/architecture/test_adr_docs.py`: los nueve ADR, sus seis secciones y el SHA-256 del vector en este texto.

Cambiar cualquiera de estas decisiones exige detenerse y preguntar.
