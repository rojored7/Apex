# Web push: llaves VAPID y envío de avisos

Procedimiento de operación del canal `push` (Sprint 10, v1.0; US-194, US-195; S10-D1, S10-D6, S10-D38, M-6, M-7, M-8, L-3). Todos los comandos se corren desde la raíz del repositorio con `DC="docker compose --env-file .env -f infra/compose.yml -f infra/compose.dev.yml"` (en producción, sin el archivo `compose.dev.yml` y con `--env-file .env.ops`).

## 1. Qué hay

- **Suscripciones**: el socio acepta las notificaciones en su navegador (portal) y el navegador entrega un `endpoint` y dos llaves (`p256dh`, `auth`) que se guardan en `members.push_subscriptions`. El `endpoint` solo puede ser de un servicio push conocido (`fcm.googleapis.com`, `updates.push.services.mozilla.com`, `*.push.apple.com`, `*.notify.windows.com`); la ruta del `endpoint` ES el secreto de la suscripción.
- **Envío**: lo hace el worker (job `notify`, a las 07:00, y el tic del canal) con la biblioteca `pywebpush` (MPL-2.0, sin modificar). El contenido (`título`, `texto`, `url`) viaja cifrado al navegador, pero **se ve en la pantalla bloqueada**: por eso las variables de las plantillas nunca incluyen un dato cifrado ni una medida.
- **La `url` del push la pone el servidor**, de una lista fija (`/mi`, `/mi/progreso`, `/mi/avisos`); una plantilla no puede cambiarla.
- Un socio puede tener hasta 10 suscripciones vivas (varios aparatos). El aviso sale `sent` si **al menos una** la aceptó. Las que responden 404 o 410 se dan de baja (`gone`); si todas murieron el aviso queda `failed` con `invalid_recipient` y no se reintenta.
- El canal no descifra nada: funciona aunque el custodio de llaves esté sellado.

## 2. Variables

| Dónde | Variable | Qué es |
|---|---|---|
| `.env` (api, worker, tools) | `VAPID_PUBLIC_KEY` | Llave pública del servidor de aplicación; el api la entrega en `GET /me/push-public-key`. No es secreta. |
| `.env` | `VAPID_SUBJECT` | `mailto:` o `https://` de contacto (RFC 8292). |
| `.env.ops` (**solo worker y tools**) | `VAPID_PRIVATE_KEY` | Llave privada. **El api nunca la recibe** (M-7). |

Reglas: el api arranca con la pública sola o sin ninguna (con la pública vacía, `GET /me/push-public-key` responde 503 `push_unavailable`). El worker, con el canal encendido en Ajustes, exige las tres y no arranca si falta una (el error nombra la variable, nunca el valor). Con el canal apagado (por defecto) el worker arranca sin ellas.

## 3. Generar el par

```
$DC --profile tools run --rm -v "$PWD/salida:/salida" tools vapid-keys --out /salida/vapid.env
```

- La llave **privada** se escribe solo en `--out`, con `O_EXCL` (no sobrescribe), sin seguir enlaces y modo 600. **No sale por la terminal.** La salida estándar lleva únicamente `VAPID_PUBLIC_KEY=...`.
- Copie `VAPID_PRIVATE_KEY` a `.env.ops` y `VAPID_PUBLIC_KEY` y `VAPID_SUBJECT` a `.env`; después **borre el archivo** `vapid.env`. No lo envíe por correo ni lo pegue en un chat.
- Los agentes de desarrollo solo corren este comando en pruebas y en `apex-smoke`, con el archivo en una carpeta temporal que se borra al cerrar. Nunca se generan llaves reales en `apex-db-1` ni en el `.env` de desarrollo.

## 4. Encender el canal

1. Cargue las tres variables y reinicie: `$DC up -d --force-recreate api worker`.
2. En Ajustes > Canales, encienda `push` (`push.enabled`). El intervalo entre envíos (300 s por defecto, de 60 a 3.600) se cambia solo por consola: `$DC --profile tools run --rm tools push-interval --set 120 --as <correo>` (sin `--set` muestra el valor vigente); el worker lo aplica en menos de un minuto, sin reiniciar. El resumen de las 07:00 no cambia.
3. Cree las reglas con canal `push` (vencimiento o aviso de récord) o corra `seed-notifications`.
4. Compruebe con `$DC exec worker python -m app.worker.main --status notify`: el `details` del job suma `push_enviados`, `push_fallidos`, `push_omitidos` y `push_pendientes` cuando el canal tuvo algo, y `push_sin_credenciales = 1` si está encendido sin las `VAPID_*` (los avisos esperan, no se pierden).

`notify --send-only` también drena los avisos `push`.

## 5. Rotar las llaves VAPID

Cambiar el par invalida **todas** las suscripciones (el navegador las ata a la pública): los avisos empezarán a responder 403 (`auth`) hasta que cada socio vuelva a suscribirse. Hágalo solo si la privada se filtró: genere un par nuevo (§3), cárguelo y reinicie, y avise a los socios que reabran el portal. Las filas viejas se darán de baja solas al responder 404 o 410.

## 6. Seguridad y registros

- Cada envío usa una sesión HTTP sin redirecciones (`max_redirects = 0`) y sin leer el entorno (`trust_env = False`: ni proxies ni `.netrc`). Un 3xx se cuenta como `refused` y nunca se sigue.
- El anfitrión del `endpoint` se **vuelve a validar justo antes de cada envío**.
- Los registros de `urllib3`, `requests`, `pywebpush` y `py_vapid` quedan fijos en WARNING aunque `LOG_LEVEL` sea DEBUG, y el canal solo registra el **tipo** del error. Ningún registro, alerta ni resumen lleva un `endpoint`, una llave o el cuerpo de la respuesta.
- La baja `gone` queda en la auditoría de la suscripción sin `endpoint` ni llaves.

## 7. Migración `0052`

`0052_notifications_record_target` deja `membership_id` nulo en los avisos, agrega `record_id` (aviso de récord), reemplaza la restricción única por dos índices únicos parciales, exige exactamente uno de los dos destinos y admite `push` en el canal. **No se puede bajar** con avisos de récord o con canal `push` (se perderían): restaure el volcado previo a la migración en lugar de bajar (los avisos son auditados y no se borran a mano).

## 8. Aviso de récord nuevo (S10-D8)

`seed-notifications` crea la plantilla «Récord nuevo» y la regla activa del disparador `personal_record_set` (canal `push`, desfase 0). Cuando un récord queda vigente (por validar un resultado o por un alta manual del coach) se crea **un** aviso `push` en la misma transacción; el worker lo envía en su siguiente tic. La reposición del mejor anterior (tras anular o corregir un resultado) **no** avisa.

- El aviso nace `skipped` si `channels.push` está apagado (`canal_no_configurado`), si el socio no autorizó sus datos (`sin_consentimiento`), no tiene suscripción (`sin_suscripcion`) o apagó el canal (`canal_desactivado_socio`).
- Si el récord se invalida (corrección, anulación o error manual) antes del envío, el aviso `pending` o `failed` pasa a `skipped` con `record_invalidado`. Uno ya `sent` no se toca.
- Un fallo al crear el aviso nunca revierte el récord ni la validación: queda un registro con los ids y la alerta `notifications_record_skipped` (solo el tipo del error). Un fallo de un suscriptor de los eventos de récord deja la alerta `athletes_event_skipped`.
- El texto («85 kg», «11:42 RX») se arma al crear el aviso; el evento y el worker nunca ven el valor.
