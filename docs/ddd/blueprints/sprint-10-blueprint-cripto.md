# Blueprint de implementación · Sprint 10 · v1.0, parte EP-26: cierre criptográfico post-cuántico (US-196 a US-199)

> Fase 2 de `/flow-update`. Solo plano: no cambia código. Donde este plano y `SPRINT-10.md`, el desglose de EP-26 o una historia (US-196 a US-199) chocan, manda este plano; las propuestas `S10-C1..` se copian a `docs/ddd/DECISIONES.md` (bloque «Sprint 10») en el slice E0-1, junto a S10-D1 a S10-D11, que este plano da por fijas. Resuelve los 15 hallazgos de `sprint-10-exploracion-cripto.md` (mapa en la sección 11) y las condiciones C1, C3, C4, C5 y C9 de `sprint-10-impacto.md`. Lo que aún debe confirmarse lleva **[EXPLORADOR En]** (sección 10) o (NV).

- Rama `feat/sprint-10-portal-socio`, HEAD `089c1c7`. Cabeza de Alembic `0044_body_metrics_time_checks`; EP-25 usa `0045` a `0050`; EP-26 usa `0051` a `0055` (S10-C1).
- Entradas leídas: `CLAUDE.md`; `sprint-10-impacto.md`; `sprint-10-exploracion-cripto.md`; `DECISIONES.md` (S10-D1 a S10-D11); `SPRINT-10.md`; épica, historias y BREAKDOWN de EP-26; `ADR-002` y la plantilla de `docs/adr/README.md`; `sprint-09-blueprint.md` como modelo; y el código de HEAD de `core/crypto/` (`provider`, `local_provider`, `openbao_provider`, `openbao_wire`, `keyring`, `bootstrap`, `migration`, `rotation`, `kek_backup`, `bus`, `signature`, `registry`, `models`, `service`, `cbom`, `router`, `inventory`, `schemas`), `cli_keyring.py`, `cli_manifest.py`, `cli_ops/{rotate_kek,retire_local_kek,keys,keys_data_class,seed_demo}.py`, `core/audit_sign.py`, `core/backup_status.py`, `worker/jobs/{__init__,sign_audit,backup_check}.py`, las migraciones `0021`, `0024` y `0025`, `migrations/env.py`, `infra/db/grants.sql`, `infra/openbao/` y `scripts/ci/prod-smoke.sh`.
- Único código ejecutado: una introspección en memoria de `cryptography` 50.0.2 con el Python del `.venv` local (sin base, sin red, sin archivos) para fijar la API de `hpke` y generar el vector del anexo A.
- Convención sin cambios: Rojo con stubs, Verde, gate con `slice-gate.sh`, `checkpoint-commit.sh`; P-MIG, P-ROL, P-API y P-CAT de los planes anteriores; un solo `pytest` a la vez; `$DC stop api worker` antes de un slice con migración.

## 0. Hallazgos (choques entre el plan y el código real)

Los 15 de la exploración valen. Este plano suma o precisa estos:

1. **La API de HPKE no tiene AAD.** `hpke.Suite.encrypt(plaintext, public_key, info=None)` y `decrypt(ciphertext, private_key, info=None)`: lo único que ata la envoltura a su fila es `info`. Con `info` distinto, `decrypt` lanza `InvalidTag` (comprobado). El formato usa `info` para atar la DEK a su `key_id` (S10-C4).
2. **La envoltura ML-KEM no es más fuerte que la actual mientras la privada viva bajo la KEK simétrica.** Hoy una DEK cae solo si cae AES-256-GCM con la KEK. Con `apxk1`, cae si cae AES-256-GCM (para abrir la semilla) o ML-KEM-768 (a partir de la pública, que está en la misma tabla). El cambio suma un supuesto, no quita ninguno. Lo que da es agilidad: el algoritmo en el dato, envolver sin el custodio (basta la pública) y el camino listo para un custodio con KEM nativo. Va escrito así en el ADR (S10-C19) y por eso `CRYPTO_WRAP_ALG` nace apagado (P2).
3. **La firma ML-DSA de `cryptography` es aleatorizada** (`sign(data, context=None)`; dos firmas del mismo dato difieren): ninguna prueba compara firmas, solo verifica. El contexto se fija vacío (S10-C12).
4. **Un `kind` nuevo y un propósito nuevo rompen el front si viajan solos**: `web/src/features/system/schemas.ts:432` enumera los `kind` con Zod y el esquema de llaves enumera los propósitos. Cada valor nuevo va en el mismo checkpoint que su parte del front (P-API; S10-C22).
5. **`custody_proofs` no se puede relajar para todos.** `retire-key`, `rotate-kek`, `migrate-provider` y `retire-local-kek` dependen de la instantánea obligatoria: la variante sin instantánea es un parámetro que solo pide `rewrap-keys` (S10-C9).
6. **`backup_check` no puede sumar un séptimo estado sin tocar `/health`** (`core/backup_status.py` fija los seis). La firma del bus entra como detalle entero y, si es inválida, usa el estado `corrupt` que ya existe (S10-C16, P1).
7. **`deploy.sh` ya no puede volver a una imagen anterior a v1.0 sin restaurar**: el esquema nuevo da `migrations: mismatch` (crítico) con el código viejo. El riesgo de `CRYPTO_WRAP_ALG` sobre el rollback se reduce a restaurar un respaldo, que trae sus filas de `crypto_keys` con la envoltura que tenían (S10-C7).
8. **La semilla de 32 bytes no distingue Ed25519 de ML-DSA-65** (exploración 9) y `LECTORES_DE_LA_VARIABLE` es una lista cerrada: la llave nueva usa una ruta derivada de la existente, sin variable nueva (S10-C13).

## 1. DECISIONES PROPUESTAS

### Alcance, orden y numeración

**S10-C1 · Migraciones reales de EP-26 (ajusta S10-D8; ids de 32 caracteres o menos).** El número sigue el orden de los slices, no el del informe de impacto:
- `0051_crypto_backup_signatures` (US-196).
- `0052_crypto_keys_wrap_alg` (US-198): columnas, llenado y guarda nueva.
- `0053_crypto_keys_wrap_alg_nn` (US-198): obligatoria y relleno al insertar.
- `0054_crypto_keys_purpose_kem` (US-198): propósito `kem`, FK y CHECK de forma.
- `0055_crypto_jobs_kind_rewrap_dek` (US-199; 32 caracteres exactos).

Las `0095` a `0098` del plan y el comando `backfill-wrap-algorithm` no existen. Las pruebas de migración usan «está en la cadena de head», nunca «es head».

**S10-C2 · Slices y orden.** Wave 0 (compartida con el portal): E0-1 documentos, E0-2 sondas. Wave 3c, después de la última wave de backend del portal: A1 CBOM; B1 puerto de firma por clase; B2 tabla, firma y job; B3 verificación y CLI. Wave 3d: K1 `wrap_algorithm`; K2 fila `kem` y envoltura; K3 `CRYPTO_WRAP_ALG`; K4 comandos de custodia con filas ML-KEM; R1 `rewrap-keys`; R2 ensayo con muerte del proceso. Wave 5c (front): F1. Validación: X1 (deuda S10-D10), X2 (ensayo en el smoke), y VE1 a VE3 dentro de la validación del sprint. 15 slices más las tres validaciones. Ninguna historia se parte entre waves.

### Envoltura ML-KEM (US-198)

**S10-C3 · Construcción: HPKE (RFC 9180) de `cryptography`, modo base.** Suite `hpke.Suite(KEM.MLKEM768, KDF.HKDF_SHA256, AEAD.AES_256_GCM)`. No se arma un KEM más HKDF más AEAD a mano. Descartados: KEM propio (más código que auditar), `MLKEM768_X25519` (P2) y `liboqs` (S10-D2). `oqs` sigue prohibido por lint y por la CI.

**S10-C4 · Formato exacto de `wrapped_material` con ML-KEM (irreversible; va al ADR con el vector del anexo A).**
- `wrapped_material = b"apxk1" || hpke_encrypt(dek, publica, info)`.
- La salida de HPKE es `enc || ct`: 1.088 bytes del encapsulado más 32 de la DEK más 16 de la etiqueta. Total fijo: 5 + 1.136 = **1.141 bytes**.
- `info = b"apx-dek-wrap-kem-v1\n" + str(key_id).lower().encode("ascii")`, con `key_id` = el `id` de la fila de la DEK (no el de la `kem`). Una envoltura copiada a otra fila no abre.
- La DEK mide siempre 32 bytes; otro largo es `unwrap_failed`. Todo fallo de apertura (prefijo, largo, `InvalidTag`) da el mismo `CryptoError("unwrap_failed", ...)`, sin oráculo.
- El prefijo versiona la suite y el `info`: otra suite es otro prefijo (`apxk2`) y otro valor de `wrap_algorithm`.
- El blob de datos `apx1.` no cambia: `bus.encrypt` y `bus.decrypt` usan la DEK en memoria y su `key_id`; re-envolver no toca ninguno de los dos.

**S10-C5 · Vocabulario y columnas (irreversible en cuanto haya filas).** `crypto.crypto_keys` gana:
- `wrap_algorithm text NOT NULL`, con cuatro valores: `A256GCMKW` (envoltura `apxw1` del proveedor local; es el nombre JOSE del cifrado de llave con AES-GCM; el `A256GCM-KW` del desglose se descarta), `transit-aes256-gcm96` (texto `vault:v<n>:` de Transit), `ML-KEM-768` (S10-C4) y `reference` (filas `sign`: guardan una referencia, no una envoltura).
- `wrap_key_id uuid NULL`, FK `fk_crypto_keys_wrap_key_id` a `crypto.crypto_keys(id)` `ON DELETE RESTRICT`: la fila `kem` cuya pública envolvió la DEK.
- CHECK `ck_crypto_keys_wrap_shape` (en `0054`): `(wrap_algorithm = 'ML-KEM-768') = (wrap_key_id IS NOT NULL)`; `(wrap_algorithm = 'reference') = (purpose = 'sign')`; `A256GCMKW` solo con `provider = 'local'`; `transit-aes256-gcm96` solo con `provider = 'openbao'`; `ML-KEM-768` solo con `purpose IN ('encrypt','index')`, `length(wrapped_material) = 1141` y los cinco primeros bytes `\x6170786b31`.
- `provider` de una DEK con ML-KEM significa «custodio de su fila `kem`». Invariante: al escribir una DEK con `wrap_key_id`, su `provider` es el de la `kem` (lo comprueba el trigger de S10-C18).
- Constantes en `core/crypto/models.py`: `WRAP_ALGORITHMS`, `DEK_PURPOSES = ("encrypt", "index")` y `WRAPPED_PURPOSES = ("encrypt", "index", "kem")`. `KEY_PURPOSES` suma `kem`; `ALGORITHMS` suma `ML-KEM-768`. Ningún otro archivo escribe la tupla `("encrypt", "index")` a mano (prueba de arquitectura, sección 9): así se cierra el bloqueante 1.

