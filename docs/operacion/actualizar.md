# Actualizar APEX en un servidor

Guía para la persona que pone una versión nueva en un servidor ya instalado (`instalar-en-servidor.md`).
La actualización se hace con **un solo comando**, `infra/deploy.sh`, que verifica todo antes de tocar
nada, respalda, construye las imágenes en el propio servidor, levanta la versión y comprueba que
quedó sana. No usa registro de imágenes: construye desde el código de la etiqueta.

## Antes de empezar

1. **La versión y su SHA.** Una versión es una etiqueta `vX.Y.Z`. Su SHA completo (40 caracteres) está
   en el `CHANGELOG.md` (cuerpo de la sección de esa versión) o en la página del Release de GitHub.
   Cópialo del Release (o del `CHANGELOG.md` publicado), **no del clon del servidor**: `--expect-sha` existe
   para que una etiqueta movida o falsificada no se despliegue, y un SHA tomado del mismo clon que se
   quiere comprobar no comprueba nada.
2. **La copia de la KEK.** Ten a mano el archivo `kek.age` que exportaste (`respaldo-y-restauracion.md`).
   `deploy.sh` no lo descifra; exige que exista, sea legible y empiece por la cabecera de `age`
   (`age-encryption.org/v1`) como constancia de que la copia está hecha.
3. **El servidor sano.** `docker compose --env-file .env --env-file .env.ops -f infra/compose.yml ps`
   con `db` en marcha. Este script actualiza un servidor instalado; no instala.
4. **Los archivos de entorno.** `.env` y `.env.ops` con modo 600, tuyos, sin valores `cambiar-esto`,
   no versionados.
5. **Docker al día (S6-D78).** Docker Engine 26 (API 1.45) o superior y Compose 2.26 o superior: el
   worker monta solo `custody/` del volumen `keys` y eso exige `volume.subpath`. `deploy.sh` lo
   comprueba al empezar y sale con 2 si no se cumple.
6. **Rutas de llaves en `.env` (v0.3 y v0.4).** `CRYPTO_LOCAL_KEK_PATH`
   pasa a `/run/apex/keys/custody/...`; **desde v0.4 borra del `.env` la línea
   `CRYPTO_LOCAL_SIGNING_KEY_PATH`** (no la dejes vacía: vale `.` y el api no arranca; el valor por
   omisión es `/run/apex/keys/sign/sign-ed25519.key`, carpeta que el api no monta, S7-D23);
   `deploy.sh` sale con 2 antes de construir si la línea está vacía o apunta fuera de `sign/`.
   `JWT_PRIVATE_KEY_PATH` y `JWT_PUBLIC_KEY_PATH` pasan a
   `/run/apex/keys/jwt/...` (mira `.env.example`). Actualiza las tres ANTES de desplegar:
   `deploy.sh` sale con 2 sin construir si alguna sigue plana (S6-D91), porque tras mover los
   archivos el api no los encontraría. `deploy.sh` mueve los archivos del volumen
   (`tools init-keys --migrate-layout`, después de construir y antes de `up -d`); si un archivo está
   en los dos layouts sale con 2 sin levantar nada y `docs/RUNBOOK.md` §12 dice cómo resolverlo.

## Paso a paso

Desde la raíz del repositorio, en el servidor:

```
git fetch --tags
bash infra/deploy.sh --ref v0.1.0 --expect-sha <SHA de 40 caracteres> --kek-file /ruta/a/kek.age --i-know-unsigned-ref
```

En v0.1 las etiquetas no se firman (la firma llega en v0.2), así que `--i-know-unsigned-ref` es
obligatorio: sin la bandera el script sale con 2 ("etiqueta sin firma verificable"). Al pasarla aceptas
que la única garantía es el SHA que copiaste del Release.

Si usas la identidad de verificación del respaldo (lo recomendado), añade el archivo de Compose
adicional para que el servicio `backup` no la pierda al recrearse:

```
DEPLOY_COMPOSE_EXTRA=infra/compose.verify.yml bash infra/deploy.sh --ref v0.1.0 --expect-sha <SHA> --kek-file /ruta/a/kek.age --i-know-unsigned-ref
```

Con el perfil `tls` (Caddy, `tls.md`) la variable lleva también el overlay y el perfil:

