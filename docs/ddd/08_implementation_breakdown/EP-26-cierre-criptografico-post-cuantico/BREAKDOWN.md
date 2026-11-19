# EP-26 · Cierre criptográfico post-cuántico — desglose técnico de épica

- **Épica:** `docs/ddd/06_epics/EP-26-cierre-criptografico-post-cuantico.md`
- **Versión:** v1.0
- **Historias:** US-196 a US-199 (4 historias, 21 puntos)
- **Plan que manda:** `docs/ddd/blueprints/sprint-10-plan.md` y las decisiones S10-D2, S10-D3, S10-D17 a S10-D20 y S10-D48 a S10-D60 de `docs/ddd/DECISIONES.md`. Donde este desglose y el plan chocan, manda el plan.

## Resumen

La épica cierra la v1.0 con cuatro cambios, todos dentro de `core/crypto`, `core/backup_sign.py`, `cli_ops/`, el worker y la imagen del api (sin imagen nueva ni `liboqs`):

- Firma de cada respaldo por el verbo `sign` del bus con la `data_class` `backup.signature`, guardada en la tabla `crypto.backup_signatures` y verificada en `backup_check` (US-196).
- Formato CycloneDX 1.6 del CBOM que ya existe desde v0.3, como formato adicional (US-197).
- Envoltura de las DEK con ML-KEM-768 por HPKE de `cryptography` y fila `kem` propia, apagada por defecto (US-198).
- Re-envoltura reanudable de las DEK existentes como `crypto_jobs` de `kind = rewrap_dek`, sin recifrar datos (US-199).

Ningún módulo de negocio cambia: el algoritmo va en el dato (`crypto_keys.wrap_algorithm`) y el que llama nunca lo elige.

## Correcciones aplicadas por DECISIONES.md

Lo que la primera versión de este desglose decía y era falso, o quedó superado:

- Sin `liboqs`: ML-KEM-768 y ML-DSA-65 salen de `cryptography` 50.0.2 (ya en `uv.lock`) sobre OpenSSL 4.0.3, comprobado dentro de la imagen sin red (S10-D2). No hay `liboqs`, ni `liboqs-python`, ni `OQS_INSTALL_PATH`, ni compilación en el `Dockerfile`, ni `mlkem_provider.py` con `oqs`; `oqs` sigue prohibido por nombre.
- Numeración de migraciones: las `0095` a `0098` no existen. La cadena real de esta épica es `0053_crypto_backup_signatures` (US-196), `0054_crypto_keys_wrap_alg` y `0055_crypto_keys_wrap_alg_nn` (US-198, pasos 1 y 3), `0056_crypto_keys_purpose_kem` (US-198) y `0057_crypto_jobs_kind_rewrap_dek` (US-199) (S10-D24).
- Vocabulario de `wrap_algorithm`: `A256GCMKW`, `transit-aes256-gcm96`, `ML-KEM-768` y `reference` (no `A256GCM-KW` ni `ML-KEM-768+transit`); `wrap_key_id` apunta a la fila `kem` (S10-D49).
- `kind` nuevo: US-199 usa el `kind` `rewrap_dek`, que `0057` agrega al CHECK de `crypto_jobs.kind` (el id mide 32 caracteres exactos); ya no se asume que `0003_crypto` sirva con el `rewrap` de la primera versión (la corrección N-05 queda sin efecto para este `kind`) (S10-D24, S10-D54).
- El paso 2 del relleno de `wrap_algorithm` NO es el comando `backfill-wrap-algorithm`: es un llenado dentro de `0054` y un trigger de relleno hasta `0055`, y es la excepción anotada a la regla de datos 8 de `CLAUDE.md` (S10-D6, S10-D58).
- Firma de respaldos sin archivo `.sig.json`: la firma vive en `crypto.backup_signatures` (append-only, único `(manifest_sha256, key_id)`), calcada de `audit.signatures`; lo firmado es el digest de los bytes exactos de `latest.json` que minisign verificó, con `signature_payload` `apex-backup-sig-v1` (S10-D56).
- El job `backup_sign` corre en el ciclo de las 07:00 justo antes de `backup_check`, no a las 02:30; no escribe en `backups` y el montaje `:ro` no cambia (S10-D56).
- ML-DSA-65 puro con contexto vacío; la llave local vive siempre en `sign/sign-mldsa65.key`; si Transit no interopera se crea la llave con `--algorithm Ed25519` explícito; llave Transit `apex-sign-backup` con `exportable=false` (S10-D55).
- US-196 (CA5, CA6 y CA8): los respaldos anteriores a v1.0 no tienen firma del bus (N-48). Una firma inválida marca el respaldo como dañado (`corrupt`) y una ausente solo alerta (`backup_bus_signature_missing`), sin cambiar `/health` (S10-D17). La firma del respaldo N queda dentro del respaldo N+1: tras restaurar N+1, `verify-backup` da 0 para N y 3 para N+1 (S10-D56).
- US-197: el CBOM CycloneDX se mantiene en v1.0 como formato adicional de `GET /crypto/cbom` y `cli cbom`, sin cambiar el JSON de US-146; la pregunta de Q26 queda resuelta con ese valor por defecto. En producción el CLI exige `--as` de un admin (S10-D57).
- US-198 (CA4 a CA6): sin `oqs` y sin imagen nueva. La envoltura es HPKE (`KEM.MLKEM768`, HKDF-SHA-256, AES-256-GCM) y el formato `apxk1` mide 1.173 bytes fijos con etiqueta de autenticación derivada de la semilla (S10-D48). La semilla de la fila `kem` NO es una `LoadedKey`: se abre bajo demanda y se pone en ceros (S10-D50). La corrección N-48 que aceptaba un adaptador `liboqs` con su debilidad documentada queda sin efecto; la debilidad que sí se documenta es que activar ML-KEM-768 no sube la seguridad mientras la privada viva bajo la KEK simétrica (S10-D18, ADR-009).
- US-199: sin `--resume` (repetir el comando reanuda el job `pending|running|failed`); `--confirm REENVOLVER` es opcional y, si falta, se pide por la terminal; rol admin y `--as` siempre; guarda de base antes de cargar llaves (solo `apex_test`, `*_smoke` y `*_ensayo`; S10-D3); además `--to classic`, `--max-keys`, `--status` y `--dry-run` (S10-D20, S10-D54).