**S10-C6 · La privada ML-KEM vive en una fila `kem` de `crypto_keys` (exploración §2).**
- Fila: `purpose = 'kem'`, `data_class = 'key.wrap'`, `algorithm = 'ML-KEM-768'`, `public_key` = base64 estándar de los 1.184 bytes, `wrapped_material` = la semilla de 64 bytes envuelta por el proveedor con la envoltura clásica, `wrap_algorithm` clásico, `wrap_key_id` nulo. `uq_crypto_keys_active` deja una sola activa.
- Registro: `DataClassSpec("key.wrap", False, None, False, "str", ())` (clase sin operaciones del bus, como `kek.backup`).
- La crea `init-keys --data-class key.wrap --as <admin>` (rama `_ensure_kem` en `cli_ops/keys_data_class.py`; candado `lock_class_in_transaction`; `os.urandom(64)`, pública derivada de la semilla, semilla en `bytearray` puesta en ceros; fila `wrap` en `crypto_ops`; auditoría `insert`). Idempotente. Nunca la crea el arranque del api.
- Por qué fila y no archivo en `custody/`: sirve igual con `local` y con `openbao`, viaja en el respaldo de la base, no crea un secreto nuevo que custodiar (lo cubren `export-kek` y la instantánea raft) y no cambia montajes.
- Debilidad, tal cual para el ADR: hallazgo 2 de este plano. Además, perder la KEK o la fila `kem` es perder todas las DEK con esa envoltura.
- Rotación de la `kem`: fuera de v1.0. `next_key_state` rechaza `rotate` con `purpose = 'kem'` (`unsupported`). El plan de re-envoltura ya contempla «`wrap_key_id` distinto de la `kem` activa» para cuando exista.

**S10-C7 · `CRYPTO_WRAP_ALG`.** Campo de `Settings`: `CRYPTO_WRAP_ALG: Literal["classic", "ML-KEM-768"] = "classic"`. `classic` es la envoltura propia del proveedor de creación (`A256GCMKW` o `transit-aes256-gcm96`): lo de hoy.
- Qué cambia al activarlo: solo las DEK NUEVAS (las tres vías de S10-C8, punto 4) nacen con `apxk1`. Las existentes no se tocan: eso es `rewrap-keys`. La lectura nunca mira la variable: decide por la fila.
- Sin fila `kem` activa y con `ML-KEM-768`, `ensure_keys` falla cerrado antes de crear nada: `CryptoError("kem_missing", ...)`; el api no arranca y el mensaje nombra `init-keys --data-class key.wrap`.
- Dónde se declara: `core/config.py` (753 líneas; si el portal lo dejó sobre 780, antes se extraen los campos de cifrado a `core/config_crypto.py` y `config.py` los reexporta, como `config_storage.py`), `.env.example`, bloques `environment` de `api` y `tools` en `infra/compose.yml` (el worker no crea llaves), `ci.yml` y `tests/core/test_env_example.py`.
- Rollback: una imagen anterior a v1.0 no corre sobre el esquema nuevo (`migrations: mismatch`), así que volver atrás siempre pasa por restaurar el respaldo pre-deploy, y ese respaldo trae las DEK con la envoltura que tenían. Entre versiones 1.x no hay problema: todas leen `apxk1`. `infra/deploy.sh` no cambia su lógica; el `rollback-<fecha>.txt` suma una línea fija («si `rewrap-keys --status` muestra filas `ML-KEM-768`, toda imagen a la que se vuelva debe ser v1.0 o posterior») y `scripts/ci/test_deploy_script.sh` la comprueba.
- Agentes y orquestador: nunca se activa fuera de `apex_test`, `*_smoke` y `*_ensayo` (S10-D3).

**S10-C8 · Un solo adaptador de envoltura; el `Protocol` `KeyProvider` no cambia por US-198.** Archivos nuevos en `core/crypto/`:
- `kem.py` (puro, único importador de `mlkem` y `hpke`): `SEED_LEN = 64`, `PUBLIC_LEN = 1184`, `KEM_PREFIX = b"apxk1"`, `KEM_WRAPPED_LEN = 1141`, `new_seed() -> bytearray`, `public_from_seed(seed) -> str`, `kem_info(key_id: UUID) -> bytes`, `kem_seal(public_key_b64: str, dek: bytes | bytearray, key_id: UUID) -> bytes`, `kem_open(seed: bytes | bytearray, wrapped: bytes, key_id: UUID) -> bytes`.
- `envelope.py`: `Sealed(material: bytes, wrap_algorithm: str, wrap_key_id: UUID | None, provider: str)`; `Protocol` `Envelope` con `async seal(dek, *, key_id) -> Sealed` y `async open(material, *, key_id) -> bytes`; `ClassicEnvelope(provider: KeyProvider)` (compone `wrap` y `unwrap`); `KemEnvelope(kem_key_id, public_key, custodian, seed_loader)`; y `Unwrapper(resolver)` con `async open_row(session, fila) -> bytes` (decide por `fila.wrap_algorithm`, carga y guarda en caché la semilla de la `kem` que haga falta, `close()` pone las semillas en ceros) y `async envelope_for_new(session, settings, creation: KeyProvider) -> Envelope` (clásica o ML-KEM según `CRYPTO_WRAP_ALG`).

Quién lo usa (resuelve el bloqueante 2; nadie más llama `provider.wrap` ni `provider.unwrap`):
1. `keyring.py`: `_load_rows` abre con el `Unwrapper` del keyring. `load_all` ordena las filas `kem` primero; una fila `kem` pasa siempre el filtro `classes` del worker (exploración 14) y se guarda como `LoadedKey(purpose="kem")` con la semilla como material. `ensure_loaded` carga antes la `kem` de `wrap_key_id` si falta. `LoadedKey` gana `wrap_algorithm` (solo inventario).
2. `cli_keyring.load_keyring`: el bucle `resolver(nombre).unwrap(envuelta)` pasa a `Unwrapper.open_row` sobre las filas activas no `sign`.
3. `kek_backup.py`: `load_wrapped` trae las filas de `WRAPPED_PURPOSES` con `wrap_algorithm` y `wrap_key_id`; `verify_wrapped` abre primero las `A256GCMKW` (las `kem` locales entregan su semilla) y después las `ML-KEM-768` cuya `kem` es local, con `kem_open`; las que cuelgan de una `kem` de OpenBao no se cuentan (como hoy las filas `openbao`). `local_kek_present` cuenta toda fila `A256GCMKW`, también la `kem`. `verify-kek-backup` y `custody_proofs` siguen probando «esta KEK abre todo lo local».
4. Los tres sitios que crean DEK: `bootstrap._create_missing`, `service._swap_key` y `keys_data_class._ensure_encrypt` generan el `id` antes de envolver y escriben `material`, `wrap_algorithm`, `wrap_key_id` y `provider` desde `Sealed`.
5. `migration.py`: `Reenvoltura.origen` y `destino` pasan a `Callable[[CryptoKey], Envelope]`; `_envolver_verificado` hace `open`, `seal`, `open` de lo nuevo y `hmac.compare_digest`; `_una_llave` compara y escribe la cuádrupla `(provider, wrapped_material, wrap_algorithm, wrap_key_id)`. `migrate_provider` y `rotation.rewrap_all` envuelven sus proveedores en `ClassicEnvelope`: su comportamiento no cambia.
6. `rotation._filas_openbao` filtra por `wrap_algorithm == 'transit-aes256-gcm96'` (entra la `kem` custodiada por OpenBao, salen las DEK `apxk1`): `rotate-kek`, `trim_ready_version` y `--trim` dejan de llamar `parse_version` sobre bytes `apxk1`.

**S10-C10 · Comandos de custodia con filas ML-KEM (bloqueante 1; exploración 13).**
- `migration.verify_provider` cuenta `WRAPPED_PURPOSES`: `retire-local-kek` se niega mientras una `kem` o una DEK figuren como `local`.
- `plan_provider_migration`: las `kem` primero (se re-envuelven como cualquier fila clásica: `unwrap` y `wrap` de la semilla), luego las DEK clásicas y al final las DEK `ML-KEM-768` del proveedor de origen, que se vuelven a encapsular con la misma `kem` (material nuevo, `provider` nuevo, mismo `wrap_key_id`). Reanudable: una DEK `apxk1` abre con la semilla de su `kem` sin mirar su propia etiqueta `provider`.
- `service.retire_key`: una `kem` con filas que la citen en `wrap_key_id` no se retira (`ValueError("wraps_reference_key: ...")`), y una llave `sign` con filas en `crypto.backup_signatures` tampoco (se amplía `_signatures_reference`).
- `CUSTODY_JOB_KINDS` suma `rewrap_dek`: la rotación desde la pantalla responde 409 mientras haya una re-envoltura abierta o fallida.

### Re-envoltura (US-199)

