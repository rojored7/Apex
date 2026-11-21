# ADR-008 · Firma de los respaldos por el bus de criptografía

## Estado

Aceptado el 2026-11-21 (Sprint 10, v1.0; S10-D5, S10-D17, S10-D56, S10-D59 y S10-D78; US-196). La firma por el bus CONVIVE con minisign, no la reemplaza: así lo decidió el usuario (S10-D5). El formato del payload firmado es irreversible con datos reales: cambiar un solo byte invalida todas las firmas ya guardadas en `crypto.backup_signatures`. Cambiarlo, o cambiar el algoritmo, el lugar donde vive la firma, o la regla de qué hace un respaldo sin firma del bus, exige detenerse y preguntar. (El nombre `ADR-008` sustituye al que el blueprint llamaba `ADR-009`; el de la envoltura ML-KEM pasa a `ADR-009`, S10-D59.)

## Contexto

Los respaldos ya salen firmados con minisign: el servicio `backup` (`infra/backup/run.sh`) firma `latest.json` y `backup_check` lo verifica con `BACKUP_SIGN_PUBKEY`. Esa firma es de una herramienta externa, con una llave en un archivo del servicio de respaldo. US-196 pide además una firma hecha con el bus de criptografía, con la misma custodia de llaves que el resto del sistema (rotación, `crypto_ops`, OpenBao) y con un algoritmo poscuántico.

Fuerzas en juego:

- La restauración en un servidor limpio debe seguir funcionando sin la base: `restore.sh` verifica minisign y nada más. La firma del bus vive en la base que se va a restaurar.
- El worker monta el volumen `backups` en solo lectura (S4A-D49) y así debe seguir: una firma escrita en el volumen exigiría quitar esa barrera.
- Una firma ausente no debe tumbar el sistema ni cambiar `/health`: minisign sigue avalando el respaldo. Una firma presente e inválida sí es una alarma.
- El api no firma nunca: firma el worker, y el api solo verifica (como en ADR-006).
- OpenBao 2.7.2 firma con `mldsa-65` en Transit (sonda de W0-5, S10-D78); el proveedor local firma con una semilla propia en `sign/` (G1).

## Decisión

**Payload.** `signature_payload(name, sha256, version=1)` es, todo en ASCII:

`b"apex-backup-sig-v1" + b"\n" + <name> + b"\n" + <sha256>`

- `name` es el nombre del juego que declara el manifiesto: `apex`, `pre-deploy` o `pre-restore`, un guion, `AAAAMMDD`, un guion y `HHMMSS` (UTC).
- `sha256` es el digest SHA-256 de los bytes EXACTOS de `latest.json` que minisign verificó en esa misma lectura (`bus.verified_manifest_bytes`), en 64 hexadecimales en minúscula. Como el manifiesto lleva el `sha256` de cada archivo del juego y de la instantánea de OpenBao, firmar su digest firma todo el juego.
- Cualquier otra entrada lanza `CanonicalError`. El prefijo separa dominios: la misma llave no firma otra cosa con el mismo formato (ADR-006 usa `apex-audit-sig-v1`).
- La versión viaja en `crypto.backup_signatures.payload_version`; quien verifica elige el constructor por esa columna.

Ejemplo (entradas ficticias, solo para fijar los bytes): con `name = apex-20261121-020000` y `sha256` igual a 32 veces `ab`, el payload es `apex-backup-sig-v1`, salto de línea, el nombre, salto de línea y los 64 caracteres.

**Algoritmo y llave.** Clase `backup.signature` (propósito `sign`, llave propia, nunca compartida con otra clase). El algoritmo por omisión es ML-DSA-65; Ed25519 solo si el proveedor no ofrece ML-DSA (Q27). Con `openbao` firma Transit (`apex-sign-backup`, no exportable); con `local`, la semilla `sign/sign-mldsa65.key`. La fila guarda `algorithm` y la clave pública (`crypto_keys.public_key`).

**Dónde vive la firma.** En la base, en `crypto.backup_signatures` (`0053`): append-only (triggers `BEFORE UPDATE OR DELETE` y `BEFORE TRUNCATE`, `ENABLE ALWAYS`), único `(manifest_sha256, key_id)`. `apex_worker` solo tiene `SELECT` e `INSERT`; `apex_backup` lee por `pg_read_all_data`; `apex_api` no tiene nada. El worker NO escribe en `backups` (S10-D5).