## Validación contra el dominio y la arquitectura

- Dominio: `CryptoKey` (2.13) gana `wrap_algorithm` y `wrap_key_id`, y el propósito `kem`; `CryptoJob.kind = rewrap_dek` (0057); `CryptoOp` registra `sign`, `verify`, `wrap` y `unwrap` con `batch_id`. Invariantes: una sola llave `active` por (`purpose`, `data_class`); el material en claro nunca se persiste; re-envolver nunca deja una DEK sin envoltura válida.
- Clases de dato nuevas: `backup.signature` (sign) y `key.wrap` (nombra la fila `kem`). `sign_key_ref(data_class)` y `SIGN_KEYS` en `core/crypto/sign_keys.py` separan la firma de la auditoría (`audit.signature`, Ed25519) de la de respaldos.
- Un solo adaptador de envoltura (`kem.py`, `envelope.py`, `Unwrapper`): `kem.py` es el único importador de `mlkem` y `hpke`; `kem_seal` deriva la pública de la semilla y nunca confía en la columna `public_key` (S10-D52). `test_wrap_single_door.py` y `test_wrapped_purposes_single_source.py` lo fijan.
- `core/crypto/service.py` se parte antes de G3: `G0` crea `core/crypto/service_rules.py` con lo puro (`next_key_state`, `validate_reason`, `_signatures_reference`, `recent_kek_verify`) y `service.py` lo reexporta (S10-D71).
- Roles: `GET /crypto/cbom` y `GET /crypto/jobs` solo admin. Los comandos de CLI atribuyen con `--as <email>` (N-15).
- Auditoría: exportaciones CBOM como `export`; cada firma, verificación, wrap y unwrap en `crypto_ops`.
- Irreversibilidad (`CLAUDE.md`): activar `CRYPTO_WRAP_ALG=ML-KEM-768`, `init-keys --data-class key.wrap` y `rewrap-keys` NO son pasos del despliegue. Solo se prueban en `apex_test` y en bases `*_smoke` (S10-D3). Ningún agente ni guion pasa `--i-know-real-database`. La guía `docs/operacion/re-envoltura.md` es para el usuario y dice «no lo ejecuta ningún agente».

## Tablas y migraciones