**S10-C9 · `rewrap-keys` (un archivo: `cli_ops/rewrap_keys.py`; lógica en `core/crypto/rewrap.py`).**
- Firma: `rewrap-keys --to <ML-KEM-768|classic> --as <email> [--confirm REENVOLVER] [--manifest /data/backups/latest.json] [--dry-run] [--status] [--max-keys N] [--i-know-real-database]`.
- `core/crypto/rewrap.py`: `REWRAP_KIND = "rewrap_dek"`; `plan_rewrap(rows: Sequence[WrapRowView], target: str, active_kem_id: UUID | None) -> tuple[UUID, ...]` (pura; solo `DEK_PURPOSES`, nunca `retired`; pendiente = `wrap_algorithm` distinto del destino o `wrap_key_id` distinto de la `kem` activa; orden `data_class, purpose, version`); `async rewrap_keys(session_factory, *, target, resolver, actor, dry_run=False, max_keys=None) -> MigrationResult`; `async wrap_counts(session) -> dict[str, int]`.
- Orden de las comprobaciones, todas antes de abrir el job: (1) guarda de base (S10-D3): `SELECT current_database()` debe terminar en `_test`, `_smoke` o `_ensayo`; si no, exige `--i-know-real-database`, que ningún agente ni script del repositorio pasa nunca. Corre ANTES de cargar llaves y con cualquier `ENV`. (2) `resolve_admin_actor(required=True)` siempre: sin `--as` de un admin activo, código 2. (3) Con destino `ML-KEM-768`, fila `kem` activa o rechazo `kem_missing`. (4) Custodia. (5) Confirmación literal: `--confirm` debe ser exactamente `REENVOLVER`; sin la opción se pide por la terminal con `confirmation_error("REENVOLVER", yes=False)`. (6) `rotation.kek_lock` durante toda la corrida (excluye `rotate-kek` y `--trim`).
- Custodia: `custody_proofs(..., snapshot="if_openbao")`. Parámetro nuevo `snapshot: Literal["always", "if_openbao"] = "always"`; los cuatro comandos actuales no cambian. Con `if_openbao`, la instantánea solo se exige si hay alguna fila con `provider = 'openbao'` o `CRYPTO_PROVIDER = openbao`. En una base de prueba con proveedor local la prueba es: un `verify-kek-backup` `ok` de una persona de menos de 24 h, el manifiesto reciente con minisign válida y `verify: ok`, y la firma del bus de ESE manifiesto (`backup_sign.check_manifest` = `valid`; US-199 CA8). En `apex_test` las pruebas preparan esas tres cosas con las factorías de `tests/cli/test_rotate_kek_cli.py`; en el smoke las producen el servicio `backup`, `verify-kek-backup --as` y `worker --run-once backup_sign`.
- Una transacción por llave y verificación antes del `UPDATE`: las da el motor (S10-C8, punto 5). Origen: la envoltura de cada fila. Destino `ML-KEM-768`: `KemEnvelope` de la `kem` activa. Destino `classic`: `ClassicEnvelope` del custodio de la fila; `wrap_key_id` vuelve a nulo.
- Reanudable sin bandera: repetir el comando reanuda el job `pending|running|failed` de `kind = rewrap_dek` (`abrir_job`). El `--resume` del desglose desaparece. Sin pendientes no abre job y sale 0.
- `--max-keys N`: procesa N llaves y deja el job `failed` con el código `interrupted` (código de salida 1). Sirve para re-envolver por tandas y para el ensayo del smoke.
- `--status`: solo lectura; imprime el conteo por `wrap_algorithm` y el estado del último job. `--dry-run`: imprime el plan y no escribe.
- Rastro: filas `unwrap` y `wrap` de `crypto_ops` con el `batch_id` del job; auditoría `update` sobre `crypto.crypto_keys` con `{event: "rewrap_keys", to, total, done}`. Nunca material.
- Salidas: 0 terminó o no había nada; 1 falló una llave o base ocupada (se repite); 2 rechazo (guarda, actor, custodia, confirmación, otra operación en curso).
- El sentido `classic` es la vuelta atrás por software mientras la `kem` abra (exploración §3, punto 8).

### Firma de respaldos (US-196)

**S10-C11 · Llave de firma por clase (exploración 5).** Archivo nuevo `core/crypto/sign_keys.py`: `SignKeySpec(data_class, local_ref, local_file, transit_key, algorithms: tuple[str, ...])` y `SIGN_KEYS`: `audit.signature` → (`local:sign-ed25519`, `sign-ed25519.key`, `apex-sign-audit`, `("Ed25519",)`); `backup.signature` → (`local:sign-mldsa65`, `sign-mldsa65.key`, `apex-sign-backup`, `("ML-DSA-65", "Ed25519")`). Puras: `ref_is_valid(provider: str, data_class: str, ref: str) -> bool` y `spec_for(data_class)`.
- El puerto cambia en dos métodos: `sign_key_ref(self, data_class: str) -> str` y `async sign_public_key(self, key_ref: str) -> str`. Llamadores: `keys_data_class.ensure_data_class`, `sign_rotation._rotate`, `tests/crypto/test_provider_contract.py` y `tests/factories/fake_transit.py`.
- `bus._key_ref` valida con `ref_is_valid` (ya no con `_REF_LOCAL` ni la expresión fija). `bus.sign` y `bus.verify` despachan por el algoritmo de la FILA: `signature.verify_signature(alg, public_key, data, sig) -> bool` con `verify_ed25519` y `verify_mldsa65` (pública de 1.952 bytes; firma de 3.309). La autoverificación con la pública de la fila se mantiene.

**S10-C12 · Algoritmo de `backup.signature` (Q27).** ML-DSA-65 puro, contexto vacío. `init-keys --data-class backup.signature [--algorithm ML-DSA-65|Ed25519] --as <admin>`; por omisión ML-DSA-65; el literal `"Ed25519"` de `keys_data_class.py:97` desaparece. Con proveedor local siempre hay ML-DSA-65. Con OpenBao depende de la sonda E1: la firma de Transit debe verificar EN PROCESO con `MLDSA65PublicKey.verify(sig, data)`; si Transit no crea la llave, o su firma no verifica así (otro contexto o prehash), `init-keys` rechaza con mensaje fijo y el operador repite con `--algorithm Ed25519` (llave Transit `apex-sign-backup` de tipo `ed25519`). Nunca hay cambio silencioso de algoritmo; el algoritmo va en la fila y en cada firma.

**S10-C13 · Material de la llave.**
- Local: semilla de 32 bytes en `sign/sign-mldsa65.key` (600, `O_EXCL`), junto a `sign-ed25519.key`. Ruta derivada: `CRYPTO_LOCAL_SIGNING_KEY_PATH.parent / "sign-mldsa65.key"`; sin variable nueva y sin tocar `LECTORES_DE_LA_VARIABLE` ni `config_signing.py`. `LocalFileProvider` guarda un mapa `referencia -> llave` y abre la segunda solo con `with_signing` y si el archivo existe (sin archivo, `key_missing` al usarla). El api sigue sin montar `sign/`. `cli_ops/keys.py::init_keys_files` la crea si falta; `keys_layout.py` la mueve con `--migrate-layout` y `--reverse`.
- OpenBao: llave Transit `apex-sign-backup`, no exportable y sin respaldo en claro. `openbao_wire._algoritmo` traduce el tipo que confirme E1 a `ML-DSA-65`; `info()` normaliza la pública a base64 crudo; `OpenBaoProvider.verify` deja de suponer 64 bytes. Políticas: `apex-worker.hcl` suma `transit/sign/apex-sign-backup` y `transit/verify/apex-sign-backup`; `apex-tools.hcl` suma además `transit/keys/apex-sign-backup` (lectura). `infra/openbao/bootstrap.sh`: función `asegurar_llaves_transit` (idempotente) llamada en `--first-install` y en `--reissue-tokens`, que ya trabaja con raíz temporal; una instalación existente recibe la llave y las políticas con `--reissue-tokens` (P3) **[EXPLORADOR E7]**.

**S10-C14 · Tabla `crypto.backup_signatures` (`0051`; calcada de `audit.signatures`).** Columnas: comunes; `manifest_name text` (CHECK `^(apex|pre-deploy|pre-restore)-[0-9]{8}-[0-9]{6}$`); `manifest_sha256 char(64)` (CHECK de 64 hexadecimales; único `uq_backup_signatures_sha256`); `manifest_created_at timestamptz`; `signature text`; `key_id uuid` FK `RESTRICT` a `crypto.crypto_keys(id)`; `algorithm text` (CHECK `Ed25519`, `ML-DSA-65`); `payload_version smallint` (por omisión 1, CHECK mayor o igual a 1); `signed_at timestamptz`. Índice `ix_backup_signatures_signed_at (signed_at DESC)`. Función `crypto.forbid_backup_signature_mutation()` y triggers `BEFORE UPDATE OR DELETE` y `BEFORE TRUNCATE`, `ENABLE ALWAYS`. Sin `__audited__` (la firma queda en `crypto_ops`).
- Permisos, en el mismo slice: `apex_worker` `SELECT, INSERT`; `apex_backup` `SELECT`; `apex_api` nada (entra en `PROHIBIDAS_API`); cabecera, línea `-- clasificada:` y lista de `infra/db/grants.sql`; `PRIVILEGIOS` de `tests/migrations/test_db_grants.py`; `test_worker_role_paths.py` y `test_api_role_paths.py`.

**S10-C15 · Firma y job.** `core/backup_sign.py` (hermano de `core/audit_sign.py`; define el modelo `BackupSignature`):
- `signature_payload(name: str, sha256: str, *, version: int = 1) -> bytes` = `b"apex-backup-sig-v1\n" + name + b"\n" + sha256`, ASCII, validado como `_payload_v1` de la auditoría.
- `async sign_manifest(session, *, name, created_at, manifest_bytes, by=SYSTEM_USER_ID) -> BackupSignOutcome` (`signed` o `nothing_new`): candado asesor de transacción propio **[EXPLORADOR E8]**, `sha256 = bus.digest(manifest_bytes)`, si ya hay fila con ese digest no firma, si no `bus.sign("backup.signature", payload)` e `INSERT`. No confirma.
- `async check_manifest(session, manifest_bytes) -> Literal["valid", "missing", "invalid"]`: lee la fila por digest y la pública de su `key_id`, verifica con `signature.verify_signature` (en proceso, sin proveedor ni keyring: funciona con el custodio sellado) y deja la fila `verify` en `crypto_ops`.
- Lo firmado es el digest de los bytes EXACTOS de `latest.json` que minisign verificó en esa misma lectura (`bus.verified_manifest_bytes`); como el manifiesto lleva el `sha256` de cada archivo y de la instantánea, firma todo el juego. No hace falta `digest_file` nuevo en el bus.
- Job `worker/jobs/backup_sign.py`, `NAME = "backup_sign"`, registrado en `JOBS` justo ANTES de `backup_check` (mismo ciclo de las 07:00; el 02:30 del desglose se descarta), `timeout_s = 300`, `crypto_classes = frozenset({"backup.signature"})`. Calca `sign_audit`: `recovery.try_load(..., with_signing=True)`, reintentos 2, 4 y 8 s, alerta `backup_sign_failed` sin firmas ni digests. Sin manifiesto, o con minisign ausente o inválida, no firma y devuelve `ok=True` con `omitida = 1` (esa alarma es de `backup_check`). Sellado: `ok=False`, `sellado = 1`; se reintenta en el ciclo siguiente o a mano. El job no escribe SQL propio y el worker no escribe en `backups` (S10-D5): el montaje `:ro` y `test_compose_config.sh` no cambian.
- `runtime.py`: la unión de `crypto_classes` ya incluye la clase; el worker necesita la variable de ruta de firma que ya tiene.