```
DEPLOY_COMPOSE_EXTRA="infra/compose.verify.yml -f infra/compose.tls.yml --profile tls" bash infra/deploy.sh --ref v0.3.0 --expect-sha <SHA> --kek-file /ruta/a/kek.age --i-know-unsigned-ref
```

Solo se admiten `infra/compose.verify.yml`, `infra/compose.tls.yml` (con o sin `-f`) y `--profile tls`; cualquier otra palabra hace salir con 2. Con el perfil, `web` ya no publica `WEB_PORT`: la sonda de salud entra al contenedor (`exec -T web wget`), `caddy` debe quedar `healthy` (si no, el despliegue falla como un api sin salud y deja el `rollback-<fecha>.txt`) y el entorno de `caddy` solo puede traer sus cinco variables (se revisan los nombres). Si `APEX_CADDY_IP` de `.env.ops` no es `172.30.0.11`, `deploy.sh` renderiza el snippet `real-ip.conf` en `DEPLOY_STATE_DIR` y lo monta con `APEX_REAL_IP_CONF` (`tls.md`, «IP de Caddy distinta»). Limitación: durante el sondeo con el perfil, un api sellado (503 sin cuerpo para `wget`) se ve como no sano.

Lo que hace, en orden (si algo de los pasos 1 a 5 falla, no se tocó nada del servidor: el código solo
pasa a la etiqueta al final de la preverificación y, si luego algo la rechaza, vuelve a donde estaba):

1. Valida los argumentos: `--ref` debe ser `vX.Y.Z` (nunca una rama) y `--expect-sha` 40 caracteres.
2. `git fetch --tags`; la etiqueta debe resolver exactamente al SHA esperado.
3. Exige una firma verificable: con `.github/allowed_signers` usa `git verify-tag`; sin ese archivo (v0.1)
   o con firma inválida sale con 2 salvo que pases `--i-know-unsigned-ref`.
4. Exige el árbol de trabajo limpio.
5. Revisa `.env` y `.env.ops` (modo, dueño, sin seguimiento de git, sin ejemplos, contraseñas de 24
   caracteres o más y distintas), la copia de la KEK y, si hay respaldo, `BACKUP_AGE_RECIPIENT` y
   `BACKUP_SIGN_PUBKEY`. Después pasa al SHA de la etiqueta (`git checkout -q --detach`), valida
   `docker compose config -q` y que `db` esté en marcha; si algo de eso falla, devuelve el código.
6. Hace un respaldo `pre-deploy` (dos archivos cifrados y un manifiesto firmado) y comprueba que está
   completo y que su firma verifica. Si falla, no sigue.
7. Etiqueta las imágenes que corren ahora como `apex-api:prev-<fecha>`, `apex-web:prev-<fecha>` y
   `apex-backup:prev-<fecha>` y guarda `deploy-<fecha>.state.json`.
8. Construye las imágenes con `GIT_SHA=<etiqueta>` y ejecuta `docker compose up -d`. `migrate` y
   `dbsetup` corren solos antes del api.
9. Pregunta cada 3 segundos a `http://127.0.0.1:<WEB_PORT>/api/v1/health` hasta
   `DEPLOY_HEALTH_TIMEOUT` (120 s por omisión) y exige `"db":"ok"` y `"migrations":"ok"`.
   Con OpenBao sellado (`"crypto":"sealed"`, HTTP 503 con `db` y `migrations` en `ok`) el despliegue
   **sale con 0** y avisa "api en estado sellado: desellar OpenBao": no es un fallo; desselle según
   `docs/operacion/openbao.md` §4 y el api se recupera solo en 40 segundos o menos (S5-B3).
10. Lee el entorno del api (`/proc/1/environ`): no debe traer contraseñas de operación, debe usar el rol
    `apex_api` y su `APP_VERSION` debe ser la etiqueta.
11. Imprime `despliegue listo: versión ...`.

`APP_VERSION` (la `version` de `/health`) sale de `GIT_SHA` en el `up`: `deploy.sh` exporta `GIT_SHA=<etiqueta>` en la construcción y
en el arranque. Si arrancas el stack a mano sin exportarla, `version` sale `dev`.

Los archivos de estado quedan fuera del repositorio, en `${XDG_STATE_HOME:-$HOME/.local/state}/apex-deploy/`
(o en `DEPLOY_STATE_DIR` si lo defines). Conserva esa carpeta mientras dure la versión.