**Quién firma y cuándo.** Solo el worker, en el job `backup_sign` (07:00, justo antes de `backup_check`), y el CLI `sign-backup` (G3). Firma únicamente si minisign avaló esos bytes: sin manifiesto, sin `BACKUP_SIGN_PUBKEY` o con minisign inválida no firma (`omitida = 1`) y deja esa alarma a `backup_check`. Es idempotente por digest. Si ya hay una fila del mismo digest que no verifica, alerta `backup_bus_signature_invalid` y firma de nuevo solo si la llave activa es otra (S10-D56).

**Verificación sin custodio.** `check_manifest` verifica con la clave pública de la fila de `crypto_keys`, en proceso, sin proveedor ni keyring: funciona con OpenBao sellado y con llaves `decrypt_only` o `retired` (a propósito: así verifican las firmas de llaves rotadas). Con `name` exige además que la fila sea del mismo juego, no solo del mismo digest.

**Qué hace un respaldo sin firma del bus (S10-D17, decidido por el usuario).** Firma inválida: el respaldo se marca dañado (`corrupt`, G3). Firma ausente: solo una alerta al equipo; el estado y `/health` no cambian, porque minisign sigue verificando.

**Límite N y N+1 (S10-D56).** La firma del respaldo N se escribe a las 07:00, después del respaldo de las 02:00: queda dentro del respaldo N+1. Tras restaurar N, `verify-backup` responde 3 (sin firma del bus) para N y eso es lo esperado.

## Alternativas descartadas

- **Reemplazar minisign por la firma del bus.** Descartada por el usuario (S10-D5): la restauración en un servidor limpio no tiene base ni custodio y necesita una verificación que no dependa de ellos.
- **Escribir la firma en el volumen `backups` (`latest.json.busig`).** Obligaba a que el worker montara el volumen con escritura, que es justo la barrera que S4A-D49 mantiene.
- **Firmar archivo por archivo.** El manifiesto ya lleva el `sha256` de cada archivo; firmar su digest cubre el juego con una sola firma y una sola fila.
- **Firmar el manifiesto leyéndolo dos veces (una para minisign y otra para el digest).** Abre una ventana entre la firma y el uso; se usan los bytes de una sola lectura.
- **Que un respaldo sin firma del bus sea `corrupt`.** Una instalación que aún no corrió `init-keys --data-class backup.signature` quedaría en alarma permanente; se decidió solo alertar (S10-D17).

## Consecuencias

- Cuesta una tabla, una clase de llave, un job y un candado asesor (`4_270_007`); no cambia el servicio `backup` ni `restore.sh`.
- El job depende de que el worker tenga `BACKUP_SIGN_PUBKEY`; sin ella no firma y lo deja dicho en el log y en `omitida`.
- Una llave de la clase con firmas guardadas no se puede retirar (G3 amplía `retire_key`): `crypto.backup_signatures.key_id` es llave foránea `RESTRICT`.
- El api no tiene ningún permiso sobre la tabla (ni `SELECT`): `check_manifest` corre en el worker y en el CLI, nunca en un proceso del api; si una ruta del api necesitara verificar, habría que conceder `SELECT` y fijarlo en `test_db_grants.py`.
- Dos juegos no pueden compartir digest con nombres distintos: el nombre va dentro de los bytes del manifiesto.
- El ADR de la envoltura ML-KEM (`ADR-009`) depende de esta firma: `rewrap-keys` exige `verify-backup` en verde antes de empezar.
- Una firma válida prueba que el manifiesto no cambió desde que se firmó; no prueba cuándo se hizo el respaldo (`signed_at` es informativa) ni resiste a quien tenga la llave de firma y la base a la vez.

## Cómo se verifica

- `tests/core/test_backup_sign.py`: los bytes de `apex-backup-sig-v1`, la idempotencia por digest, el candado, la fila previa inválida (alerta y firma con otra llave) y `check_manifest` sin keyring.
- `tests/worker/test_backup_sign_job.py`: el job firma lo que minisign avaló, no escribe en la carpeta de respaldos, omite sin manifiesto o con minisign inválida, reintenta 2, 4 y 8 s con el custodio sellado y no lleva firmas ni digests en alertas.
- `tests/migrations/test_0053_crypto_backup_signatures.py`: forma de la tabla, append-only, `tgenabled = 'A'`, único `(manifest_sha256, key_id)` y `downgrade`.
- `tests/migrations/test_db_grants.py` y `tests/migrations/test_worker_role_paths.py`: `apex_worker` solo `SELECT` e `INSERT`; `apex_api` sin acceso.
- `tests/migrations/test_triggers_siempre_activos.py`: los dos triggers siguen en `ENABLE ALWAYS` tras las limpiezas.
- `tests/architecture/test_audit_sign_callers.py`: solo `core/backup_sign.py` firma con el bus fuera de `core/crypto` y de la auditoría; solo el job y el CLI llaman `sign_manifest`.