**S10-C16 · Verificación junto a minisign.** `backup_check.run`, después de minisign y de los digests, llama `check_manifest` con los bytes ya verificados y suma el detalle entero `firma_bus` (1 válida, 0 ausente o inválida). Inválida (hay fila y no verifica): estado `corrupt`. Ausente con llave `backup.signature` activa: el estado no cambia y sale `alert("backup_bus_signature_missing", job=..., result=...)`. Ausente sin llave (instalación que aún no corrió `init-keys`): solo el detalle. Los seis estados y `/health` no cambian (P1). `backup_check` no carga keyring.

**S10-C17 · CLI y restauración.** `cli_ops/backup_signature.py` (una familia, un archivo): `sign-backup [--manifest] --as <email>` (misma función que el job; 0 firmó o sin novedades, 1 falló, 2 sellado) y `verify-backup [--manifest]` (0 solo si minisign, digests y firma del bus son válidos; 1 algo no verifica; 3 minisign y digests bien y sin fila de firma del bus). `test_audit_sign_callers.py` suma `core/backup_sign.py` como segundo importador del `sign` del bus.

Qué documenta `docs/operacion/respaldo-y-restauracion.md` (corrige US-196 CA1, CA5, CA6 y CA8):
1. En un servidor limpio la única verificación previa a restaurar es minisign (`restore.sh`, sin cambios): la firma del bus vive en la base que se va a restaurar.
2. La firma del respaldo N se escribe a las 07:00, después del respaldo de las 02:00: queda dentro del respaldo N+1. Tras restaurar N, `verify-backup` responde 3 para N y eso es lo esperado; las filas de N-1 y anteriores sí están.
3. `verify-backup` en verde es requisito antes de `rewrap-keys` y es la comprobación diaria; no sustituye a minisign.
4. No hay `<archivo>.sig.json` ni `docs/runbooks/restore.md`.

### CBOM (US-197)

**S10-C20 · CycloneDX 1.6 como formato adicional.** `core/crypto/cbom_cyclonedx.py::to_cyclonedx(keys: Sequence[CryptoKeyOut], *, app_version: str, generated_at: datetime, serial: UUID, provider: ProviderSummary, tls_declared: bool) -> dict[str, Any]`, pura y determinista (reloj y número de serie inyectados).
- `bomFormat = "CycloneDX"`, `specVersion = "1.6"`, `serialNumber = "urn:uuid:<serial>"`, `version = 1`, `metadata` con `timestamp` y el componente `apex`.
- Un componente `cryptographic-asset` con `assetType = "algorithm"` por algoritmo en uso (los de las llaves presentes más los fijos del sistema), con `bom-ref = "alg-<nombre en minúsculas>"`.
- Un componente `cryptographic-asset` con `assetType = "related-crypto-material"` por llave: `bom-ref` = el UUID solo (un prefijo `crypto/key/` dispara el detector de base64 largo de `test_cbom_no_key_material.py`), `type` `secret-key` (`encrypt`, `index`) o `private-key` (`sign`, `kem`), `algorithmRef`, `creationDate`, `securedBy.mechanism` = `wrap_algorithm`, y `properties` `apex:purpose`, `apex:data_class`, `apex:provider`, `apex:version`, `apex:state`, `apex:wrap_algorithm`, `apex:rotated_at`.
- Estado: `active` → `active`; `decrypt_only` y `retired` → `deactivated` (nunca `destroyed`: las llaves no se borran); el estado real va en `apex:state`.
- Nunca salen `wrapped_material`, `public_key`, referencias de firma ni `wrap_key_id`.
- Ruta: `GET /crypto/cbom?format=json|cyclonedx` (`Literal`, por omisión `json`; otro valor, 422). CycloneDX: `Content-Type: application/vnd.cyclonedx+json; version=1.6`, archivo `apex-cbom-<fecha>.cdx.json`, auditoría `export` con `after = {"count", "format": "CycloneDX/1.6"}`, misma cubeta `cbom-export`, mismo rol.
- El JSON actual no cambia: `build_cbom` y `_llave` no se tocan; `CryptoKeyOut` gana `wrap_algorithm` (desde K1) y `purpose` admite `kem` (desde K2); `inventory.all_keys` selecciona la columna. `tests/crypto/test_cbom_pure.py` sigue verde sin editarse.
- CLI `cli_ops/cbom.py`: `cbom [--format json|cyclonedx] [--out <archivo>] [--as <email>]`; por omisión a la salida estándar; `--out` crea con `O_EXCL`; auditoría `export`; no necesita keyring.
- Validación: `jsonschema` solo en el grupo de desarrollo; esquemas `bom-1.6.schema.json`, `spdx.schema.json` y `jsf-0.82.schema.json` versionados en `api/tests/fixtures/cyclonedx/` y resueltos sin red; licencias de `jsonschema` y sus transitivas por el chequeo de la CI antes de fijarlas **[EXPLORADOR E9]**; `NOTICE` nombra los esquemas.

### Base de datos, ADR y deuda

**S10-C18 · Llenado, guarda y relleno (bloqueante 3; exploración 4 y 11; S10-D6).**
- `0052_crypto_keys_wrap_alg`, en este orden: `SET LOCAL lock_timeout = '5s'`; `ADD COLUMN wrap_algorithm text`; `ADD COLUMN wrap_key_id uuid`; `UPDATE crypto.crypto_keys SET wrap_algorithm = CASE WHEN purpose = 'sign' THEN 'reference' WHEN provider = 'local' THEN 'A256GCMKW' ELSE 'transit-aes256-gcm96' END` (no lee ni toca material ni `updated_at`; pasa la guarda de `0025`, que no nombra la columna); `SET CONSTRAINTS crypto.crypto_keys_guard_cierre IMMEDIATE` (dispara ya los eventos diferidos del `UPDATE`, que para el propietario devuelven sin error) y `SET CONSTRAINTS crypto.crypto_keys_guard_cierre DEFERRED` (lo deja como estaba para el resto de la transacción única de `env.py`); CHECK `ck_crypto_keys_wrap_algorithm` del vocabulario; y al final `KEYS_0052_SQL`, la guarda nueva.
- Guarda nueva: cuerpo LITERAL de `0025` (`KEYS_0025_SQL` copiado al archivo; los archivos de versión no se importan entre sí) más dos reglas: `wrap_algorithm` y `wrap_key_id` solo cambian junto con `wrapped_material`; la rama `apex_api` rechaza cualquier cambio de las dos. Como en `0025`, la migración aborta si el ancla no está en el cuerpo. `downgrade`: aborta si hay filas `ML-KEM-768`, restaura el cuerpo de `0025` y quita las columnas.
- `0053_crypto_keys_wrap_alg_nn`: aborta nombrando el conteo si queda alguna fila nula; `ALTER COLUMN wrap_algorithm SET NOT NULL` (tabla de decenas de filas); función `crypto.fill_wrap_algorithm()` y trigger `crypto_keys_fill_wrap` `BEFORE INSERT`, `ENABLE ALWAYS`: si llega nulo lo llena con la misma regla. Efecto: un `INSERT` que no conoce la columna sigue valiendo, y las cerca de 16 construcciones de `CryptoKey(...)` y los `INSERT` de `test_db_grants.py:548, 843` no cambian. En el ORM: `wrap_algorithm: Mapped[str]` con `server_default=FetchedValue()` **[EXPLORADOR E10]**.
- `0054_crypto_keys_purpose_kem`: CHECK `purpose` con `kem`; `algorithm` con `ML-KEM-768`; `purpose_algorithm` con `(purpose = 'kem' AND algorithm = 'ML-KEM-768')`; `ck_crypto_keys_sign_iff_public_key` se sustituye por `ck_crypto_keys_public_key_purposes`: `(purpose IN ('sign','kem')) = (public_key IS NOT NULL)`; FK de `wrap_key_id`; `ck_crypto_keys_wrap_shape` (S10-C5); función `crypto.guard_keys_wrap_ref()` y trigger `BEFORE INSERT OR UPDATE`, `ENABLE ALWAYS`: (a) una fila con `wrap_key_id` exige que la citada sea `kem`, no esté `retired` y tenga el mismo `provider`; (b) una `kem` no pasa a `retired` si alguna fila la cita. Los CHECK nuevos se crean `NOT VALID` y se validan en la misma migración. `downgrade`: aborta si existe alguna fila `kem`. Los nombres reales de los CHECK de `0003` se leen de `pg_constraint` en el Rojo **[EXPLORADOR E4]**.
- `0055_crypto_jobs_kind_rewrap_dek`: solo el CHECK de `kind`. `guard_jobs_insert` y `guard_jobs_update` no cambian (el api solo toca `rotate`). `JOB_KINDS`, `JobKind` de `models.py` y de `schemas.py`, y el front en el mismo checkpoint.
- Permisos: ninguno nuevo en `crypto_keys` ni en `crypto_jobs`. `apex_api` ya tiene `INSERT` de tabla (las columnas nuevas entran en sus `INSERT` de arranque y de rotación) y su `UPDATE` por columna no las incluye; la re-envoltura corre como propietario (`tools`). `test_db_grants.py` suma: `apex_api` no puede `UPDATE` de `wrap_algorithm` ni de `wrap_key_id`; `apex_worker` solo lee.
- Excepción a la regla de datos 8 (S10-D6): anotada en `CLAUDE.md` en K1.

**S10-C19 · ADR.**
- `ADR-002-criptografia.md` (autorizado por S10-D2), en K2: sección nueva «1 ter. `wrap_algorithm` y envoltura `apxk1`» (vocabulario y remisión al ADR-008); en la sección 2, «`ML-DSA-65` queda reservado» pasa a «`ML-DSA-65` en `backup.signature`»; en la sección 4, `oqs` sigue prohibido y se aclara que ML-KEM y ML-DSA vienen de `cryptography`; en «Cómo se verifica», las pruebas nuevas.
- ADR nuevo `ADR-008-envoltura-ml-kem-de-las-dek.md`, en K2 (el «ADR de ML-KEM» que nombra S10-D2), con las seis secciones: formato S10-C4 con el vector del anexo A; fila `kem`; la debilidad con las palabras del hallazgo 2; alternativas (Transit sin ML-KEM, `liboqs`, KEM propio, híbrido X25519, archivo en `custody/`); consecuencias (irreversible con filas, rollback, pérdida de la `kem`, rotación de la `kem` fuera de v1.0, recomendación de no activar en producción hasta que el custodio tenga KEM nativo).
- ADR nuevo `ADR-009-firma-de-respaldos-por-el-bus.md`, en B2: payload `apex-backup-sig-v1`, tabla append-only, convivencia con minisign, límite N y N+1, Q27. No cambia ningún ADR existente; el contenido es S10-D5.
- `tests/architecture/test_adr_docs.py`: de siete a nueve archivos, en el slice de cada uno. `docs/adr/README.md`: dos filas.
- Punto de parada: si al escribir hiciera falta tocar ADR-005 o ADR-006, se para y se pregunta (S4B-D47).