- `0053_crypto_backup_signatures` (G2, US-196): `crypto.backup_signatures` con `manifest_name`, `manifest_sha256` (único con `key_id`), `signature`, `key_id` (FK `RESTRICT`), `algorithm` (`Ed25519` o `ML-DSA-65`), `payload_version` y `signed_at`; triggers append-only `ENABLE ALWAYS`. Tablas clasificadas: 34.
- `0054_crypto_keys_wrap_alg` (K1, US-198): columna `wrap_algorithm` nula, llenado según el proveedor y trigger de relleno; paso 1 de 3.
- `0055_crypto_keys_wrap_alg_nn` (K1, US-198): `wrap_algorithm` pasa a `NOT NULL`; falla con mensaje claro si queda alguna fila nula.
- `0056_crypto_keys_purpose_kem` (K2, US-198): propósito `kem`, `wrap_key_id` con FK y trigger de referencia, y `ck_crypto_keys_wrap_shape` con `length(wrapped_material) = 1173` y los prefijos de las envolturas clásicas (`apxw1` y `vault:v`; S10-D49). Extiende la guarda de `0003`.
- `0057_crypto_jobs_kind_rewrap_dek` (R1, US-199): agrega `rewrap_dek` al CHECK de `crypto_jobs.kind`.

## Services y eventos

- `core/crypto/kem.py` (puro; K0): `kem_seal` y `kem_open`; `wrapped_material = b"apxk1" || enc || ct || tag`; `info = b"apx-dek-wrap-kem-v1\n" + key_id + b"\n" + kem_id`; la etiqueta HMAC-SHA-256 se comprueba con `hmac.compare_digest` antes de desencapsular. El formato se congela en K0 con vector y revisión de `security-reviewer`.
- `core/crypto/{envelope,keyring,bootstrap,migration,rotation,kek_backup,inventory}.py`: los lectores deciden por `wrap_algorithm` (K1 y K2); con `CRYPTO_WRAP_ALG = ML-KEM-768` y sin `kem` activa, falla cerrado con `kem_missing` (K3).
- `core/crypto/rewrap.py` (R1): `REWRAP_KIND = "rewrap_dek"`, `plan_rewrap` (pura), `rewrap_keys` y `wrap_counts`; una transacción por llave, verificación (incluida la etiqueta) antes del `UPDATE`, `rotation.kek_lock` durante la corrida.
- `core/backup_sign.py` (G2): `signature_payload`, `sign_manifest` y `check_manifest`; `worker/jobs/backup_sign.py` (job `backup_sign`, antes de `backup_check`).
- `core/crypto/cbom_cyclonedx.py` (Q1): `to_cyclonedx(...)` pura y determinista, sin material ni referencias de llaves `sign`.
- `cli_manifest.custody_proofs(..., snapshot="if_openbao")` (R1); los cuatro comandos actuales siguen exigiendo la instantánea.
- Eventos de dominio: ninguno.

## Endpoints

- `GET /api/v1/crypto/cbom` — roles: admin (parámetro de formato: JSON interno o CycloneDX)
- `GET /api/v1/crypto/jobs` — roles: admin (con jobs `rewrap_dek`)
- Rutas nuevas: ninguna.

## Componentes de front

- `web/src/features/system/ExportCbomButton.tsx` en `Llaves`: menú «Exportar CBOM» con dos opciones (JSON interno y CycloneDX) y `// DESIGN-GAP:` si el diseño no dibuja el menú (F8).
- `cryptoLabels.ts` y la tabla de `Llaves`: columna «Envoltura» y fila `kem`; `CryptoJobs` muestra `rewrap_dek` (F8, S10-D60).
- Pruebas Vitest del menú, de la tabla y de los trabajos; E2E `web/tests/e2e/stack/system-cbom.spec.ts`.

## Worker, CLI e infraestructura

- CLI nuevos: `cbom` (`--as` de un admin en producción), `sign-backup [--manifest] --as <email>` (0 firmó o sin novedades, 1 falló, 2 sellado), `verify-backup [--manifest]` (0 válido, 1 algo no verifica, 3 sin fila de firma del bus), `rewrap-keys --to <ML-KEM-768|classic> --as <email> [--confirm REENVOLVER] [--manifest ...] [--dry-run] [--status] [--max-keys N]`. Ampliados: `init-keys --data-class backup.signature` y `--data-class key.wrap`, con `--algorithm`, y `--migrate-layout` (la llave ML-DSA va siempre en `sign/`).
- Variable nueva `CRYPTO_WRAP_ALG` (`classic` por defecto; declarada en `api` y `tools`, no en `worker`; `deploy.sh` la deja en la línea fija del rollback).
- OpenBao: llave Transit `apex-sign-backup` (`exportable=false`, `allow_plaintext_backup=false`), `apex-api.hcl` sin acceso a ella; `bootstrap.sh --reissue-tokens` cambia TODOS los tokens y obliga a recrear api, worker y tools (S10-D19, S10-D55).
- Licencias: ninguna dependencia de ejecución nueva en esta épica; `jsonschema` (MIT) solo en el grupo de desarrollo, para validar el CBOM contra el esquema CycloneDX 1.6 versionado en `api/tests/fixtures/cyclonedx/`.
- ADR: `ADR-008-firma-de-respaldos-por-el-bus.md` (G2), `ADR-009-envoltura-ml-kem-de-las-dek.md` (K0, con el vector) y cambio de `ADR-002` en K2 (sección «1 ter»); el número de ADR-008 y ADR-009 se intercambió respecto al blueprint (S10-D59).
- Documentación: `docs/operacion/re-envoltura.md` (nueva), `llaves.md`, `respaldo-y-restauracion.md`, `openbao.md`, `actualizar.md` y `docs/RUNBOOK.md`.
- Humo: `prod-smoke.sh --provider openbao` deja el api en OpenBao (X1; cierra la deuda S10-D10) y `scripts/ci/rewrap-smoke.sh` ensaya la re-envoltura solo en la base del proyecto `apex-smoke` (X2).