## Qué significa cada salida

| Salida | Significa | Qué hacer |
|---|---|---|
| `0` | Desplegado y sano. | Entra a la aplicación y revisa. Nada más. |
| `2` | Se rechazó en la preverificación. **No se tocó nada** (el mensaje dice por qué: SHA distinto, árbol sucio, `.env` con modo 644, contraseña corta, `db` detenida...). | Corrige lo que dice y repite. |
| `1` y el mensaje habla de respaldo | El respaldo `pre-deploy` falló o quedó incompleto. No se construyó ni se levantó nada. | Revisa `docker compose logs backup`, la identidad y la llave de firma; repite. |
| `1` y el mensaje habla de construcción | La construcción falló. Lo que corría no se tocó. | Lee el error de `docker compose build`; repite. |
| `1` tras `up -d` o por la salud | El servidor quedó con la versión nueva a medias o sin sanar. Imprime las últimas 100 líneas del log del api y escribe `rollback-<fecha>.txt`. | Sigue la sección siguiente. |

Opciones para casos excepcionales (usa solo si sabes por qué):
`--i-know-no-backup` (no hace respaldo `pre-deploy`: la base no tendrá vuelta atrás) y
`--i-know-unsigned-ref` (obligatoria en v0.1: continúa sin firma de etiqueta verificable). `DEPLOY_SKIP_BUILD=1` reutiliza imágenes ya construidas, pero solo si su
etiqueta `org.opencontainers.image.revision` coincide con `--ref`.

## Si salió 1 después de levantar: volver atrás

`rollback-<fecha>.txt` lista las etiquetas `prev-*`, el respaldo previo y los comandos para volver al
código y a las imágenes anteriores. **El script no restaura la base.** Si la migración nueva ya corrió,
volver a la imagen vieja no deshace el esquema. Decide con `docs/RUNBOOK.md` sección 12
("Despliegue, rollback y `migrations: mismatch`"): primero intenta que la versión nueva sane (a veces
el api solo necesitaba más tiempo: `curl` al `/health` otra vez); si no, vuelve al código y las imágenes
anteriores con `rollback-<fecha>.txt` y, solo si el esquema nuevo lo exige, restaura el respaldo
`pre-deploy` con `restore.sh` (`respaldo-y-restauracion.md`).

## Paso de despliegue de v0.6: derivar los récords de los resultados anteriores

Desde v0.6 `GET /notifications` y `GET /notifications/today` devuelven `can_whatsapp` en cada aviso, y el
front lo exige (el esquema es estricto). El api y el web de v0.6 se despliegan juntos: una pestaña que
quedó abierta con el bundle anterior (v0.5) o, al revés, un web nuevo contra un api viejo, ven la lista
como respuesta inválida. Tras el `up`, quien tenga el panel abierto debe recargar la página.

Al pasar de v0.5 a v0.6 los resultados ya guardados no tienen récords personales. Si no se derivan,
el primer resultado que se cargue en v0.6 de cada socio quedaría como su «RM» aunque tenga marcas
mejores de antes. Una vez que `deploy.sh` termine con 0 (después del `up`), corre:

```
DC="docker compose --env-file .env --env-file .env.ops -f infra/compose.yml"
$DC --profile tools run --rm tools derive-records --dry-run --as <correo de un admin>
$DC --profile tools run --rm tools derive-records --as <correo de un admin>
```

El primero solo cuenta lo que crearía y no escribe nada. El segundo lo hace. Repetirlo no duplica:
la segunda corrida debe decir `creados 0` y salir con 0. Si sale con 1, el resumen dice cuántos
socios quedaron `ocupados` o `fallidos`: repite el comando (guía en `atleta.md`).

## Pasos de despliegue de v1.0: portal del socio, push y firma de respaldos

El api y el web de v1.0 van juntos, igual que en v0.6: los avisos traen `record_id` y las
preferencias del socio traen `has_push`, y el front los exige. Tras el `up`, quien tenga el panel
abierto recarga la página.