**S10-C21 · Deuda S10-D10 (slice X1).** `scripts/ci/prod-smoke.sh --provider openbao`: después de `openbao-smoke.sh` (tokens emitidos y `migrate-provider` hecho), fija `CRYPTO_PROVIDER=openbao` en el `.env` del humo, suma `-f infra/compose.openbao.yml` a `DC` y recrea `api`, `worker` y `tools`. Script nuevo `scripts/ci/openbao-api-smoke.sh`: el api no tiene `kek.bin` (la comprobación de la línea 476 deja de omitirse); alta de un socio con autorización, alta de una medida (`POST /athletes/{id}/metrics`) y `reveal` de un campo, comparando en el script y escribiendo solo «coincide»; la fila `athlete.metric` activa tiene `provider = 'openbao'` y `wrap_algorithm = 'transit-aes256-gcm96'`; hay fila `decrypt` en `crypto_ops`. Con la sonda E1 en verde suma: `init-keys --data-class backup.signature`, `worker --run-once backup_sign` y `backup_check` con `firma_bus = 1`, que es la prueba empírica de `mldsa-65` en Transit. La prueba que fija el orden de `prod-smoke.sh` se actualiza en el mismo slice **[EXPLORADOR E6]**. El smoke corre en CI o en el auxiliar Linux, nunca sobre NTFS.

**S10-C22 · Front.** `ExportCbomButton.tsx` pasa a menú con «JSON interno» y «CycloneDX» y su lista de tipos permitidos suma `application/vnd.cyclonedx+json` (si `docs/design/screens/` no dibuja el menú, comentario `// DESIGN-GAP:`) **[EXPLORADOR E12]**. `schemas.ts`: `JOB_KINDS` suma `rewrap_dek` (R1) y el propósito `kem` y el campo `wrap_algorithm` entran en el esquema de llaves (K1 y K2). `cryptoLabels.ts`: «Envoltura de llaves (ML-KEM)», «Re-envoltura de llaves» y las etiquetas de `wrap_algorithm`. La tabla de `Llaves` muestra la columna «Envoltura». `docs/openapi.json` y `core/api/types.ts` se regeneran en cada slice que cambie el contrato.

**S10-C23 · Documentos.** DECISIONES (S10-C1 a S10-C23); `SPRINT-10.md` (migraciones, sin `liboqs` en la Wave 0, comandos reales); BREAKDOWN de EP-26 y T-DOC de US-196 (tabla en la base, sin `.sig.json`, CA5, CA6 y CA8), US-197 (sin cambios de fondo), US-198 (CA4 a CA6: sin `oqs`, sin imagen nueva) y US-199 (sin `--resume`, `--confirm` opcional con pregunta, `kind` nuevo); `CLAUDE.md` (stack fijo sin `liboqs-python`; bus puntos 1, 6 y 9; regla de datos 8; estructura; comandos); `docs/operacion/llaves.md`, `respaldo-y-restauracion.md`, `openbao.md`, `actualizar.md` y la guía nueva `docs/operacion/re-envoltura.md` (para el usuario: requisitos, ensayo, vuelta atrás, y la frase «no lo ejecuta ningún agente»); `docs/RUNBOOK.md`; `NOTICE`; `CHANGELOG.md`.

## 2. Reglas transversales

1. Archivos bajo 800 líneas y funciones bajo 50. `core/crypto/service.py` (589) no crece: lo nuevo va en `rewrap.py`, `envelope.py`, `kem.py` y `sign_keys.py`.
2. Nadie decide el formato de una envoltura por `provider`: siempre por `wrap_algorithm`. Nadie escribe la tupla de propósitos a mano.
3. Semillas y DEK en `bytearray`, puestas en ceros en `finally`. Ningún log, alerta, `details`, error ni auditoría lleva material, firmas, digests del manifiesto ni texto del proveedor.
4. `cryptography` solo en `core/crypto`; `mlkem` y `hpke` solo en `kem.py`; `mldsa` solo en `signature.py` y `local_provider.py`.
5. Ningún agente ejecuta `rewrap-keys` ni activa `CRYPTO_WRAP_ALG` fuera de `apex_test`, `*_smoke` y `*_ensayo`, ni pasa `--i-know-real-database` (S10-D3). Punto de parada explícito antes de cualquier otra base.
6. TDD por slice, cobertura de `app` de 80 % o más, `tests/architecture` en cada gate, grants en el checkpoint de cada migración.

## 3. Contrato (HTTP y CLI)

- `GET /api/v1/crypto/cbom?format=json|cyclonedx`: solo admin; coach y member 403; sin token 401; formato desconocido 422; 429 `rate_limited`; 503 `busy` sin puerta de auditoría.
- `GET /api/v1/crypto/keys`: cada fila gana `wrap_algorithm`; `purpose` admite `kem`.
- `GET /api/v1/crypto/jobs`: `kind` admite `rewrap_dek`.
- CLI nuevos: `cbom`, `sign-backup`, `verify-backup`, `rewrap-keys`. CLI ampliados: `init-keys --data-class key.wrap`, `init-keys --data-class backup.signature [--algorithm]`, `init-keys` (crea `sign-mldsa65.key`) y `--migrate-layout`.
- Worker: `python -m app.worker.main --run-once backup_sign`.
- Ninguna ruta nueva, ninguna cubeta nueva, ninguna variable `USER_*` nueva. Una variable de `Settings`: `CRYPTO_WRAP_ALG`.

## 4. Orden y dependencias

E0-1 y E0-2 van en la Wave 0. A1 no depende de nada. B1 antes de B2; B2 antes de B3. K1 antes de K2; K2 antes de K3 y K4. R1 necesita K4 y B3 (la firma del bus es prueba de custodia). R2 necesita R1. F1 necesita A1. X1 necesita B3; X2 necesita R2 y X1. Invariante de seguridad del orden: en ningún checkpoint se puede crear una DEK `apxk1` (K3) sin que todos los lectores decidan ya por `wrap_algorithm` (K1 y K2) y sin que los filtros incluyan la `kem` (K2).

## 5. Slices (TDD; cada uno termina con `checkpoint-commit.sh`)

### S10-E0-1 · Documentos y decisiones
Sin código. S10-C23, menos lo que cada slice corrige en su checkpoint. Gate: `bash scripts/workflow/slice-gate.sh docs tests/architecture/test_adr_docs.py`.

### S10-E0-2 · Sondas (C9; exploración 6 y 8; bloqueante 3)
Rojo y Verde en uno: son pruebas que fijan supuestos.
- `tests/crypto/test_pq_primitives.py`: HPKE con ML-KEM-768 ida y vuelta, 1.136 bytes, `info` distinto no abre; ML-DSA-65 firma y verifica, 3.309 y 1.952 bytes. Corre también dentro de la imagen (`docker run --network none`) en VE1.
- `tests/migrations/test_deferred_guard_alter.py`: sobre `apex_test`, con filas `local`, `openbao` y `sign`: un `UPDATE` seguido de `ALTER TABLE` falla con eventos diferidos pendientes y pasa con `SET CONSTRAINTS ... IMMEDIATE`. Fija el supuesto de S10-C18.
- Sonda de Transit **[EXPLORADOR E1]**: en un OpenBao desechable del perfil `openbao` de desarrollo (nunca el del stack `apex`), crear `type=mldsa-65`, firmar y verificar en proceso; anotar la forma de `public_key` y de `signature` en `DECISIONES.md`. Sin sonda en verde, B1 entrega la rama OpenBao con Ed25519 (Q27) y ML-DSA-65 queda solo en local.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_pq_primitives.py tests/migrations/test_deferred_guard_alter.py`.

### S10-A1 · CBOM CycloneDX (US-197)
Rojo: `tests/crypto/test_cbom_cyclonedx_pure.py` (valida contra el esquema, determinista, un componente por llave, mapeo de estado, `bom-ref` UUID); `tests/crypto/test_router_cbom.py` (formato, cabeceras, 422, auditoría); `tests/cli/test_cbom_cli.py`; `tests/architecture/test_cbom_no_key_material.py` ampliado a los dos formatos.

Archivos: `core/crypto/cbom_cyclonedx.py`, `core/crypto/router.py`, `cli_ops/cbom.py`, `cli_ops/__init__.py`, `api/pyproject.toml` y `uv.lock` (grupo de desarrollo), `api/tests/fixtures/cyclonedx/`, `NOTICE`, `docs/openapi.json`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_cbom_cyclonedx_pure.py tests/crypto/test_router_cbom.py tests/crypto/test_cbom_pure.py tests/cli/test_cbom_cli.py`.

### S10-B1 · Puerto de firma por clase y ML-DSA-65 (US-196, primera parte)
Rojo: `tests/crypto/test_sign_keys.py` (puras); `test_sign_algorithm.py` (cae `test_ml_dsa_65_no_se_verifica_en_v03`; entran firma y verificación ML-DSA-65 y el rechazo de algoritmo cruzado); `test_provider_contract.py` y `test_fake_transit.py` (dos referencias); `test_local_provider.py` (segunda semilla, archivo ausente); `test_openbao_provider.py`; `tests/cli/test_init_keys_data_class.py`, `test_init_keys_layout.py` y `test_keys_layout_sign.py`; `tests/crypto/test_registry.py` y `test_boot_data_classes.py`.

