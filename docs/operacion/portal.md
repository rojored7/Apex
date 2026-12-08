# Portal del socio: guía de operación

Esta guía es para quien opera APEX. Explica lo que el socio ve y hace en su portal (`/me/*`) y lo que
queda registrado cuando lo hace. Crece con cada slice del Sprint 10; hoy cubre las medidas.

## Medidas corporales del socio (`/me/metrics`)

### Qué ve el socio

- `GET /api/v1/me/metrics` devuelve sus medidas vigentes **en claro** (peso en gramos, estatura,
  grasa corporal y notas), de la más reciente a la más antigua. Las anuladas no salen.
- Cada medida trae `recorded_by_me`: verdadero si la registró él mismo, falso si la registró el
  personal. Nunca se muestra quién fue.
- **Las notas que escribió el personal sobre el socio también son suyas y las ve** (nota L-6 de la
  revisión de seguridad). La ayuda del panel de staff debe decirlo junto al campo de notas (pendiente del front): no escriba ahí nada
  que no pueda leer el propio socio.
- Hasta 50 medidas por página (por defecto 25).

### Qué puede registrar

- `POST /api/v1/me/metrics` con `measured_on`, `weight_g` (gramos enteros) y `notes` opcional.
  Estatura, grasa corporal u otro campo dan 422: eso lo registra el personal.
- Sin autorización de datos vigente responde 409 `consent_required`: recepción debe registrarla
  primero en la ficha.
- Una sola medida propia por día: la segunda del mismo `measured_on` responde 409
  `metric_exists_for_day`. Una medida del personal de ese día no cuenta, y una propia anulada
  tampoco. Para corregir una medida el socio pide al personal que la anule.
- El personal no tiene ese tope.

### Qué queda registrado

- Cada lectura deja **una** fila `reveal` en la auditoría (`athletes.body_metrics`, `record_id` =
  el socio, `after = {count, fields, ip}`), también con una página vacía (`count = 0`). Nunca
  lleva valores.
- Cada lectura con datos deja **una** fila `decrypt` en `crypto.crypto_ops` (clase
  `athlete.metric`, propósito `reveal`, `count` = campos descifrados), sin `record_id`.
- El alta deja las filas `encrypt` y la fila de auditoría de la medida, como las del personal.
- La historia del socio en el panel nombra los campos revelados, nunca los valores.

### Topes (por usuario)

| Cubeta | Ruta | Tope |
|---|---|---|
| `portal-reveal` | `GET /me/metrics` | 10 por minuto |
| `portal-reveal-day` | `GET /me/metrics` | 100 por día |
| `portal-write` | `POST /me/metrics` | 20 por minuto |
| `portal-write-day` | `POST /me/metrics` | 200 por día |

Variables: `USER_PORTAL_REVEAL_LIMIT_PER_MIN`, `USER_PORTAL_REVEAL_LIMIT_PER_DAY`,
`USER_PORTAL_WRITE_LIMIT_PER_MIN` y `USER_PORTAL_WRITE_LIMIT_PER_DAY`.

### Si falla

- 503 `crypto_unavailable` (con `Retry-After: 30`): el custodio de llaves está sellado o
  inalcanzable. No se descifra nada y no se audita nada; vea `docs/operacion/openbao.md`.
- 403: la ruta solo la abre el rol `member`; admin y coach no la usan.

## Avisos push: si el navegador cambia el endpoint (V7, TS-L3, S10-D106)

El service worker del portal no escucha `pushsubscriptionchange` y no usa `skipWaiting`. Si el
navegador rota el `endpoint` de la suscripción (por ejemplo, tras limpiar los datos del sitio o al
actualizarse el navegador), los avisos dejan de llegar a ese dispositivo hasta que el socio **vuelva
a activar las notificaciones** en el portal (Perfil, avisos del navegador). La suscripción vieja
se da de baja sola al responder 404 o 410 el servicio push (`push.md`).