1. **Antes del despliegue**, el respaldo y la copia de la KEK de siempre (sección «Antes de empezar»).
2. **`.env` y `.env.ops`:**
   - Genera el par VAPID una sola vez:
     `$DC --profile tools run --rm -v "$PWD/salida:/salida" tools vapid-keys --out /salida/vapid.env`.
     La llave privada va solo al archivo, que queda con modo 600, nunca a la pantalla.
   - Copia `VAPID_PUBLIC_KEY` y `VAPID_SUBJECT` (un `mailto:` del gimnasio) a `.env`.
   - Copia `VAPID_PRIVATE_KEY` a `.env.ops`: la reciben solo el worker y `tools`, y el api la tiene vacía.
   - Borra el archivo.
   - `CRYPTO_WRAP_ALG` se queda en `classic`. Las cuotas nuevas del portal (`USER_*`) son opcionales.
3. **Si usas OpenBao, reemite los tokens ANTES de desplegar.** v1.0 suma la llave de firma de
   respaldos, y sus políticas solo se aplican al reemitir:
   - Con OpenBao desellado y dos custodios con tres llaves de desello, corre
     `$DC --profile bootstrap run --rm openbao-bootstrap --reissue-tokens`. El detalle está en
     `openbao.md`, sección 6.
   - Esto cambia TODOS los tokens (api, worker, tools y respaldo) y revoca los viejos en el acto.
     Recrea api, worker y tools con `$DC up -d --force-recreate api worker tools`, sumando
     `-f infra/compose.openbao.yml`.
4. **Despliega** con `bash infra/deploy.sh --ref v1.0.0 --expect-sha <SHA> --kek-file <copia> --i-know-unsigned-ref`.
   `migrate` aplica `0045` a `0059` y `dbsetup` clasifica las tablas nuevas. El primer arranque del api
   crea las llaves del correo de acceso del socio (`auth.login_email`). Comprueba `/health` con
   `migrations: ok` y `crypto: ok`.
5. **La llave de firma de respaldos:**
   `$DC --profile tools run --rm tools init-keys --data-class backup.signature --as <correo de un admin>`.
   Desde la mañana siguiente el worker firma el manifiesto. Para firmar el último a mano:
   `$DC --profile tools run --rm tools sign-backup --as <correo>`. `verify-backup` debe salir con 0
   (`respaldo-y-restauracion.md`, «Firma del bus sobre el manifiesto»).
6. **Plantilla y regla de récord:**
   `$DC --profile tools run --rm tools seed-notifications --as <correo de un admin>`.
   Es idempotente: crea la regla «Récord nuevo» del canal push si falta.
7. **El canal push** se enciende en Configuración, pestaña Canales. Para ver o cambiar el intervalo
   del envío: `$DC --profile tools run --rm tools push-interval [--set <60 a 3600>] --as <correo>`.
   El worker lo aplica en menos de un minuto, sin reiniciar.
8. **Las cuentas del portal** se crean desde la ficha de cada socio con «Crear acceso al portal». Un
   socio sin autorización de datos entra al portal, pero no activa canales ni registra medidas.
9. **Lo que NO es parte del despliegue:** `rewrap-keys`, `init-keys --data-class key.wrap` y
   `CRYPTO_WRAP_ALG=ML-KEM-768`. Los decide quien opera, con `re-envoltura.md`, y solo sobre bases de
   prueba.

## Volver de v0.6 a v0.5

Primero intenta lo de la sección «Si salió 1 después de levantar». Si hay que volver a v0.5:

1. **Camino seguro, siempre válido:** saca un volcado de la base tal como está y restaura el respaldo
   pre-deploy (`respaldo-y-restauracion.md`). Si ya se guardaron medidas o récords reales en v0.6, esas
   filas se pierden: es una decisión irreversible y la toma una persona.
2. **Camino alterno, solo sin medidas reales:** con la imagen de v0.6 todavía puesta, baja el esquema y
   luego despliega la etiqueta anterior:

   ```
   DC="docker compose --env-file .env --env-file .env.ops -f infra/compose.yml"
   $DC run --rm migrate alembic downgrade 0041_results_session_index
   bash infra/deploy.sh --ref v0.5.0 --expect-sha <sha de v0.5.0> --kek-file /ruta/kek.age --i-know-unsigned-ref
   ```

   El `downgrade` borra el esquema `athletes` (medidas y récords). Las llaves de `athlete.metric` se
   quedan en `crypto_keys` (una llave nunca se borra) y v0.5 arranca con ellas. Compose y `dbsetup` deben
   correr desde el árbol de v0.5.0, que es lo que hace `deploy.sh --ref v0.5.0`: con el de v0.6, `dbsetup`
   falla cerrado porque intenta dar permisos sobre las tablas de `athletes` que ya no existen.