Archivos: `core/crypto/{sign_keys,signature,bus,provider,local_provider,openbao_provider,openbao_wire,sign_rotation,registry}.py`, `cli_ops/{keys,keys_layout,keys_data_class}.py`, `tests/factories/fake_transit.py`, `infra/openbao/bootstrap.sh` y `policies/`, `scripts/ci/check-key-files.sh`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_sign_keys.py tests/crypto/test_sign_algorithm.py tests/crypto/test_sign.py tests/crypto/test_provider_contract.py tests/crypto/test_local_provider.py tests/crypto/test_openbao_provider.py tests/crypto/test_rotate_sign_provider.py tests/cli/test_init_keys_data_class.py tests/architecture/test_api_never_loads_signing_key.py`.

### S10-B2 · Tabla, firma y job (US-196, segunda parte; `0051`)
Rojo: `tests/migrations/test_0051_crypto_backup_signatures.py` (forma, append-only, `tgenabled = 'A'`, `downgrade`); `test_db_grants.py`; `tests/core/test_backup_sign.py` (payload, idempotencia por digest, candado, fila `sign`); `tests/worker/test_backup_sign_job.py` (firma, sin manifiesto, minisign inválida, sellado y reintentos, sin datos en alertas); `tests/worker/test_worker_crypto_runtime.py`.

Archivos: la migración, `infra/db/grants.sql`, `core/backup_sign.py`, `worker/jobs/backup_sign.py`, `worker/jobs/__init__.py`, `docs/adr/ADR-009-firma-de-respaldos-por-el-bus.md`, `docs/adr/README.md`.

Gate: `bash scripts/workflow/slice-gate.sh worker tests/migrations/test_0051_crypto_backup_signatures.py tests/migrations/test_db_grants.py tests/core/test_backup_sign.py tests/worker/test_backup_sign_job.py tests/architecture/test_audit_sign_callers.py tests/architecture/test_worker_boundaries.py tests/architecture/test_adr_docs.py`.

### S10-B3 · Verificación en `backup_check`, `sign-backup` y `verify-backup` (US-196, tercera parte)
Rojo: `tests/worker/test_backup_check.py` y `test_backup_check_evaluate.py` (`firma_bus`, inválida da `corrupt`, ausente con y sin llave); `tests/cli/test_backup_signature_cli.py` (códigos 0, 1, 2 y 3); `tests/crypto/test_retire_key.py` (llave con firmas de respaldo no se retira).

Archivos: `worker/jobs/backup_check.py`, `cli_ops/backup_signature.py`, `cli_ops/__init__.py`, `core/crypto/service.py`, `docs/operacion/respaldo-y-restauracion.md`.

Gate: `bash scripts/workflow/slice-gate.sh worker tests/worker/test_backup_check.py tests/worker/test_backup_check_evaluate.py tests/cli/test_backup_signature_cli.py tests/crypto/test_retire_key.py tests/architecture/test_backup_status_imports.py`.

### S10-K1 · `wrap_algorithm`: columna, llenado, guarda y lectores (US-198; `0052`, `0053`)
Refactor sin envoltura nueva: los lectores deciden por `wrap_algorithm` con solo los valores clásicos; la rama `ML-KEM-768` lanza `unsupported` hasta K2.

Rojo: `tests/migrations/test_0052_crypto_keys_wrap_alg.py` (`upgrade` desde `0044` con filas `local`, `openbao` y `sign`; guarda: `wrap_algorithm` sin material falla, `apex_api` no la cambia; `downgrade` restaura el cuerpo de `0025`); `test_0053_crypto_keys_wrap_alg_nn.py` (relleno al insertar, `NOT NULL`, aborto con nulos); `test_0025_s6_hardening.py` y `test_0024_*` sin fijar la última guarda; `test_db_grants.py`; `tests/crypto/test_envelope_classic.py`; `test_kek_backup.py`, `test_local_kek_present.py`, `test_rotate_kek.py`, `test_migrate_provider.py`, `test_bootstrap.py`, `test_refresh_current.py`, `tests/cli/test_cli_manifest.py` y `test_verify_required.py` (mismos resultados que hoy); `tests/crypto/test_inventory.py` (campo nuevo); arquitectura nueva de la sección 9.

Archivos: las dos migraciones, `core/crypto/{models,envelope,keyring,bootstrap,service,migration,rotation,kek_backup,inventory,schemas}.py`, `cli_keyring.py`, `cli_ops/keys_data_class.py`, `web/src/features/system/schemas.ts`, `docs/openapi.json`, `CLAUDE.md`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/migrations/test_0052_crypto_keys_wrap_alg.py tests/migrations/test_0053_crypto_keys_wrap_alg_nn.py tests/migrations/test_db_grants.py tests/crypto/test_envelope_classic.py tests/crypto/test_kek_backup.py tests/crypto/test_rotate_kek.py tests/crypto/test_migrate_provider.py tests/crypto/test_bootstrap.py tests/cli/test_cli_manifest.py tests/architecture`.

### S10-K2 · Fila `kem` y envoltura `apxk1` (US-198; `0054`)
Rojo: `tests/crypto/test_kem.py` (vector del anexo A: la semilla fija abre el `wrapped` fijo y da la DEK fija; 1.141 bytes; `info` de otra fila, prefijo o largo distintos dan `unwrap_failed` con el mismo mensaje); `tests/crypto/test_envelope_kem.py`; `tests/migrations/test_0054_crypto_keys_purpose_kem.py` (CHECK de forma, FK, trigger de referencia, `kem` con dependientes no pasa a `retired`, `downgrade` aborta con `kem`); `tests/cli/test_init_keys_kem.py` (idempotente, auditado, sin material en la salida); `tests/crypto/test_keyring_kem.py` (orden de carga, filtro `classes`, `ensure_loaded`, proceso nuevo); `test_kek_backup.py` (DEK `apxk1` bajo `kem` local verificada con la KEK exportada); `tests/cli/test_retire_local_kek_cli.py` y `test_local_kek_present.py` (una `kem` local impide el retiro: bloqueante 1); `test_retire_key.py` (`wraps_reference_key`); `test_crypto_inventory_no_material.py` (prefijos `apxk1`, `apex-sign-backup`, `local:sign-mldsa65`).

Archivos: la migración, `core/crypto/{kem,envelope,keyring,kek_backup,migration,service,registry,models,schemas,inventory}.py`, `cli_ops/keys_data_class.py`, `web/src/features/system/{schemas,cryptoLabels}.ts`, `docs/adr/ADR-002-criptografia.md`, `docs/adr/ADR-008-envoltura-ml-kem-de-las-dek.md`, `docs/adr/README.md`, `api/tests/fixtures/crypto/kem_wrap_v1.json`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_kem.py tests/crypto/test_envelope_kem.py tests/crypto/test_keyring_kem.py tests/migrations/test_0054_crypto_keys_purpose_kem.py tests/cli/test_init_keys_kem.py tests/cli/test_retire_local_kek_cli.py tests/crypto/test_kek_backup.py tests/crypto/test_retire_key.py tests/architecture`.

### S10-K3 · `CRYPTO_WRAP_ALG` y llaves nuevas (US-198)
Rojo: `tests/core/test_config.py` y `test_env_example.py`; `tests/crypto/test_bootstrap.py` (con `ML-KEM-768` y sin `kem`: `kem_missing` y cero `INSERT`; con `kem`: las DEK nuevas nacen `apxk1`); `tests/crypto/test_rotate.py` (rotación por CLI y desde la pantalla como `apex_api`: la DEK nueva sale `apxk1`); `tests/crypto/test_wrap_roundtrip_restart.py` (US-198 CA8: cifrar, proceso nuevo en subproceso, descifrar); `tests/cli/test_init_keys_data_class.py` (`attachment.sensitive`); `scripts/ci/test_deploy_script.sh` y `test_compose_config.sh` (variable en `api` y `tools`, no en `worker`).

Archivos: `core/config.py`, `core/crypto/{bootstrap,service,envelope}.py`, `cli_ops/keys_data_class.py`, `.env.example`, `infra/compose.yml`, `infra/deploy.sh`, `.github/workflows/ci.yml`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/core/test_config.py tests/core/test_env_example.py tests/crypto/test_bootstrap.py tests/crypto/test_rotate.py tests/crypto/test_wrap_roundtrip_restart.py tests/architecture/test_settings_no_secrets.py`.

### S10-K4 · Comandos de custodia con filas ML-KEM (S10-C10)
Rojo: `test_migrate_provider.py` y `tests/cli/test_migrate_provider_cli.py` (`kem` primero, DEK `apxk1` reencapsuladas, fallo a mitad y reanudación con envolturas mezcladas legibles); `test_rotate_kek.py` y `tests/cli/test_rotate_kek_cli.py` (rota y recorta con DEK `apxk1` presentes; la `kem` de OpenBao se re-envuelve); `test_ops_jobs.py` (rotación desde la pantalla con `rewrap_dek` abierto: 409).

Archivos: `core/crypto/{migration,rotation,service}.py`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_migrate_provider.py tests/crypto/test_rotate_kek.py tests/cli/test_migrate_provider_cli.py tests/cli/test_rotate_kek_cli.py tests/cli/test_retire_local_kek_cli.py`.

### S10-R1 · `rewrap-keys` (US-199; `0055`)
Rojo: `tests/migrations/test_0055_crypto_jobs_kind_rewrap_dek.py`; `tests/crypto/test_rewrap_plan.py` (pura); `tests/crypto/test_rewrap_keys.py`: (1) hash de TODAS las columnas cifradas del registro y de los blobs de `audit_log` idéntico antes y después (con `bus.digest`); (2) un adaptador que falla tras N: job `failed` con `done = N`, N filas en ML-KEM y el resto clásicas, todas abren, mismo `batch_id`; reanuda y termina; (3) segunda corrida sin cambios y código 0; (4) la verificación fallida deja la fila intacta; (5) ida a `ML-KEM-768` y vuelta a `classic`; (6) `--max-keys`; (7) `rotate-kek` a la vez da código 2. `tests/cli/test_rewrap_keys_cli.py`: guarda de base (nombre que no es de ensayo sin la bandera, código 2 y cero cargas de llaves), sin `--as` o con un coach, confirmación mala, sin `kem`, cada prueba de custodia ausente (verify, minisign, firma del bus), `--status`, `--dry-run`. `tests/cli/test_cli_manifest.py`: `snapshot="if_openbao"` y que los cuatro comandos actuales siguen exigiendo la instantánea.

Archivos: la migración, `core/crypto/{rewrap,models,schemas,service,migration}.py`, `cli_manifest.py`, `cli_ops/rewrap_keys.py`, `cli_ops/__init__.py`, `web/src/features/system/{schemas,cryptoLabels}.ts`, `docs/openapi.json`, `docs/operacion/re-envoltura.md`.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/migrations/test_0055_crypto_jobs_kind_rewrap_dek.py tests/crypto/test_rewrap_plan.py tests/crypto/test_rewrap_keys.py tests/cli/test_rewrap_keys_cli.py tests/cli/test_cli_manifest.py tests/crypto/test_ops_jobs.py tests/architecture`.

