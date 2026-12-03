# Re-envolver las llaves de datos con ML-KEM-768 (`rewrap-keys`)

Guía para la persona que opera APEX. **Este comando no lo ejecuta ningún agente ni ningún guion del repositorio**: existe, está probado y se entrega completo, pero solo corre sobre bases de prueba (`apex_test`, bases terminadas en `_smoke` o `_ensayo`). Sobre la base de desarrollo del stack `apex` o sobre producción lo ejecuta una persona, cuando decida hacerlo, siguiendo esta guía (decisiones S10-D3, S10-D18 y S10-D54).

## Qué hace y qué no hace

- Cada llave de datos (DEK) vive envuelta en `crypto.crypto_keys`. Hoy se envuelve con la KEK (`apxw1` en el proveedor local, `vault:v<n>:` en OpenBao). `rewrap-keys --to ML-KEM-768` la envuelve con una fila `kem` (formato `apxk1`, ADR-009) y `--to classic` la devuelve a la envoltura de siempre.
- Cambia SOLO la envoltura de cada llave: `wrapped_material`, `wrap_algorithm`, `wrap_key_id` y `provider`. La DEK es la misma, así que ningún dato cifrado (`apx1.…`) ni ningún blob de la auditoría cambia.
- **No sube la seguridad por sí solo.** Mientras la semilla ML-KEM viva envuelta con la KEK simétrica, quien rompe la KEK abre también la semilla. Por eso `CRYPTO_WRAP_ALG` queda en `classic` y esta re-envoltura no se recomienda todavía en producción (ADR-002, ADR-009).
- No toca las filas `sign` ni la propia fila `kem`.

## Antes de empezar (todo debe estar en verde)

1. Una versión de APEX con la migración `0057` aplicada (`/health` con `migrations: ok`).
2. La fila `kem` creada: `init-keys --data-class key.wrap --as <correo de un admin>`. Sin ella el comando se niega (`no hay una fila kem activa`).
3. Un respaldo reciente y firmado: el servicio `backup` escribe `latest.json` con firma minisign y el job `backup_sign` (o `sign-backup`) deja la firma del bus de ESE manifiesto. Compruébalo con `verify-backup`: debe salir 0.
4. Un `verify-kek-backup --as <correo>` con resultado `ok` de menos de 24 horas (mientras exista una KEK local).
5. Con OpenBao (`CRYPTO_PROVIDER=openbao` o llaves custodiadas por él): el manifiesto debe traer además la instantánea verificada de OpenBao. Con el proveedor local no se pide.
6. Nada más corriendo sobre las llaves: ni `rotate-key`, ni `rotate-kek`, ni `migrate-provider`, ni una rotación desde la pantalla. El comando toma el mismo candado que `rotate-kek` y sale 2 si hay otra operación en curso.

## Ensayo en una base de prueba

El ensayo completo (las dos variantes de proveedor, el corte a mitad y la reanudación) lo prepara el slice S10-X2 como `scripts/ci/rewrap-smoke.sh`, sobre el proyecto `apex-smoke`; las pruebas automáticas corren sobre `apex_test`. Ahí corre el comando sin ninguna bandera especial, porque el nombre de la base termina en `_smoke`.

## Ejecutar sobre una base que no es de prueba

La guarda del comando mira `SELECT current_database()`. Si el nombre no termina en `_test`, `_smoke` o `_ensayo`, sale 2 antes de cargar ninguna llave. Quien decida correrlo a mano sobre otra base, bajo su responsabilidad, agrega la bandera `--i-know-real-database`:

```
$DC --profile tools run --rm tools rewrap-keys --to ML-KEM-768 --as <correo de un admin> --i-know-real-database --dry-run
$DC --profile tools run --rm tools rewrap-keys --to ML-KEM-768 --as <correo de un admin> --i-know-real-database --max-keys 3
```

Con `$DC="docker compose --env-file .env --env-file .env.ops -f infra/compose.yml"`. Recomendado: primero `--dry-run` (imprime cuántas llaves toca y no escribe nada), luego una tanda pequeña con `--max-keys 3`, reinicio de `api` y `worker`, lectura de un socio y de una medida, y recién entonces el resto.

Opciones:

- `--to ML-KEM-768|classic`: el destino. `classic` es la vuelta atrás por software mientras la fila `kem` siga abriendo.
- `--as <correo>`: obligatorio; debe ser un admin activo.
- `--confirm REENVOLVER`: la palabra literal; sin la opción el comando la pide por la terminal.
- `--manifest <ruta>/latest.json`: por omisión `/data/backups/latest.json`; debe quedar bajo `BACKUP_DIR`.
- `--max-keys N`: procesa N llaves y deja el trabajo `failed` con el código `interrupted` (salida 1); repetir el comando lo reanuda.
- `--dry-run`: imprime el plan y no escribe.
- `--status`: solo lectura; cuenta las filas por tipo de envoltura (`A256GCMKW`, `transit-aes256-gcm96`, `ML-KEM-768`, `reference`) y el último trabajo `rewrap_dek`.

## Salidas

- `0`: terminó o no había nada que hacer (no abre trabajo ni pide pruebas de custodia).
- `1`: falló una llave (mensaje fijo, sin texto del proveedor), se interrumpió con `--max-keys` o la base estaba ocupada. Repite el mismo comando: reanuda el mismo trabajo.
- `2`: rechazo (base que no es de prueba, sin `--as` de un admin, sin fila `kem`, falta una prueba de custodia, confirmación mala u otra operación de llaves en curso).

## Si se corta a mitad

Cada llave es una transacción propia y la envoltura nueva se abre y se compara con la DEK original ANTES de escribirla, así que un corte (cierre de la terminal, reinicio, OpenBao sellado) deja la base con envolturas mezcladas que SIGUEN siendo legibles: el keyring decide el formato por fila. Repite el comando; no hace falta ninguna bandera para reanudar. `--status` muestra cuántas filas quedan en cada formato.

## Volver atrás

- Por software: `rewrap-keys --to classic` (mismas pruebas de custodia). Las filas vuelven a `apxw1` o `vault:v<n>:` y `wrap_key_id` queda en nulo.
- Con una imagen anterior a v1.0: no corre sobre el esquema nuevo (`migrations: mismatch`); volver atrás pasa por restaurar el respaldo previo al despliegue. Si `--status` muestra filas `ML-KEM-768`, toda imagen a la que se vuelva debe ser v1.0 o posterior.

## Cosas que esta operación no hace

- No rota la KEK ni la fila `kem` (`rotate-kek` sigue siendo el comando de la KEK; `retire-key` se niega a retirar una `kem` con llaves que dependan de ella; `retire-local-kek` se niega mientras una `kem` o una llave sigan custodiadas por la KEK local).
- No imprime ni guarda material de llaves: la salida y la auditoría llevan solo conteos y el tipo de operación (`{event: rewrap_keys, to, total, done}`).