Probado el 2026-11-18 en el stack desechable `apex-smoke`: el `downgrade` bajó de `0044` a `0041`,
`api` y `worker` de v0.5.0 quedaron sanos, `/health` respondió 200 con `crypto ok` y `migrations ok`, y
el login y el `reveal` del documento de un socio funcionaron.

## Volver de v1.0 a v0.6

Primero intenta lo de la sección «Si salió 1 después de levantar». Si hay que volver a v0.6:

1. **Camino seguro, siempre válido:** saca un volcado de la base tal como está y restaura el respaldo
   pre-deploy (`respaldo-y-restauracion.md`). Todo lo creado en v1.0 se pierde: cuentas del portal,
   marcas enviadas por los socios y sus descartes, suscripciones push, avisos de récord y firmas del bus de
   los respaldos. Es una decisión irreversible y la toma una persona.
2. **Camino alterno, solo si la base no tiene nada propio de v1.0.** El `downgrade` se niega a seguir, y
   no cambia nada, si encuentra alguna de estas cosas:
   - una cuenta de socio del portal (`0046`);
   - una marca enviada por el portal (`0047`) o una marca descartada (`0048`);
   - una regla o un aviso de canal push o de récord (`0051` y `0052`). Aparecen si en v1.0 se corrió
     `seed-notifications` o se creó una regla push;
   - una llave `kem`, una DEK envuelta con ML-KEM-768 o un trabajo `rewrap_dek` (`0054`, `0056` y
     `0057`). En producción no existen: `rewrap-keys` y `CRYPTO_WRAP_ALG=ML-KEM-768` solo se usan en bases
     de prueba.

   Todas las migraciones bajan en una sola transacción. Si una de ellas se niega, la base queda entera
   en `0059`.

   Con la imagen de v1.0 todavía puesta, para el api y el worker, baja el esquema y despliega la etiqueta
   anterior:

   ```
   DC="docker compose --env-file .env --env-file .env.ops -f infra/compose.yml"
   $DC stop api worker
   $DC run --rm migrate alembic downgrade 0044_body_metrics_time_checks
   bash infra/deploy.sh --ref v0.6.0 --expect-sha <sha de v0.6.0> --kek-file /ruta/kek.age --i-know-unsigned-ref
   ```

   Si el servidor usa OpenBao, suma `-f infra/compose.openbao.yml` a `DC`.

   El `downgrade` borra las suscripciones push y las preferencias de canal push sin preguntar: un socio
   tendría que volver a activar los avisos si se sube otra vez a v1.0. También borra la tabla de firmas del
   bus de los respaldos. Los manifiestos siguen firmados con minisign y v0.6 los verifica igual. La fila
   `backup.signature` de `crypto_keys` se queda, porque una llave nunca se borra. v0.6 no conoce esa clase,
   pero arranca con ella, y `GET /crypto/keys` y `GET /crypto/cbom` responden 200. El `.env` de v1.0 sirve
   sin cambios: v0.6 ignora `VAPID_*`, `CRYPTO_WRAP_ALG` y las cuotas del portal. Compose y `dbsetup`
   deben correr desde el árbol de v0.6.0, que es lo que hace `deploy.sh --ref v0.6.0`.

Probado el 2026-12-09 en el stack desechable `apex-smoke`, con OpenBao como proveedor y una base aparte:

1. Se instaló v0.6.0 (`migrate`, `dbsetup`, `seed` y `seed --demo`).
2. Se desplegó v1.0: `migrate` hasta `0059`, `dbsetup` e `init-keys --data-class backup.signature`.
3. El `downgrade` bajó de `0059` a `0044` con salida 0.
4. Con el árbol de v0.6.0 y su imagen, `api`, `worker` y `web` quedaron sanos. `/health` respondió con
   `migrations ok` y `crypto ok` y la versión de v0.6.0.
5. El login del admin funcionó, y el `reveal` del documento de un socio devolvió el mismo valor en las tres
   etapas (se comparó su sha256, nunca el valor).
6. Hubo 0 `Traceback` en el api y en el worker.