### S10-R2 · Ensayo con muerte real del proceso (definición de hecho del sprint; solo `apex_test`)
Rojo y Verde: `tests/crypto/test_rewrap_process_death.py`. Un subproceso (`tests/crypto/_rewrap_child.py`) corre la re-envoltura con un destino que hace `os._exit(1)` después de N llaves: el job queda `running`, no `failed`. Un proceso NUEVO carga el keyring con envolturas mezcladas, descifra un campo de un socio y una medida, y carga el keyring del worker con las clases de `notify`. Otro proceso repite la re-envoltura: reanuda el `running` y termina. Un caso más: el corte entre la respuesta del destino y el `COMMIT` deja fila y contador como estaban. No cambia código de producto salvo que destape un fallo.

Gate: `bash scripts/workflow/slice-gate.sh core/crypto tests/crypto/test_rewrap_process_death.py tests/crypto/test_rewrap_keys.py`.

### S10-F1 · Front (S10-C22; worktree de front)
Rojo: `ExportCbomButton.test.tsx` (dos opciones, tipo permitido, nombre de archivo), `CryptoJobs.test.tsx` (`rewrap_dek`), prueba de la tabla de llaves (`kem` y columna «Envoltura»), esquemas Zod. E2E mínimo de `stack`: descarga del CBOM en los dos formatos.

Gate: `cd web && npm run lint && npx tsc --noEmit && npm test && npm run build`.

### S10-X1 · Deuda S10-D10 (S10-C21)
Rojo: la prueba de forma de `prod-smoke.sh` con el overlay y el script nuevo. Archivos: `scripts/ci/prod-smoke.sh`, `scripts/ci/openbao-api-smoke.sh`, `CHANGELOG.md` (deuda cerrada).

### S10-X2 · Ensayo en el smoke (solo la base del proyecto `apex-smoke`)
Script nuevo `scripts/ci/rewrap-smoke.sh` (nombre de base terminado en `_smoke` **[EXPLORADOR E6]**), en las dos variantes de proveedor: respaldo firmado, `verify-kek-backup --as`, `backup_sign`, `init-keys --data-class key.wrap`, `rewrap-keys --to ML-KEM-768 --max-keys 3`, `restart api worker`, `reveal` de un socio y de una medida y `--run-once notify`, repetir hasta terminar, `verify-kek-backup`, `rotate-kek` y `--trim` (OpenBao), `retire-key` sobre la `kem` (se niega), `retire-local-kek` (se niega con `kem` local), CBOM en los dos formatos, `rewrap-keys --to classic`, y en OpenBao sellar a mitad (job `failed` con código, sin texto del servidor), desellar y reanudar. Hash de columnas antes y después con una consulta fija.

Gate de X1 y X2: `bash scripts/workflow/slice-gate.sh scripts` más `SMOKE_WEB_PORT=8380 bash scripts/ci/prod-smoke.sh` en las dos variantes, en CI o en el auxiliar Linux.

## 6. Validación (se funde con la del sprint)

- **VE1 · Gates.** `run-gates.sh`; Alembic de `0001` a `0055` arriba y abajo (el `downgrade` con filas `kem` aborta: se prueba con y sin ellas); `openapi.json` y `gen:api` sin diff; licencias (ninguna dependencia de ejecución nueva; `jsonschema` solo en desarrollo); `test_pq_primitives.py` dentro de la imagen sin red.
- **VE2 · Datos de `apex-db-1`.** Solo `alembic upgrade head` y `dbsetup`: todas las filas con `wrap_algorithm` clásico o `reference`, cero filas `kem`, cero `ML-KEM-768`, hash de columnas cifradas idéntico al de antes de migrar. NO se corre `rewrap-keys` ni `init-keys --data-class key.wrap` ahí. Sí `init-keys --data-class backup.signature`, `--run-once backup_sign` y `backup_check` con `firma_bus = 1`.
- **VE3 · `prod-smoke` en las dos variantes** con X1 y X2, y `verify-delivery`: US-196 a US-199 con evidencia y N/M real; una restauración limpia que verifica minisign y, después, `verify-backup` con el código que documenta S10-C17.
- Revisión: `security-reviewer` (formato, `info`, semillas en memoria, guardas, la guarda de base de `rewrap-keys`, custodia) y `database-reviewer` (las cinco migraciones) sobre cada slice de K y R.

## 7. Flujos de datos

1. **Arranque.** `ensure_keys` → `load_all` (filas `kem` primero: `provider.unwrap` de la semilla) → cada DEK por `wrap_algorithm` (`provider.unwrap` o `kem_open`) → llaves que faltan con `envelope_for_new` → keyring.
2. **Firmar un respaldo.** 02:00 `backup` escribe el juego y `latest.json` con minisign → 07:00 `backup_sign`: bytes verificados → digest → `bus.sign("backup.signature")` → fila en `crypto.backup_signatures` → `backup_check`: minisign, digests de archivos y `check_manifest`.
3. **Re-envolver.** Guarda de base → admin → `kem` → custodia → `REENVOLVER` → candado de la KEK → job `rewrap_dek` → por llave: leer, `open`, `seal`, `open` de lo nuevo, comparar, transacción corta con `FOR UPDATE` que escribe la cuádrupla y `done + 1` → `done`.
4. **CBOM.** `inventory.all_keys` → `build_cbom` o `to_cyclonedx` → auditoría `export` → descarga.

## 8. Pruebas por cambio irreversible

- Formato `apxk1`: `test_kem.py` con el vector del anexo A; un cambio de suite, prefijo o `info` lo rompe.
- Vocabulario: `test_0052_*` y `test_0054_*` fijan los cuatro valores y el CHECK de forma.
- Payload de la firma: `test_backup_sign.py` fija los bytes de `apex-backup-sig-v1`.
- Blob `apx1.` intacto: `test_rewrap_keys.py` (hash de columnas) y VE2.

## 9. Pruebas de arquitectura y de migraciones que cambian

- Nuevas: `tests/architecture/test_wrap_single_door.py` (por AST: fuera de `core/crypto/envelope.py` y de los dos proveedores nadie llama `.wrap(` ni `.unwrap(` de un proveedor, ni `parse_wrapped`; `parse_version` solo en `openbao_wire.py`, `openbao_provider.py`, `rotation.py` y `migration.py`); `test_wrapped_purposes_single_source.py` (la tupla `("encrypt", "index")` solo en `core/crypto/models.py`; `kek_backup.py`, `migration.py`, `rotation.py` y `cli_keyring.py` usan las constantes); `test_rewrap_guard.py` (`cli_ops/rewrap_keys.py` llama la guarda de base antes de `crypto_runtime`, y la cadena `--i-know-real-database` no aparece en `scripts/`, `infra/`, `.github/` ni `docs/operacion/` salvo en `re-envoltura.md`).
- Ampliadas: `test_cbom_no_key_material.py`, `test_crypto_inventory_no_material.py`, `test_audit_sign_callers.py`, `test_api_never_loads_signing_key.py` (la segunda semilla tampoco la abre el api), `test_worker_boundaries.py`, `test_banned_imports.py` y `test_ruff_banned_api.py` (sin cambios de lista: `oqs` sigue prohibido; se añade el confinamiento de `mlkem`, `hpke` y `mldsa`), `test_third_party_confinement.py` (`jsonschema` sin importadores en `src`), `test_adr_docs.py` (nueve), `test_no_trigger_tampering.py` y `test_triggers_siempre_activos.py` (los triggers nuevos), `test_audited_tables.py` (la tabla de firmas excluida como `audit.signatures`), `test_settings_no_secrets.py`, `test_file_and_function_size.py`, `test_error_codes_per_route.py` (422 del formato).
- Migraciones: una `test_00NN_*.py` por cada una de las cinco; `test_db_grants.py`, `test_api_role_paths.py`, `test_worker_role_paths.py`, `test_0003_crypto.py`, `test_0015_*`, `test_0024_*` y `test_0025_*` (dejan de afirmar «última guarda» o «CHECK vigente» donde lo hagan).
- Sin cambio y en verde: `test_cbom_pure.py`, `test_kek_path_single_door.py`, `test_backup_status_imports.py`, `test_archive_importers.py`, `scripts/ci/test_compose_config.sh` en lo que toca al montaje `:ro` del worker.

## 10. Preguntas abiertas

Para el `code-explorer` (E), sin bloquear el plan salvo E1:
1. **E1** Sonda de `mldsa-65` en Transit 2.7.2: grafía del tipo, forma de `public_key` y de `signature`, y si verifica con ML-DSA puro de contexto vacío.
2. **E2** `hpke` dentro de la imagen Linux del api (S10-D2 comprobó `mlkem` y `mldsa`).
3. **E3** El fallo «pending trigger events» y su salida con `SET CONSTRAINTS` (lo fija E0-2).
4. **E4** Nombres reales de los CHECK de `0003` en la base (`purpose`, `algorithm`, `purpose_algorithm`, `kind`).
5. **E5** Cuántas pruebas insertan `CryptoKey` con material que no tiene prefijo real, para decidir si el CHECK de prefijo se extiende a las envolturas clásicas (hoy solo cubre `apxk1`).
6. **E6** Nombre de la base del proyecto `apex-smoke`, cómo hace hoy el smoke `export-kek` y `verify-kek-backup` sin terminal, y qué prueba fija el orden de `prod-smoke.sh`.
7. **E7** Si `--reissue-tokens` reaplica las políticas `.hcl` o solo emite tokens.
8. **E8** Siguiente clave libre de candado asesor (`4_270_001` a `004` y `006` están en uso; confirmar `005`).
9. **E9** Licencias exactas de `jsonschema`, `referencing`, `rpds-py` y `jsonschema-specifications` y si `pip-licenses` de la CI mira el grupo de desarrollo.
10. **E10** Si el ORM omite la columna cuando el atributo no se asigna, para que el trigger de relleno actúe sin tocar las factorías.
11. **E11** Cómo pasa hoy `retire-key` la custodia en una instalación solo local (para no romperla con el parámetro `snapshot`).
12. **E12** Si `docs/design/screens/` dibuja el menú de formato del CBOM y la columna de envoltura.

### PREGUNTAS AL USUARIO