## Dependencias

- EP-13 · US-114 (respaldo nocturno con `age`), US-115 (`backup_check` y campo `backup` en `/health`), US-116 (respaldo de la KEK).
- EP-15 · US-133 y US-134 (OpenBao con Transit y `OpenBaoProvider`), US-135 (patrón de migración reanudable de proveedor), US-136 (estado degradado con OpenBao sellado).
- EP-17 · US-140 y US-141 (llave de firma por `data_class` y patrón de firma; `init-keys --data-class`).
- EP-18 · US-143 (inventario), US-144 (bitácora y jobs), US-145 (un job en curso por tipo), US-146 (CBOM interno y router admin).
- EP-02 · US-024 (`crypto_jobs`), US-027 (firma en el bus), N-06 (`digest`).
- EP-01 · US-113 / N-50 (`worker.job_runs`).

## Riesgos

- Front condicionado a D1: solo afecta el menú de exportación de US-197 (unas 2 h).
- OpenBao sin ML-DSA en Transit: sonda de W0-5 con `mldsa-65` en proceso; si falla, G1 entrega OpenBao con Ed25519 y se anota (parada 9, S10-D55). Si fallan las primitivas de `cryptography` (HPKE con ML-KEM-768 o ML-DSA-65), es parada dura: el Bloque K no empieza (S10-D70, punto 13).
- Formato `apxk1` fijado con un error: K0 con vector, etiqueta de H-1 y revisión antes del checkpoint; `CRYPTO_WRAP_ALG` apagado, de modo que en v1.0 ninguna base real tiene filas `apxk1`.
- Re-envoltura irreversible o fuera de una base de prueba: verificación antes del `UPDATE`, una transacción por llave, reanudación, respaldo firmado previo, guarda de base antes de cargar llaves y `test_rewrap_guard.py`.
- Migración de llenado de `wrap_algorithm` en producción: pruebas desde `0044` con filas `local`, `openbao` y `sign` (W0-5, K1).
- Firma de respaldos dependiente de OpenBao abierto: un respaldo con OpenBao sellado queda sin firma hasta la siguiente corrida; `backup_sign` reintenta y alerta.
- Cambio del puerto de firma: rompe la firma de la auditoría si se hace mal; sus pruebas van en el gate de G1.

## Estado y estimación por historia

- US-196 · Firma de backups — **READY** — 24 h — Firma por el bus con `backup.signature` desde un job del worker, tabla `crypto.backup_signatures` y verificación en `backup_check`; anteriores a v1.0 sin firma (N-48); ML-DSA-65, o Ed25519 explícito si Transit no interopera (Q27).
- US-197 · CBOM CycloneDX — **READY** — 12 h — Se mantiene en v1.0 como extensión de `GET /crypto/cbom` y `cli cbom`, sin cambiar el JSON de US-146 (resuelto con el valor por defecto de Q26).
- US-198 · Envoltura de llaves con ML-KEM — **READY** — 40 h — `wrap_algorithm` en tres pasos y HPKE de `cryptography` con el formato `apxk1` de 1.173 bytes y etiqueta; sin `liboqs` (S10-D2).
- US-199 · Re-envoltura reanudable de DEKs — **READY** — 24 h — `crypto_jobs.kind = rewrap_dek` con `0057`, confirmación `REENVOLVER`, actor admin y guarda de base, una transacción por llave.

## Total de la épica

- **Total: 100 h**