- **P1 · Respaldo sin firma del bus.** US-196 CA5 dice que un respaldo sin firma «hace fallar `backup_check`». Con S10-D5 minisign sigue siendo la puerta. Si falta la firma del bus (por ejemplo, OpenBao sellado a las 07:00), ¿`/health` debe pasar a `attention`? Recomendación: no. Firma inválida es `corrupt`; firma ausente deja el estado igual y dispara una alerta de Telegram (S10-C16). Así un custodio sellado no pinta de rojo un respaldo que minisign ya verificó.
- **P2 · Qué se promete con ML-KEM.** La envoltura ML-KEM-768 no aumenta la seguridad mientras su privada viva bajo la KEK simétrica (hallazgo 2); un híbrido con X25519 tampoco lo arregla. ¿Se mantiene ML-KEM-768 puro, como dice S10-D2, y se documenta como capacidad lista pero no recomendada en producción hasta que el custodio tenga KEM nativo? Recomendación: sí; `CRYPTO_WRAP_ALG` queda en `classic`, el ADR-008 lo dice con esas palabras y el vocabulario deja sitio para otra suite.
- **P3 · Ceremonia en instalaciones con OpenBao.** Para tener la llave `apex-sign-backup`, una instalación existente debe correr `bootstrap.sh --reissue-tokens` (tres llaves de desello tecleadas por sus custodios) al actualizar a v1.0. ¿Se acepta ese paso humano? Recomendación: sí; la alternativa sin ceremonia es dejar `backup.signature` siempre con la llave local de `sign/`, que es más simple pero deja esa privada en disco aunque el custodio sea OpenBao.
- **P4 · Dos opciones que las historias no piden.** `rewrap-keys --to classic` (vuelta atrás por software) y `--max-keys N` (por tandas). ¿Entran? Recomendación: sí a las dos; la primera es la única vuelta atrás que no exige restaurar un respaldo.

## 11. Trazabilidad, riesgos y conteo

Hallazgos de la exploración: 1 → S10-C5, S10-C8 (punto 3), S10-C10 y `test_wrapped_purposes_single_source.py`, en K2. 2 → S10-C8 (puntos 1, 2, 3 y 6), en K1 y K2. 3 → S10-C18 y E0-2. 4 → S10-C18 (cuerpo de `0025`). 5 → S10-C11. 6 → S10-C12, S10-C13, E0-2 y X1. 7 → S10-C9 (`snapshot="if_openbao"`). 8 → S10-C3 y S10-C4. 9 → S10-C13. 10 → S10-C14. 11 → S10-C18 (trigger de relleno). 12 → S10-C22. 13 → S10-C10 y el trigger de `0054`. 14 → S10-C8 (punto 1). 15 → S10-C23.

Condiciones del impacto: C1 → S10-C1 y E0-1. C3 → regla 5 y el punto de parada. C4 → `test_0052_*` con filas `local`, `openbao` y `sign`. C5 → grants en B2 y pruebas de K1. C9 → E0-2.

Historias: US-196 → B1, B2, B3, X1. US-197 → A1, F1. US-198 → K1, K2, K3, K4. US-199 → R1, R2, X2.

Riesgos y mitigación:
1. [ALTO] Una DEK inutilizable tras re-envolver. Mitigación: verificación antes del `UPDATE`, una transacción por llave, sentido inverso, respaldo firmado, R2, X2 y la guarda de base.
2. [ALTO] Perder la privada ML-KEM. Mitigación: filtros con `kem` (K2), `retire-key` y trigger con dependientes, `verify-kek-backup` que la abre, FK `RESTRICT`.
3. [ALTO] Formato fijado con un error. Mitigación: vector del anexo A, HPKE estándar, `security-reviewer` antes de K2, y `CRYPTO_WRAP_ALG` apagado: en v1.0 ninguna base real tiene filas `apxk1`.
4. [ALTO] La migración de llenado falla en producción. Mitigación: E0-2 y `test_0052_*` desde `0044` con los tres tipos de fila; `lock_timeout`.
5. [MEDIO] ML-DSA de Transit no interopera. Mitigación: sonda E1, autoverificación del bus, Q27 explícito.
6. [MEDIO] El cambio del puerto de firma rompe la firma de la auditoría (cerrada en v0.3). Mitigación: `test_sign.py`, `test_sign_audit_job.py` y `test_rotate_sign_provider.py` en el gate de B1.
7. [MEDIO] `core/config.py` y `service.py` al borde del tope. Mitigación: regla 1 y S10-C7.
8. [MEDIO] El front falla con un valor de enumeración nuevo. Mitigación: S10-C22, mismo checkpoint.
9. [BAJO] El smoke no corre en NTFS. Mitigación: CI o auxiliar Linux, como en los sprints anteriores.

Conteo: 23 propuestas (S10-C1 a S10-C23), 15 slices y 3 validaciones, 5 migraciones (`0051` a `0055`), 4 comandos de CLI nuevos y 2 ampliados, 1 job nuevo, 1 tabla nueva, 2 ADR nuevos y 1 modificado, 1 variable de `Settings`, 0 rutas nuevas, 4 preguntas al usuario y 12 al explorador.

## Anexo A · Vector de la envoltura `apxk1` (entradas públicas de prueba; no es material real)

Generado con `cryptography` 50.0.2 en local. La encapsulación es aleatoria: el vector es de respuesta conocida para ABRIR (la semilla fija debe abrir estos bytes y dar la DEK fija). K2 lo guarda en `api/tests/fixtures/crypto/kem_wrap_v1.json`.

- Semilla ML-KEM-768 (64 bytes): `bytes(range(64))`, es decir `00 01 02 ... 3f`.
- Pública derivada: 1.184 bytes, SHA-256 `0b7934c83125c788995e2ba6bd761e33046b3e40571be53e023309a29f398cc9`.
- DEK (32 bytes): `bytes(range(32, 64))`, es decir `20 21 ... 3f`.
- `key_id` de la fila: `11111111-2222-4333-8444-555555555555`.
- `info`: `b"apx-dek-wrap-kem-v1\n11111111-2222-4333-8444-555555555555"`.
- `wrapped_material`: 1.141 bytes, SHA-256 `1d6527afba4a4ed0ce95a440905f965f0ba1ebab7300d336d207dd7d204f69f4`, en hexadecimal:

```text
6170786b315e64a632efefc204d4ff60b974dda24a420397b83de69471e6da4336a796c11e1d7893f8160b8ac1d99f2c
db3245d1e18507ad211a75edb8041514406131a388212a8d86597d5e7373c45b0344fb5d42bf872561a7472bb08aa9da
de5b86b5fe6fc217ead5006f32f7764f4e22dcf6c0b3b31d273d23d6594a3c161bdefbb0da3ad7e36c2a893ee5a79afa
df45e469f54723ef1181e460a8c4ce45dd64546a494e60831c696b731414f9a5529157712d7d6c740c4e5007e4f7f052
49c22ccd3911834d6c4d93f6b16a1bb80d171486ecf6dcd418a53a94f9dc84ec4e7b808f249b3cd5f2ab72d7b75cd910
ab6b93cbfa5d38d171946c0729063a88f9b92501e7a6a784fb60bf247d7c562e2e3845568ef80fdb016d81254ecc3c4c
8b8162eeb0cd730656fcdac334c7cb98ff1db82b7b3180cbb9ddddb078e9de011c19877106752befeed59fd91ea4aa89
779a116146dd593b797f242bf8ec9744a41bb8e55a55dc851ef0476ae60db78ad0b4777f2680d994429a32db5e2fa074
ca942f9b820abacc89c5fd7529c28d06ec4f635fb3dbcdc60e050948233f506401ca45ec16e2b9d0ef1b0f7ab05897c5
2af5d7f1c811a82b7826acfb11812dff9ce80ff286279c6922685423b8fb3756dd5e8436217e00a712229afcabb6f16f
238354d8b8452e941dcfa67633aaa1c5ffce164ee1f9444c6e26dc1b0da1da029aafb4d19325e3e071b8438bad688c3c
5e61acf25f166ede7d068e728a2d24369e5c0809a9f74b3f93fd0babb52cfdcf477861450ee14801155128d3ca165a47
47bff45e2b4d0255e8f956ea3c32a6eb564ad8b801ec4eb04fa5cc75e3a8e3f3820f2d21e93fda615b6d6ba70ec3d775
a2096bfc7d6721f7cb6759dc040355f95e9ed00f6e8b1ab869b8f0637de47d072b83b8fbc17c4edb3c66f3cabcc10a50
4a548c7dce93c4373b777b11db250925020eef2c81353b8aa750279117f76ad3ce56f67be4090336759e355bab838986
2f5814adfaa714e2d14cc0343df6d505ad19115eb3749a70e9be144eb5fc7d12848a281152fc54ddbd58ea022a785658
685c1551b9f38e9cec4bd28b38898d9e33e12c39c2a80bce8b09ccc0487f2f6431f3eb005317e4c1df3fd20c198d7ecf
d9a557cd1ee16092c6621593f11c17abe0c64b3ec80528f470930474996fe2677d8b84c4e5cb1ddba1fd49c52af5e8fc
b15078e8d2245b2a67021a0772f03392c70b42a11ce9653d0e506b07efbcaaf73eacdacc77dfd231594691484352d5fd
188b9c99ffedcbd16e1c566f2963dd54f5ca522a4b0070bb435299e6b8cd50c405bc265d5f3c8fa46da1b725d28e1580
1da9f0a723a0de1342b5ab3590e07892ada07a81c3d51d1a658bab608e5085aac2cde5d1fa1579fae4a5e92af0ccbef4
4e13749febd38910aaa056d637a57cdd8827181f74b834d77fc3b8b03fa7c99c498a42df9517fea4175d6201f9380fc9
3a2dd881d09a2599be499f7e1c6fc58982929ef47b47c846629d264a9a09e369791d46805e8d50386a85ab0a92daa084
355342b112986225474ff3282bf7a91b26ba2fd013abeef6b4bb204092176c8bbda865cbdf
```

Comprobado al generarlo: `hpke.Suite(KEM.MLKEM768, KDF.HKDF_SHA256, AEAD.AES_256_GCM).decrypt(wrapped[5:], MLKEM768PrivateKey.from_seed_bytes(semilla), info)` devuelve la DEK; con el `key_id` terminado en `6`, o con `info = None`, lanza `InvalidTag`. (NV) dentro de la imagen Linux: lo cubre E0-2.
