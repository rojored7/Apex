# Brechas entre el diseño del front y el plan del backend

Fecha del análisis: 20 de octubre de 2026.
Documentos comparados: `CLAUDE.md`, `docs/PLAN.md` (plan backend por versiones) y `docs/design/` (DESIGN.md, ROUTES.md, SCREENS-INDEX.md, 37 pantallas).

Este archivo es la lista de trabajo para alinear los tres documentos. Cada punto se cierra editando el documento que corresponda; cuando el backend exporte `docs/openapi.json` (US-021), `ROUTES.md` se reescribe a partir de ese contrato.

**Estado al 21 de octubre de 2026.** Las cinco decisiones de la sección 1 se aprobaron en el gate humano (`docs/ddd/GATE.md`) y quedaron registradas en `docs/ddd/DECISIONES.md`. Los puntos cerrados llevan una línea **Resuelto** con la decisión que los cierra; el detalle vive en `docs/ddd/02_domain_model.md` y `docs/ddd/05_service_design.md`.

## 1. Decisiones que bloquean (resolver antes de codificar)

### D1. Quién construye el front
- **Resuelto (gate del 21 de octubre de 2026):** opción (b). Claude Code construye el front en `web/` dentro de este flujo. El "Alcance" de `CLAUDE.md` se reescribió.
- `CLAUDE.md` (Alcance) dice que Claude Code no crea ni rediseña el front; en este repo solo se integra.
- La entrega de diseño (`_entregas/2026-10-20-diseno-handoff/README-handoff.md`) dice lo contrario: "Abre Claude Code en el repo y pídele: construye el layout del panel y la pantalla /socios siguiendo docs/design".
- Opciones: (a) el front lo construye otro flujo y aquí solo se integra en `web/`; (b) Claude Code también construye el front en este repo. Si es (b), hay que reescribir el párrafo de Alcance de `CLAUDE.md`.
- La sección "Front: diseño aprobado" ya se agregó a `CLAUDE.md` con redacción neutra ("quien construya el front"), así sirve en ambos casos.

### D2. Convención de paginación
- **Resuelto (gate del 21 de octubre de 2026):** `limit`/`offset`, máximo 200. `DESIGN.md` y `ROUTES.md` corregidos; `Pagination` calcula `offset = (página - 1) * limit`.
- `CLAUDE.md` regla de datos 6: `limit` y `offset`, máximo 200.
- `DESIGN.md` (regla 2 y "Qué NO hacer") y `ROUTES.md`: `page` y `page_size`.
- Recomendación: mantener `limit`/`offset` en el API (es la regla del archivo que manda) y cambiar las dos menciones en `DESIGN.md` y `ROUTES.md`. El componente Pagination calcula `offset = (página - 1) * limit`. Tamaños de página del diseño: 25, 50, 100.

### D3. Carpeta del front
- `CLAUDE.md`: `web/`. Entrega de diseño: `frontend/public/brand/`.
- Resuelto: `web/`. Ya aplicado en la sección nueva de `CLAUDE.md`. Los logos van a `web/public/brand/`.

### D4. Orden de construcción
- **Resuelto (gate del 21 de octubre de 2026):** el front sigue el orden de versiones del backend; `docs/ddd/09_sprint_plan/` fija qué pantallas entran en cada sprint.
- El front propone: login, socios, planes, membresías y pagos, inicio, clases y check-in, movimientos, WODs y resultados, atleta, avisos, sistema, TV, portal.
- El backend entrega: v0.1 socios, planes, membresías, pagos, auditoría, usuarios; v0.2 OpenBao, avisos, recibos y exportaciones (Sprint 5); v0.3 adjuntos y auditoría firmada; v0.4 clases; v0.5 WODs, resultados, TV; v0.6 atleta; v1.0 portal.
- Diferencia: el front pone clases antes que avisos; el backend al revés. Recomendación: el front sigue el orden de versiones del backend (ver sección 6). La pantalla Inicio se construye en v0.1 con los KPIs que existan y se completa en cada versión.

### D5. Contrato de "vender membresía"
- **Resuelto (gate del 21 de octubre de 2026):** un solo endpoint `POST /members/{id}/memberships` con `first_payment` opcional y `renew: true` para renovar (operación `sell`); el pago sigue inmutable y la activación ocurre por evento. No existe `POST /memberships/{id}/renew` (Q2).
- Front (`Membresia_Vender.html`, ROUTES): una sola llamada `POST /memberships` que crea la membresía y el primer pago.
- Backend (Tareas 6 y 7): `POST /members/{id}/memberships` crea la membresía; `POST /memberships/{id}/payments` registra el pago; la activación ocurre por el evento `PaymentRegistered` cuando los pagos cubren `agreed_price_cop`.
- Recomendación: mantener los dos endpoints del backend y agregar en el service de memberships una operación `sell(member_id, plan_id, first_payment)` que ejecute ambos en una transacción, expuesta como `POST /members/{id}/memberships` con `first_payment` opcional en el cuerpo. El front hace una llamada; el backend conserva pagos inmutables y el evento.

## 2. Pantallas que necesitan endpoints o módulos que el plan no tiene

### Módulo `settings` (pantalla `Config.html`)
- **Cierre Sprint 2:** implementado en S2-B1 (`0005_settings`, `settings.service`, rutas `gym`, `privacy` y `memberships`) y en S2-F5 (pestañas). Las demás secciones (`hours`, `payment_methods`, `channels`, `classes`, `tv`) siguen fuera y responden 404 `section_not_available` (S2-D15).
- **Resuelto (gate del 21 de octubre de 2026):** módulo `settings` en v0.1 (EP-05), secciones y rangos en Q11 y N-18; `channels` llega en v0.2 sin secretos (Q12).
- Front: `GET/PATCH /settings` por sección: gym, hours, payment_methods, channels, classes, memberships, tv, privacy.
- Plan: no existe ningún módulo de configuración.
- Impacto: el token de la TV (v0.5), los medios de pago configurables (v0.1), los canales de aviso (v0.2) y el horario del gimnasio dependen de esto.
- Propuesta: módulo `settings` en v0.1 con una tabla clave-valor por sección (JSON validado con Pydantic por sección), `__audited__ = True`, solo admin. Secciones nuevas se agregan en la versión que las necesita.

### API de llaves (pantalla `Llaves.html`)
- **Resuelto (gate del 21 de octubre de 2026):** router `core/crypto/router.py` en v0.3 (EP-18); `crypto_jobs` existe desde v0.1; CBOM adelantado a v0.3 (Q26), CycloneDX en v1.0.
- Front: `GET /crypto/keys`, `GET /crypto/ops?page`, `GET /crypto/jobs`, `POST /crypto/keys/:id/rotate {reason, confirm:"ROTAR"}`, `GET /crypto/cbom`.
- Plan: rotación y CBOM solo como comandos de `cli.py` (`rotate-key` en Tarea 2, `cbom` en v1.0). No hay router.
- Propuesta: router `core/crypto/router.py` solo admin, en v0.3 junto con OpenBao. La rotación por lotes de la Tarea 2 debe guardar su progreso en una tabla `crypto_jobs` para que `GET /crypto/jobs` tenga qué mostrar. CBOM se adelanta de v1.0 a v0.3 o la pantalla muestra el botón deshabilitado hasta entonces.

### Recuperación y activación de cuenta (pantalla `Login.html`, tarjetas 2 y 3; pantalla `Usuarios.html`)
- **Cierre Sprint 2:** API en S2-B4 (`forgot` sin escritura en v0.1, `reset`, `resend-link`) y S2-B5 (`revoke-sessions`); pantallas en S2-F4a y S2-F4b. El envío del correo sigue sin canal hasta US-131 (Sprint 5).
- **Resuelto (gate del 21 de octubre de 2026):** `auth.one_time_tokens`, `POST /auth/forgot`, `POST /auth/reset`, `POST /users/{id}/resend-link` (única ruta para el enlace, N-12) y `POST /users/{id}/revoke-sessions`, todo en v0.1; el correo llega en v0.2.
- Front: `POST /auth/forgot`, `POST /auth/reset` (sirve para "nueva contraseña" y "activar cuenta"), "reenviar enlace", "cerrar sesiones" por usuario.
- Plan (Tarea 3): login, refresh, logout, me, CRUD de usuarios. Nada de tokens de un solo uso ni de correo.
- Propuesta: tabla `auth.one_time_tokens` (hash, user_id, purpose: reset o activate, expires_at, used_at) y los dos endpoints en Tarea 3. El envío del enlace por correo necesita el `EmailChannel` de v0.2; en v0.1 el admin copia el enlace desde la pantalla de usuarios. "Cerrar sesiones" es revocar todos los refresh tokens del usuario: `POST /users/{id}/revoke-sessions`.

### Tablero de inicio (pantalla `Inicio.html`)
- **Cierre Sprint 2: parcial.** S2-F2 entrega `InicioPage` mínima con `// DESIGN-GAP:`. El tablero con `GET /dashboard` es US-108 del Sprint 4A (`SPRINT-04A.md`, S4A-B8), no del Sprint 3 como decía S2-D25.
- **Resuelto (gate del 21 de octubre de 2026):** módulo `dashboard` en v0.1 (EP-07); cada campo se llena en su versión y hasta entonces viene `null`; "últimos movimientos" sale de la auditoría (Q10).
- Front: `GET /dashboard` con socios al día, por vencer, vencidos, ingresos del mes, asistencia de la semana, sesiones de hoy, por avisar hoy, últimos movimientos.
- Plan: solo `GET /memberships/summary` (Tarea 6) y `GET /payments/report?month=` (Tarea 7).
- Propuesta: endpoint `GET /dashboard` en un módulo liviano `dashboard` que solo llame a los services de los otros módulos (regla de módulos 2). Cada campo se agrega en la versión que lo hace posible: membresías y pagos en v0.1, por avisar en v0.2, asistencia y sesiones en v0.4, WOD de hoy en v0.5. Hasta entonces el campo viene `null` y el front muestra la tarjeta vacía.

### Recibo en PDF (pantallas `Pagos.html`, `Portal_Pagos.html`)
- **Resuelto (gate del 21 de octubre de 2026):** v0.2 con `reportlab` (P4; corregido en S5, S5-D65: escritor propio `core/pdf.py`, sin `reportlab` ni `pillow`); cada descarga se audita como `download` (N-08).
- Front: `GET /payments/:id/receipt.pdf` y `GET /me/payments/:id/receipt.pdf`.
- Plan: no existe.
- Propuesta: v0.1 o v0.2. Necesita una librería de PDF con licencia permitida: `reportlab` (BSD) sirve; `fpdf2` es LGPL y está prohibida. Usa el logo `apex-logo-light-bg.png`. Cada descarga se audita.
  > Corregido en S5 (S5-D65): el recibo lo escribe `core/pdf.py` (propio, Courier, sin logo); no se usa `reportlab`; `pypdf` solo en desarrollo para las pruebas.

### Exportar listas (pantallas `Socios_Lista.html`, `Pagos.html`)
- **Resuelto (gate del 21 de octubre de 2026):** v0.2, CSV con `;` y BOM, solo admin, auditado con el filtro usado (Q15, N-29).
- Front: botón "Exportar".
- Plan: no existe.
- Propuesta: `GET /members/export` y `GET /payments/export` en CSV, solo admin, con auditoría obligatoria porque descifra datos personales en masa. Si no se quiere en v0.1, quitar el botón de la pantalla.

### Detalles menores de pagos (Tarea 7)
- **Resuelto (gate del 21 de octubre de 2026):** `GET /payments/{id}`, filtros `q`, `registered_by` y `voided`, `GET /payments/summary?month=` (ese nombre) y `GET /payments/methods` (US-056).
- Front pide `GET /payments/:id` (modal de detalle), filtro `registered_by`, filtro `status` (anulado o no) y búsqueda `q`. Agregar a la Tarea 7.
- Front usa `GET /payments/summary?month`; plan usa `GET /payments/report?month=`. Elegir un nombre.

### Auditoría (pantalla `Auditoria.html`)
- **Resuelto (gate del 21 de octubre de 2026):** `POST /audit/verify` y `GET /audit/verify/last`; cada verificación se persiste en `audit.verifications` (N-30).
- Front: `POST /audit/verify`. Plan (Tarea 8): solo `cli verify-audit`.
- Propuesta: exponer la misma función como endpoint admin; sobre tablas grandes correr en segundo plano y devolver el resultado de la última verificación.

### Avisos (v0.2)
- **Resuelto (gate del 21 de octubre de 2026):** ambos endpoints precisados en `docs/PLAN.md` v0.2 y en EP-14.
- Front pide `POST /notifications/:id/skip {reason}` y que `GET /notifications/:id/wa-link` marque el aviso como enviado. Precisar ambos en la descripción de v0.2.

### Resultados y portal (v0.5 y v1.0)
- **Movido a EP-25 (S8-D29 (4), 2026-11-14):** `POST /results/{id}/validate` ya no entra en v0.5: nada produce `pending` hasta el portal (EP-25) y no se podría ver ni probar antes. En v0.5 el coach registra y el resultado nace `validated` (N-42). **Resuelto (gate del 21 de octubre de 2026):** en el portal el socio edita teléfono, correo, contacto de emergencia, preferencias de canal y contraseña, nunca documento, nombres, sexo ni fecha de nacimiento (Q24).
- `POST /results/:id/validate` (coach valida lo que envió el socio): se construye en v1.0 (EP-25), junto con el envío del socio; v0.5 solo deja la columna y la restricción (S8-D35).
- Portal: `POST /me/password`, `PATCH /me` (definir qué campos puede editar el socio: teléfono, correo, contacto de emergencia; nunca documento), `PATCH /me/channels`, `GET /me/summary`. Precisar en v1.0.

## 3. Datos que el diseño muestra y el modelo no tiene

- **Resuelto:** `members.sex` entra en la migración de socios de v0.1. Detalle original: el leaderboard de `WOD_Detalle.html` filtra por sexo (v0.5). Agregar a la tabla desde la Tarea 4 para no hacer una migración con datos después. Valores: `f`, `m`, `x`, opcional.
- **Resuelto:** `data_consent_at` y `data_consent_version` desde v0.1, nulos para socios anteriores (Q16). Detalle original: foto del socio y autorización de tratamiento de datos (`Socio_Form.html`): los archivos van por `attachments` (v0.3). La autorización además necesita una bandera en `members` (`data_consent_at`, `data_consent_version`) para poder consultarla sin abrir el adjunto. La sección `privacy` de Config guarda la versión vigente del texto.
- **Resuelto:** `auth.users.member_id` nulo desde v0.1 y obligatorio con `role = member`. Detalle original: el portal (v1.0) filtra "lo mío" por el `member_id` del token, pero la tabla `users` de la Tarea 3 no tiene esa columna. Agregarla nula desde v0.1; obligatoria cuando `role = member`.
- **Resuelto:** enum fijo en v0.1 (S8), etiquetas desde Settings. Detalle original: el plan usa el enum fijo `cash | nequi | breb`; `Config.html` permite configurar medios. Decidir: enum fijo en código (más simple) o lista en `settings.payment_methods`. Recomendación: enum fijo en v0.1; si el gimnasio pide otro medio, se agrega con migración.
- **Resuelto:** `class_slots`. Detalle original: front `class-slots`, plan `schedule_templates`. Mismo concepto, unificar el nombre (recomendación: `class_slots`, es el que usa el diseño).
- **Resuelto:** `personal_records.kind` (`rm` con `movement_id`, `benchmark` con `benchmark_id`, N-46), un endpoint con filtro `kind`. Detalle original: front separa `/athletes/:id/rms` y `/athletes/:id/records`; plan solo tiene `personal_records` (manuales y derivados). Definir: un RM es un `personal_record` con `kind = rm` y `movement_id`; un récord de benchmark es `kind = benchmark` con `benchmark_id` (no `wod_id`, N-46). Un solo endpoint con filtro `kind`; v0.6 (S9-D8, S9-D27): `GET /athletes/{id}/records?kind=` más `GET /rms` para el vigente por movimiento.
- **Resuelto:** `plan` en v0.1 vía `status_for` (G-04); `last_attendance` en v0.4 con import perezoso (G-10). Detalle original: ROUTES pide `plan` y `last_attendance`; Tarea 4 solo tiene búsqueda y estado. `plan` se puede en v0.1 (consulta vía service de memberships); `last_attendance` solo desde v0.4.
- **Resuelto:** `membership_status` lo calcula `memberships.service.status_for` y se expone en la lista; chips con "Pendiente de pago" (Q3) y "Dados de baja" visibles para admin y coach (N-20). Detalle original: estados derivados de socio en los chips ("Al día", "Por vencer", "Vencidos", "Congelados", "Sin membresía", "Dados de baja"): el socio no tiene estado de membresía propio. Definir en el service de members cómo se calcula (última membresía no cancelada) y exponerlo como `membership_status` en la respuesta de la lista, sin join cruzado fuera del service.

## 4. Mismo concepto, nombre de ruta distinto

Para cada par, el contrato final lo fija el backend en `docs/openapi.json`; luego se corrige `ROUTES.md`.

- **Resuelto (gate del 21 de octubre de 2026):** el contrato quedó fijado en `docs/ddd/05_service_design.md`, sección 4, y `ROUTES.md` ya usa esos nombres: recursos anidados para crear, colecciones planas con filtros para listar, `/payments/summary?month=`, `ends_from` y `ends_to`, y renovar por el mismo endpoint de vender.

- Membresías de un socio: front `GET /members/:id/memberships`; plan `GET /memberships?member=`.
- Historial de un registro: front `GET /members/:id/audit`; plan `GET /audit?record=`.
- Registrar pago: front `POST /payments` (panel lateral que elige la membresía); plan `POST /memberships/{id}/payments`.
- Resumen de pagos: front `/payments/summary?month`; plan `/payments/report?month=`.
- Vencimientos: front `ends_from` y `ends_to`; plan "vence antes de".
- Renovar: front reutiliza vender con `?renovar=1` y `POST /memberships`; plan `POST /memberships/{id}/renew`.
- Asistencia por sesión: front `GET /class-sessions/:id/attendance`; plan solo describe la tabla.

Recomendación general: recursos anidados para crear (`POST /members/{id}/memberships`, `POST /memberships/{id}/payments`) y colecciones planas con filtros para listar (`GET /memberships?member=`, `GET /payments?member=`). Es lo que ya hace el plan; el front se adapta.

## 5. Permisos que el plan debe declarar

- **Resuelto (gate del 21 de octubre de 2026):** cada endpoint declara su rol en `docs/ddd/05_service_design.md`, sección 4. `DELETE /members/{id}`, `POST /memberships/{id}/cancel` y `POST /payments/{id}/void` son solo admin; congelar y revelar son admin y coach (Q6, Q7).

- `ROUTES.md` fija: coach vende membresías y registra pagos pero no anula; no da de baja socios; no ve Planes ni Sistema. Socio solo `/mi/*`.
- En el plan: Tarea 5 ya dice "solo admin" para planes. Tareas 4, 6 y 7 no dicen quién puede `DELETE /members/{id}`, `POST /memberships/{id}/cancel` ni `POST /payments/{id}/void`. Agregar `require_role("admin")` explícito en esos tres.
- Token de dispositivo de la TV: lo emite Configuración; depende del módulo `settings` (sección 2).

## 6. Trazabilidad: qué pantalla se puede construir en cada versión del backend

- v0.1: `Login` (solo la tarjeta de acceso), `Inicio` (KPIs de membresías y pagos; el resto vacío), `Socios_Lista`, `Socios_Movil`, `Socio_Ficha` (pestañas Membresías, Pagos, Historial), `Socio_Form` (sin foto ni adjuntos), `Planes`, `Membresias`, `Membresia_Vender`, `Pagos` (sin recibo PDF si se pospone), `Usuarios` (CRUD; sin reenviar enlace si no hay correo), `Auditoria`, `Config` (si se acepta el módulo `settings` en v0.1).
  - Estado al cierre del Sprint 3 (25 de octubre de 2026): construidas `/socios`, `/socios/:id` con sus pestañas Datos, Membresías y Pagos (rutas hijas), `/socios/:id/editar`, `/membresias`, `/membresias/vender` (con `?socio=` y `?renovar=1`), `/pagos` y el panel de registrar pago (`?pago=`). Pendientes de v0.1 que no son del Sprint 3: la pestaña Historial de la ficha (US-106, Sprint 4A, S4A-F2) y los KPIs de `Inicio` (US-108, Sprint 4A). Detalle en §10.
- v0.2: `PorAvisarHoy`, `Notif_Reglas`, `Notif_Historial`, tarjetas de recuperar y activar cuenta de `Login`, pestaña Avisos de la ficha.
- v0.3: `Llaves` (si se crea el router de crypto), foto y adjuntos en `Socio_Form` y `Socio_Ficha`.
- v0.4: `Sesiones`, `Horario`, `CheckIn`, pestaña Asistencia de la ficha, KPIs de asistencia en `Inicio`. Deuda de backend con dueño (S3-D92, PM2 de Fase 4 del Sprint 3): al agotarse las clases de una tiquetera, `classes` (US-160) recorta `end_date`; hasta entonces una tiquetera agotada con fin futuro bloquea la compra siguiente (`MembershipOverlap`). Brechas del Sprint 7 resueltas en §15 (franja con varios días, nombre, vigencia y coach opcional según `Horario.html`; siete banderas en el check-in).
- v0.5: `Movimientos`, `WOD_Lista`, `WOD_Form`, `WOD_Detalle`, `Resultados_Registro`, `TV`, pestaña Resultados de la ficha.
- v0.6: `Atleta_Perfil`, pestaña Atleta de la ficha.
- v1.0: `Portal_Inicio`, `Portal_Pagos`, `Portal_WODs`, `Portal_Progreso`, `Portal_Datos`, `Portal_Avisos`, validación de resultados enviados por socios.
- No se implementan (son referencia): `Mapa`, `P_Lista`, `P_Ficha`, `P_Formulario`.

## 7. Licencias que faltan en la lista de `CLAUDE.md`

- **Resuelto (gate del 21 de octubre de 2026):** `CLAUDE.md` acepta ahora ISC, OFL-1.1, 0BSD y PSF-2.0, y MPL-2.0 sin modificar también para `certifi` y `axe-core`; la CI corre `license-checker` en `web/` (US-004).

- Iconos Lucide: licencia ISC. Fuentes Michroma y Titillium Web: SIL Open Font License 1.1. Ninguna de las dos está en la lista permitida (MIT, BSD, Apache 2.0, PostgreSQL). Son permisivas; agregar ISC y OFL 1.1 a la lista para que la regla sea exacta.
- Dependencias del front que el diseño da por hechas: React Router, TanStack Query, React Hook Form, Zod, Vite, Tailwind o CSS modules. Todas MIT.
- `pip-licenses` solo revisa Python; el front necesita su propio chequeo (`license-checker` o similar) en CI.

## 8. Observaciones sobre los archivos de diseño

- 37 pantallas: 36 con versión clara y oscura, más `TV` solo en oscuro. Total 73 archivos HTML en `screens/`.
- Se corrigieron 4 enlaces que apuntaban a `TV.dark.html` (no existe) en `Config.dark.html`, `Inicio.dark.html`, `Mapa.dark.html` y `WOD_Detalle.dark.html`; ahora apuntan a `TV.html`. No queda ningún enlace ni imagen rota.
- Los HTML usan colores hex literales en su propio `<style>`: son wireframes de referencia, no código a copiar. En React solo se usan las variables de `tokens.css`.
- Las fuentes se cargan de Google Fonts; `DESIGN.md` ya indica el respaldo local en `public/fonts/` si el gimnasio no tiene internet estable.
- `prototipo.html` pesa 3,1 MB porque incrusta imágenes en base64. Es solo para revisar el diseño; no se incluye en `web/` ni en ninguna imagen Docker.
- `tokens.json` tiene `"fonts": []` vacío; las familias están en `families`. Es informativo, no afecta.
- Los textos de las pantallas contienen datos de ejemplo (nombres, cifras, "[NOMBRE DEL GIMNASIO]"). Ninguno es dato real.

## 9. Sprint 2: cierre de brechas y diferencias con el diseño

Estado al cierre del sprint (`docs/ddd/09_sprint_plan/SPRINT-02.md`, sección "Estado al cierre"). Las pantallas del Sprint 2 son Login (tarjeta de acceso), Inicio mínima, Usuarios, Configuración en pestañas, Socios (alta y lista) y Planes (alta y lista, S2-F7: checkpoint `e662449`, fusionado en `981836a`). `/planes` carga `PlansPage` (`load` en `routeTable.ts`) y es solo para admin en el front (S2-D26).

### Rutas y contratos

- **`/cambiar-clave`:** no tiene pantalla en `docs/design/`. La ruta del front exige sesión (`web/src/config/routeTable.ts`) y usa `ChangePasswordPage`, un formulario con la contraseña actual que llama a `POST /api/v1/auth/me/password`. No es el formulario de restablecer, que usa el enlace de un solo uso. Lo usa quien tiene `must_change_password` verdadero. `// DESIGN-GAP:` (S2-D18, S2-F2, S2-F4a).
- **`POST /api/v1/auth/me/password`:** ruta canónica en v0.1 (S2-D46). Responde 200 con `AccessTokenOut` y un access nuevo; revoca las demás sesiones (S2-B3).
- **Inicio (`/`):** `InicioPage` mínima hasta `GET /api/v1/dashboard` (S2-D25). Ver la nota de la sección anterior sobre el Sprint 4A.
- **Activación y restablecimiento:** responden 204 y no inician sesión. El botón dice "Guardar contraseña", no "Guardar y entrar" (S2-D18).
- **Login:** muestra "APEX" en lugar de "[NOMBRE DEL GIMNASIO]", porque `gym_name` solo llega con sesión (S2-D50).
- **Cerrar sesión:** `POST /api/v1/auth/logout` es público y se autentica por la cookie, no por el Bearer (S2-D35).

### Datos

- **Socio, consentimiento:** `data_consent` es booleano. El cliente no envía `data_consent_at`; el servidor fija la fecha con su reloj (M-4, S2-D16).
- **Socio, notas:** no existe `notes` (M-5). Foto, firma y documento firmado llegan con v0.3.
- **Socio, tipo de documento:** `document_type` (`CC`, `CE`, `TI`, `PA`; por defecto `CC`) en `0006_members`, sin cifrar (S2-D16).
- **Socio, nombre:** `first_name` y `last_name` en dos campos (S2-D16).
- **Usuario, nombre:** `auth.users` no tiene nombre; Usuarios muestra el correo (S2-D17). `display_name` no existe en el código. Ver la contradicción abierta más abajo.

### Pantallas

- **Configuración:** tres pestañas (Gimnasio, Privacidad, Membresías) con `?tab=`, en lugar de las ocho cajas con índice (S2-D15, S2-F5).
- **Usuarios:** las acciones del ciclo de vida van en cada fila (editar, bloquear, desbloquear, cerrar sesiones, reenviar enlace, dar de baja), no en un panel de `Usuarios.html` (S2-F4b).
- **Socios, búsqueda:** el término `q` vive en el estado local y nunca en la URL (S2-D41).
- **Socios, 409:** "Ver socio existente" enlaza a `/socios/{existing_id}`, que no tiene pantalla hasta S3-B9 y S3-F1 (S2-D34).

### Brechas que el sprint cerró

- `settings` (`Config.html`): cerrada en S2-B1 y S2-F5.
- Recuperación y activación de cuenta: cerrada en la API (S2-B4) y en el front (S2-F4a, S2-F4b). El correo sigue pendiente de US-131.
- Ruta de cambio de contraseña: cerrada (`POST /api/v1/auth/me/password`, S2-D46).
- `data_consent`, `notes` y `document_type`: cerradas en el contrato (S2-D16).
- Tablero de inicio: parcial (ver arriba).
- Planes (`Planes.html`): alta y lista cerradas en S2-B9 y S2-F7; edición y baja llegan con el Sprint 4A.

### DESIGN-GAP por pantalla

Cada fila es un `// DESIGN-GAP:` de `web/src/` (listado en `docs/scratch/sprint-02-front.md`). Donde el plan no fija sprint, se dice así.

| Pantalla o archivo | Brecha | Se resuelve en |
|---|---|---|
| Panel · `SideNav.tsx` | Cajón y modo plegado no dibujados | Sin sprint en el plan |
| Panel · `SideNav.module.css` | Velo sin token; usa `--black` al 45 % como `SidePanel` | Sin sprint en el plan |
| Panel · `nav.ts` | "Pantalla · Abrir pantalla TV" no entra; la TV se abre con token | Sprint 8 / EP-23 (US-175); cerrada en S8: no hay botón, la TV se abre con el enlace de un solo uso del token (S8-D32) |
| Portal · `PortalLayout.tsx` y `.module.css` | Contador de avisos; sin token de 600 px ni del alto del menú inferior | Sprint 10 / EP-25 |
| Tablet · `GymLayout.module.css`, `ZoneShells.tsx` | Sin token de texto ampliado; la salida de la tablet va a `/` | Sin sprint en el plan |
| Rutas · `routeTable.ts`, `routes.reference.ts`, `ChangePasswordPage` | `/cambiar-clave` sin pantalla en el diseño | Sin sprint; resuelto en código (S2-F2, S2-F4a) |
| Rutas · `NoPermissionPage.tsx`, `MessagePage.tsx` | El diseño no tiene pantallas de error ni de permiso | Sin sprint en el plan |
| Rutas · `PendingPage.tsx` | Estado intermedio para `/planes` | Cerrada: F7 dejó `/planes` en `load` y la revisión de Fase 4 (L1) retira `PendingPage.tsx` y la rama `pending` de `routeTable.ts` y `routes.tsx` |
| Inicio · `InicioPage.tsx` | Tablero de `Inicio.html` hasta `GET /dashboard` | Sprint 4A / US-108 |
| Kit · `StatusTag.module.css` | Relleno de peligro constante entre temas | Sin sprint en el plan |
| Kit · `Catalog.tsx` | Estados de cuenta de `StatusTag` | Resuelto en S2-F4a |
| Login · `LoginCard.tsx` | "[NOMBRE DEL GIMNASIO]" se muestra como "APEX" (S2-D50); avisos de cierre no confirmado y del 429 sin dibujar | Sin sprint en el plan |
| Configuración · `ConfigPage.tsx` | Pestañas en vez de ocho cajas (S2-D15) | Decisión tomada; las secciones `hours`, `payment_methods`, `channels`, `classes` y `tv` llegan con sus sprints |
| Configuración · `GymSettingsForm.tsx` | Sin cuadro de logo; "Zona horaria" como nota fija; NIT, ciudad y correo no están en `Config.html` | Logo: v0.3. Lo demás, sin sprint en el plan |
| Configuración · `PrivacySettingsForm.tsx` | Sección propia en lugar de la caja "TV · Datos personales" | Decisión tomada; sin sprint |
| Configuración · `MembershipsSettingsForm.tsx` | "Días de gracia", "Check-in vencido" y unidad de carga no están en el contrato de US-058; las clases llegan con US-154 | Clases: Sprint 7 / US-154. Lo demás, sin sprint en el plan |
| Usuarios · `UsersPage.tsx` | Sin columna de nombre (S2-D17); rol como texto; filtro "Equipo" | Nombre: Sprint 4A / US-110. Filtro "Equipo": sin sprint. La columna de acciones se resolvió en S2-F4b |
| Usuarios · `NewUserPanel.tsx` | Reutiliza el panel de edición sin nombre; muestra el enlace que la pantalla no dibuja | Sin sprint en el plan |
| Usuarios · `ChangePasswordPanel.tsx` | Sin pantalla "Mi cuenta" en el diseño | Sin sprint en el plan |
| Activación · `ResetPage.tsx` | "Guardar contraseña" en lugar de "Guardar y entrar" (S2-D18) | Decisión tomada |
| Recuperación · `ForgotPage.tsx` | Mensaje fijo de v0.1 (H-2) | Sprint 5 / US-131 (correo) |
| Usuarios · `UserRowActions.tsx`, `UsersPage.tsx` | Acciones en la fila en lugar del panel del diseño; `DESIGN.md` pide filas sin editar ni borrar | Decisión tomada (S2-F4b); sin sprint |
| Usuarios · `EditUserPanel.tsx` | Sin nombre (S2-D17); sin tabla de permisos por rol | Nombre: Sprint 4A / US-110. Tabla de permisos: sin sprint |
| Usuarios · `LinkModal.tsx` | La pantalla no dibuja dónde se ve el enlace reenviado | Sin sprint en el plan |
| Kit · `shared/ui/Modal.tsx` | `DESIGN.md` solo nombra `ConfirmModal` | Sin sprint en el plan |
| Socios · `MemberFormFields.tsx` | Sin foto, firma ni documento firmado; sin "Acceso al portal", unidad de cargas ni observaciones de salud; nombre en dos campos; sexo y teléfono opcionales | Foto, firma y autorización: Sprint 6 / US-148 y US-149. Acceso al portal: Sprint 10 / EP-25. Unidad de cargas: sin historia verificada (atleta, EP-24). Observaciones de salud: sin historia en el plan. Nombre y opcionales: S2-D16 y N-19 |
| Socios · `MemberFormPage.tsx` | Sin "Guardar y vender membresía"; tras guardar vuelve a la lista con aviso | Venta hecha en el Sprint 3 (S3-B1 backend, S3-F3 pantalla). "Guardar y vender membresía" sigue pendiente de diseño (§10.3); el aviso tras guardar es decisión tomada |
| Planes · `PlansPage.tsx` | Sin "Socios con él"; sin "Editar" en la fila; total sin partir en activos e inactivos; duración y clases en columnas propias; filtro "Estado" en vez de "Mostrar" (que ya nombra el tamaño de página) | "Socios con él": Sprint 4A / US-082 (corregido en S3-W0-1, D37: necesita `plans -> memberships`). "Editar": Sprint 4A. Lo demás, decisión tomada en S2-F7 |
| Planes · `PlanForm.tsx` | Sin descripción ni casilla "Activo": `PlanCreate` no los tiene; el panel solo crea | Edición y activación: Sprint 4A. Descripción: sin historia en el plan |
| Planes · `PlanDetailPanel.tsx` | `Planes.html` no dibuja un detalle de solo lectura | Edición: Sprint 4A. El detalle de solo lectura es decisión tomada en S2-F7 |
| Socios · `MembersListPage.tsx` | Sin teléfono, plan, vence, asistencia ni columna de acción; sin documento enmascarado (N-01); sin chips ni conteos por estado de membresía; sin filtros de plan y asistencia; sin "Exportar" | Membresía, plan, filtros, chips y conteos: Sprint 3 / US-071. Asistencia: Sprint 7 / EP-21. Exportar: Sprint 5 / EP-16. Documento enmascarado: N-01 (la lista no devuelve datos cifrados) |

### Contradicción abierta

- `docs/ddd/09_sprint_plan/SPRINT-01.md` (refinamientos de US-110) planea `display_name` en `0004`. El código no lo tiene, `0004_auth` tampoco, y S2-D17 lo deja para US-110 del Sprint 4A. No se cambió ninguno de los dos documentos; hay que decidir cuál manda.
- **Cerrada en S4A-W0-1 (S4A-D19).** Manda S4A-D19: `display_name` no entra en v0.1 (sin columna ni migración `0014`); en el Sprint 4A el nombre visible es la parte local del correo y "Sistema" para `SYSTEM_USER_ID`. Dueño de la columna real: v0.2, con EP-04. `SPRINT-01.md` queda como histórico y `SPRINT-04A.md` ya no cita US-041 como dueña.

## 10. Sprint 3: brechas con el diseño (cierre de V1)

Estado al 25 de octubre de 2026, después de los slices S3-F1 a S3-F7. Fuentes: `docs/scratch/sprint-03-front.md` (cuaderno del front), los `// DESIGN-GAP:` de `web/src/`, `docs/ddd/blueprints/sprint-03-plan.md` (D10, D14, D16, D17, D24, D37, D39) y `docs/ddd/DECISIONES.md` (Q3, N-20, N-23, N-26, N-27, N-28, S3-D41, S3-D46, S3-D50, S3-D51, S3-D57, S3-D65 y S3-D98).

Cada brecha dice qué pide el diseño, qué se construyó y por qué, y su estado. Los estados son:
- Aceptada para v0.1: lo construido es el comportamiento de v0.1.
- Pendiente de diseño: el diseño no fija la solución y el front usa una provisional.
- Depende de versión futura: el dato o la acción llega con el módulo dueño (versión o sprint indicado).
- Pendiente de código: la pantalla existe, pero el diseño o una historia piden algo que el código todavía no hace.

### 10.1 Socios: lista y vista móvil (S3-F2)

Pantallas `Socios_Lista.html` y `Socios_Movil.html`. Ruta `/socios`.

- Chip "Pendiente de pago" (Q3): el diseño no lo dibuja. Se muestra con el tono de "Por vencer" (borde y texto `--warning`). Aceptada para v0.1.
- Chips de estado: el celular usa los ocho del escritorio ("Todos" y siete estados) en una fila desplazable, no los cuatro de `Socios_Movil.html` ("Al día", "Por vencer", "Vencidos", "Inactivos"). La barra de filtros se apila. Aceptada para v0.1.
- Plegado "Filtros": no se construye. El plegado del portal llega con v1.0. Depende de versión futura (v1.0).
- Chip "Dados de baja": solo lo ven admin y coach (N-20), en lugar de un 404. Aceptada.
- Conteos de los chips: salen de `GET /memberships/summary` (D37, N-26). "Todos" cuenta los socios vivos y "Sin membresía" es el total menos la suma de los cinco estados, que nunca es negativo. Aceptada para v0.1.
- Paginación en celular: "Cargar más" acumula tarjetas (US-072, D39) en vez de "Anterior" y "Siguiente". La lista se corta en 20 páginas y muestra "Se muestran los primeros N socios". US-072 pide "Cargar más" hasta el total; el tope es una desviación que ya fijó D39, no la regla de la historia. Aceptada para v0.1.
- Botón "+ Nuevo": en celular es un botón flotante (blueprint F2); el diseño lo pone junto al título. Aceptada.
- Círculo de la foto en la tarjeta: llega con los adjuntos (v0.3). Depende de versión futura (v0.3).
- "12 clases · quedan 2" en la tarjeta: `GET /members` no trae las clases restantes. Depende de versión futura (clases, v0.4).
- Columnas de escritorio: el diseño pide teléfono, última asistencia y una columna "Acción" (Ver, Renovar, Vender). La lista no devuelve datos cifrados (N-01) y la asistencia llega con v0.4; las acciones están en la ficha y en Membresías. Teléfono: aceptada para v0.1 (N-01). Asistencia: depende de v0.4. Acción: aceptada.
- Documento enmascarado bajo el nombre: la lista no lo trae (N-01); se ve en la ficha. Aceptada para v0.1.
- Columna "Vence": fecha con año. No lleva "Vencido · 5 días" ni "reanuda 1 nov", porque la fila no trae días restantes ni fecha de reanudación. Aceptada para v0.1.
- Filtro por última asistencia: v0.4 (EP-21). Depende de versión futura.
- "Exportar": cerrada en S5-F4 (US-138, fila 13.4). Solo admin; confirma con el texto de datos personales y auditoría, envía los filtros vigentes (búsqueda, estado, estado de la membresía, plan, autorización y, desde S7-F5b, última asistencia; no el orden) a `GET /members/export` y descarga el CSV por `api.blob`. Queda debajo del encabezado, a la derecha, y no dentro de él: un botón con su propio modal no cabe en `PageHeader.actions`.
- Encabezado sin "· 269 con membresía": el número ya está en los chips. Aceptada.
- Nota de búsqueda por valor exacto: el diseño no la pone; va como ayuda corta bajo la lista. Aceptada.
- "Ordenar por: Vencimiento más próximo": `GET /members` solo ordena por apellido, nombre y fecha de alta (`members/service.py`, `_ORDEN`). Ordenar por fin de membresía cruza `members` con `memberships` dentro de la consulta de socios, algo que la regla 2 de `CLAUDE.md` no permite sin un puerto. Decisión S3-D98: no entra en v0.1.

### 10.2 Ficha del socio (S3-F1 y S3-F7)

Pantalla `Socio_Ficha.html`. Ruta `/socios/:id`.

- Foto y cuatro tarjetas de resumen (Membresía, Asistencia, Último WOD, Avisos): la foto llega con los adjuntos (v0.3). La tarjeta Membresía es la de la vigente, dentro de la pestaña Membresías. Las otras tres llegan con sus versiones (Avisos v0.2, Asistencia v0.4, Último WOD v0.5). Depende de versión futura.
- Acciones del encabezado: el diseño pone "Renovar" y "Registrar pago" arriba. Aquí van en las pestañas: Membresías (Renovar, Registrar saldo) y Pagos (Registrar pago). "Vender membresía" siempre lleva a la venta; si el socio ya tiene una vigente, el 409 de la venta ofrece "Renovar" (S3-D65). Aceptada para v0.1.
- Menú "Más": no existe. Traería WhatsApp (v0.2) y el enlace al portal (v1.0). "Dar de baja" va como botón del encabezado. El menú depende de versión futura; el botón, aceptada.
- Aviso "Sin autorización de datos registrada" (Q16): aparece cuando `data_consent_at` es nulo. El diseño no lo dibuja. Aceptada.
- Socio dado de baja: el diseño no dibuja el estado. La ficha muestra la etiqueta "Dado de baja" con la fecha y queda en solo lectura (editar responde 409 `member_deactivated`). "Mostrar" sigue disponible (N-20). Aceptada.
- "Reactivar": el diseño no tiene la acción. Solo la ve el admin; reemplaza a "Dar de baja" en el menú de un socio dado de baja (`POST /members/{id}/reactivate`, N-20). Si el documento ya lo usa otro socio vivo, el 409 `member_document_duplicated` enlaza a ese socio. Aceptada.
- Pestañas: Asistencia (v0.4), Resultados (v0.5), Atleta (v0.6), Avisos (v0.2) y Adjuntos (v0.3) se muestran deshabilitadas hasta su versión. Historial también se muestra deshabilitada, con la nota "Disponible en v0.1 · Sprint 4A": su pestaña es de US-106 (Sprint 4A, S4A-F2). Depende de versión futura.
- Pestañas Membresías y Pagos: existen como rutas hijas (S3-D65). Aceptada.

### 10.3 Pestaña Datos y edición del socio (S3-F1)

Pantallas `Socio_Ficha.html` (pestaña Datos) y `Socio_Form.html` en modo editar. Rutas `/socios/:id` (pestaña índice) y `/socios/:id/editar`.

- Contacto de emergencia: el diseño muestra nombre y parentesco en claro y enmascara solo el teléfono. El api cifra y enmascara el contacto completo ("Registrado"); `members.emergency_contact` es un campo cifrado en v0.1 (`CLAUDE.md`, reglas de datos). Aceptada para v0.1.
- Campos cifrados: "Mostrar" revela un dato con una llamada auditada (US-074) y el claro dura 60 s. El diseño no dibuja el botón ni la auditoría. Aceptada.
- Edición por rol: `Socio_Form.html` no distingue roles. El coach ve el documento y su tipo de solo lectura; si los envía, aunque sean iguales, el api responde 403 `forbidden_field`. El admin los edita. Aceptada (S3-D46).
- Campos sensibles al editar: el diseño no dice cómo se cambia un dato cifrado. Aquí van "Cambiar", "Quitar" y "Deshacer" sobre la máscara. Dejar el campo vacío no lo envía; `null` solo se envía con "Quitar". El documento no se quita. Aceptada.
- Autorización de datos: se puede marcar, nunca retirar (`data_consent: false` da 422). "Registrar autorización" aparece solo si falta. El diseño no lo dice. Aceptada (S3-D46).
- Sexo: suma "Sin indicar" (no se envía) y "Otro" (`x`), según §3. Aceptada.
- Sexo y teléfono: el diseño los marca con asterisco (obligatorios); el alta los deja opcionales, como fija N-19. Aceptada.
- Caja "Historial reciente" de la pestaña Datos: llega con la pestaña Historial (US-106, Sprint 4A). Depende de versión futura (Sprint 4A).
- Foto, firma, documento firmado y archivo: llegan con los adjuntos (v0.3, EP-19). Depende de versión futura.
- "Acceso al portal": v1.0. "Unidad para cargas": `DESIGN-GAP` (S9-D25 (3), fila 17.3: RM = 1RM en kg). "Observaciones de salud": no existen en el modelo (M-5). Depende de versión futura; las observaciones no tienen modelo.
- Guardar: el alta vuelve a la lista con aviso (decisión de S2-F6); la edición vuelve a la ficha con "Cambios guardados". El diseño pide "Guardar y vender membresía" y el front no lo ofrece; la venta se alcanza desde la ficha. Pendiente de diseño.
- Baja y reactivación: la confirmación usa `ConfirmModal` de DESIGN.md; el diseño no la dibuja. Aceptada.

### 10.4 Pestañas Membresías y Pagos de la ficha (S3-F7)

El diseño de la ficha solo enlaza a `Membresias.html` y `Pagos.html`; no dibuja el contenido de las pestañas.

- Pestaña Membresías: tarjetas de la vigente y de la futura, e historial con las columnas de `Membresias.html`, sin "Socio" y sin acciones por fila (las acciones van en las tarjetas). Aceptada.
- Tarjeta de la futura: el diseño solo dibuja la vigente. Pendiente de diseño (el front la muestra con el mismo formato).
- "Pendiente de pago" (Q3) en la tarjeta: tono "Por vencer" y su texto. Aceptada.
- Vigencia con año ("29 sept 2026 – 28 oct 2026", DESIGN.md regla 7). Aceptada.
- Pestaña Pagos: tabla de `Pagos.html` sin columna "Socio" (es la del socio) y con "Anular" en la fila en vez de "Ver". Aceptada.
- "Ocultar anulados" (`voided=false` en la URL): no dibujado. Pendiente de diseño.
- Fechas con año y hora en 12 h (DESIGN.md regla 7). Aceptada.
- "Registrar pago" oculto para un socio dado de baja. Aceptada (N-20).

### 10.5 Membresías (S3-F5, `/membresias`)

Pantalla `Membresias.html`.

- Chip "Pendiente de pago" (Q3): no dibujado; tono "Por vencer" y su texto. Aceptada.
- Conteos: el diseño los pone en los chips ("Activas 210"). Aquí van en cinco tarjetas "Socios por estado de su membresía", porque cuentan socios según la membresía que decide su estado (N-26) y no filas de la lista. Un chip con ese número no coincidiría con el listado al pulsarlo. Aceptada para v0.1.
- "Exportar": v0.2 (EP-16, US-139). Depende de versión futura. El comentario de `MembershipsPage.tsx` ya lo atribuye a EP-16 (Fase 4 del front).
- Chip "Historial completo": no se construye. Sin estado, la lista ya trae todas menos las anuladas (D18), y marcar todos los chips da el historial completo. Aceptada.
- Estado "Anulada" (`cancelled`): el diseño no define su estilo; el `StatusTag` usa el de "Congelado" (neutro). Pendiente de diseño.
- Fechas con año ("29 sept 2026"; el diseño escribe "29 sep"). Aceptada (DESIGN.md regla 7).
- Estado de la fila: la etiqueta común de `StatusTag` ("Por vencer"), no "Vence en 8 días". Aceptada.
- Pagada completa: "$ 120.000 · pagado" en lugar de la marca "✓" (el significado va en texto). Aceptada.
- Filtro de plan: el admin ve todos los planes y el coach solo los activos (S2-D26). Un plan inactivo que llega por la URL se muestra como "Plan elegido". Aceptada.
- Congelar: el modal del diseño tiene un campo "Motivo"; `FreezeIn` no lo recibe y la tabla no tiene columna (D14). Aceptada para v0.1. Si el gimnasio lo pide, es cambio de API y de tabla.
- Acciones por estado: "Registrar saldo" solo en estados que reciben pagos (N-28) y con saldo; "Congelar" solo para al día o por vencer (el api responde 409 `membership_not_freezable` en las demás). Aceptada (reglas del api).

### 10.6 Vender y renovar (S3-F3, `/membresias/vender`)

Pantalla `Membresia_Vender.html`. Rutas `/membresias/vender`, con `?socio=` y `?renovar=1`.

- Fin de vigencia: el diseño dibuja "29 oct – 27 nov" para un plan de 30 días. El fin es inclusivo (`inicio + duración`, N-23), así que el front dice "hasta el 28 nov 2026". Aceptada (D16, N-23).
- "Precio pactado": el diseño lo deja ajustar como descuento. `SellMembershipIn` no recibe precio y el servidor copia el del plan. Aceptada para v0.1 (D16). Si el gimnasio pide descuentos, cambia el contrato de venta.
- Referencia del primer pago: opcional en los tres medios (N-28, D17); el asterisco de Nequi y Bre-B del diseño se ignora. El patrón de comprobante aplica a todos (S3-D50). Aceptada.
- Fecha y hora del pago: el diseño pide solo la fecha. `paid_at` es un instante (N-27), así que se pide fecha y hora. Aceptada.
- "Recibo por correo si el socio tiene correo": no aparece; los recibos llegan con v0.2 (P4). Depende de versión futura (v0.2).
- Tarjeta del socio: el diseño muestra "vigente hasta … · la nueva empieza el …". Desde la Fase 4 del front, el resultado de la búsqueda y la tarjeta del socio elegido dicen plan, estado y fin ("Mensual · Por vencer · hasta el 2 nov 2026", `membership_end_date` de S3-B9b). El inicio de la nueva está en el paso "2 · Plan y fechas". Resuelto.
- Nombre del socio: si se llega sin el nombre en la navegación (un enlace directo o recargar), la tarjeta dice "Socio elegido" hasta que `GET /members/{id}` lo entrega (S3-F7). Resuelto.
- "Registra": el resumen muestra el correo de la sesión; el nombre de usuario llega con US-110 (Sprint 4A). Depende de versión futura (Sprint 4A).
- Botón: "Vender y cobrar" (con pago) o "Vender" (sin pago), en lugar de "Confirmar venta y pago" del diseño. Pendiente de diseño: el diseño debe adoptar el nombre.
- Sobrepago: el aviso "¿Registrar un pago mayor al precio?" es de la pantalla. El api responde 409 `payment_exceeds_balance`, y solo entonces viaja `confirm_overpayment: true` (S3-D41). Aceptada.
- Migas, "Cancelar" y estado tras vender: las migas enlazan "Membresías" a `/membresias`. "Cancelar" y el enlace de "Venta registrada" llevan a la ficha del socio si se llegó con `?socio=`, y a `/membresias` si no. La venta registrada se queda en la página para que se lea el resultado (S3-D103). Resuelto en la Fase 4 del front.

### 10.7 Registrar pago y anular (S3-F4, panel `?pago=`)

Pantalla `Pagos.html` (panel lateral). Se abre sobre cualquier pantalla con `?pago=<membresía>` o `?pago=nuevo&socio=<socio>` (S3-D65).

- Fecha y hora del pago: el diseño no la muestra. `paid_at` es un instante (N-27), así que se pide fecha y hora. Aceptada.
- Referencia opcional (el diseño la marca con asterisco): N-28 y D17. Aceptada.
- "Nueva venta…" en el selector: el front lo cambia por el enlace "Vender una membresía" cuando el socio no tiene membresías abiertas. Pendiente de diseño.
- Buscador de socio: aparece solo si la URL no fija ni socio ni membresía. Pendiente de diseño.
- Tras registrar: el panel muestra "Pago registrado" con "Registrar otro pago". El diseño no dibuja el estado posterior. Pendiente de diseño.
- Socio dado de baja o inactivo: el panel abierto con `?pago=<membresía>` lo ofrece. Cobrar una membresía ya vendida no depende del estado del socio (INFO de S3-B4, regla de negocio). El buscador del panel muestra al inactivo con la nota "Inactivo · …" y no muestra a los dados de baja (S3-D99, Fase 4 del front). Aceptada.
- Anular pago (`VoidPaymentModal`): motivo de 1 a 500 caracteres y aviso M-7; tras anular, "Pago anulado" con "Registrar pago nuevo" y la precarga. El diseño no dibuja la anulación en el panel. Aceptada (US-097, S3-D50).
- Medios de pago (Configuración, pestaña "Medios de pago"): el diseño trae casillas para habilitar cada medio, el número de Nequi, la llave de Bre-B y "Exigir referencia en Nequi y Bre-B". El contrato (D24) trae solo nombre y ayuda, y los tres medios están siempre habilitados; las filas son fijas. Aceptada para v0.1. Si el gimnasio pide esos datos, es una decisión nueva.
- Textos de fecha y saldo con el formato común: "25 sept–24 oct" (el diseño escribe "sep") y "saldo $ 60.000" (el diseño escribe "$60.000"). Aceptada (DESIGN.md regla 7).
- Límite retroactivo: el 422 `paid_at_too_retroactive` no trae el número de días y el coach no lee Configuración. Desde la Fase 4 del front el texto no da una cifra: "Como coach solo puedes registrar pagos de los días que permite el gimnasio…". El aviso de duplicado tampoco fija la ventana del api ("hace unos minutos"). Resuelto.

### 10.8 Pantalla de pagos (S3-F6, `/pagos`)

Pantalla `Pagos.html`.

- Primera columna: el socio (DESIGN.md: la primera columna enlaza a la ficha); el diseño pone la fecha primero. Aceptada.
- Estado del filtro: arranca en "Todos" (D37, para que un pago recién anulado siga visible); el diseño pone "Válidos" primero. Aceptada.
- Filtro "Retroactivos" y marca "Retroactivo": no dibujados (S3-D51, campo `backdated`). Pendiente de diseño.
- "Registró": muestra el correo parcial (S3-D57), no el nombre hasta US-110. Las opciones son "Yo" y las personas que aparecen en la página, porque el coach no tiene lista de usuarios. Depende de versión futura (US-110, Sprint 4A).
- Fecha con año y hora en 12 h ("20 oct 2026, 2:10 p. m."; el diseño escribe "20 oct 14:10"). Aceptada (DESIGN.md regla 7).
- Valor sin nota de "abono": la fila no trae el saldo de la membresía. Aceptada para v0.1.
- "Exportar": cerrada en S5-F4 (US-139, fila 13.4). Solo admin; el rango de "Fecha del pago" es obligatorio y de 12 meses como máximo (Zod antes de llamar; el modal lo explica). Envía búsqueda, medio, quién registró y estado. El filtro "Retroactivos" no existe en la exportación: con él activo el botón queda deshabilitado y lo explica. Queda debajo del resumen, a la derecha.
- Detalle del pago: sin "#4812" (los pagos tienen UUID, no consecutivo) y sin "Reenviar" ni "Imprimir". "Recibo" (S5-F4, US-137, fila 13.5) descarga el PDF desde el detalle y desde cada fila, para admin y coach. "Registró" muestra el correo parcial. Aceptada.
- Resumen del mes (`MonthSummary`): el diseño no dibuja el selector de mes ni la tarjeta "Anulados". El mes va en `?mes=AAAA-MM` (por defecto, el mes de Bogotá). El título lleva el año ("Octubre 2026 · total"). Con cinco tarjetas, "Anulados" baja a una segunda fila a 1440 px. Pendiente de diseño.

### 10.9 Resúmenes y KPIs del Sprint 3

- Chips de socios: conteos desde `GET /memberships/summary` (ver 10.1).
- Resumen de membresías: cinco tarjetas en vez de conteos en los chips (ver 10.5).
- Resumen mensual de pagos: total del mes, una tarjeta por medio y "Anulados" (ver 10.8).
- Inicio (`Inicio.html`): sigue en `InicioPage` mínima. Los KPIs llegan con `GET /dashboard` en US-108 (Sprint 4A, S4A-B8). Depende de versión futura (Sprint 4A).

### 10.10 Textos y avisos que el diseño no dibuja (transversal)

- Aviso bajo "Referencia" (registrar pago y primer pago de la venta) y "Motivo" (anular pago y anular membresía): "No escribas teléfonos, documentos ni datos de salud". Aceptada (S3-D50). Residual: la auditoría inmutable guarda el texto escrito; la supresión llega con US-119.
- Referencia con patrón de comprobante `^[A-Za-z0-9][A-Za-z0-9 ._/#-]{0,63}$` (S3-D50). Aceptada.
- Confirmaciones de sobrepago y de duplicado: el diseño las muestra como aviso del front. Desde el Sprint 3 las exige el servidor: 409 `payment_exceeds_balance` y 409 `payment_possible_duplicate` (pago igual no anulado en los últimos 120 s), S3-D41. El front muestra `ConfirmModal` y reenvía con `confirm_*`, que no se guardan. Aceptada.

### 10.11 Rutas y contratos de Sprint 3

- `GET /api/v1/payments/methods` responde `{ items }`, no un arreglo (S3-C7). Aceptada.
- Pestañas Membresías y Pagos de la ficha como rutas hijas con contexto (S3-D65, E3, E14). Aceptada.
- Panel de registrar pago con `?pago=` sobre cualquier pantalla del panel (S3-D65). Aceptada.
- Ficha con un `id` sin forma de UUID: muestra "Socio no encontrado" sin pedir nada. Aceptada.

### 10.12 Cierre de filas de la sección 9 (Sprint 3)

- Socios, 409 "Ver socio existente": cerrado en S3-F1; la ficha existe en `/socios/:id`.
- Socios, lista: membresía, plan, filtros, chips y conteos (US-071): cerrados en S3-F2. Asistencia (v0.4) y Exportar (v0.2) siguen pendientes.
- Socios, venta: la venta existe en `/membresias/vender` (S3-F3). "Guardar y vender membresía" en el alta sigue sin hacerse (ver 10.3).
- Membresías y pagos de la ficha: cerrados en S3-F7.
- "Socios con él" (`Planes.html`): no entra en el Sprint 3 (necesita la arista `plans -> memberships`). Lo cierra US-082 (Sprint 4A).

### 10.13 Pendientes de código (no de diseño)

Los cuatro puntos que V1 dejó aquí se cerraron en la Fase 4 del front (`docs/ddd/DECISIONES.md`, "Fase 4 · Sprint 3 · Front"). No queda ninguno abierto.

- `MemberStep.tsx`: pinta la fecha de fin del socio en el resultado y en la tarjeta (ver 10.6). Resuelto.
- `SellPage.tsx`: las migas, "Cancelar" y la salida tras vender (ver 10.6 y S3-D103). Resuelto.
- Comentarios con atribución errónea: `MembersListPage.tsx`, `MembershipsPage.tsx` y `PaymentsPage.tsx` ya atribuyen "Exportar" a EP-16 (US-139, v0.2). Resuelto.
- Texto de `paid_at_too_retroactive` (ver 10.7): sin cifra fija. Resuelto.

### 10.14 Decisiones de V1

- S3-D98: el orden "Vencimiento más próximo" de la lista de socios no entra en v0.1 (ver 10.1 y `docs/ddd/DECISIONES.md`).
- S3-D99 (Fase 4 del front): el buscador del panel de pagos ofrece al socio inactivo, marcado (ver 10.7).
- S3-D103 (Fase 4 del front): a dónde lleva la venta al salir (ver 10.6).
- **Revisión de diseño previa al Sprint 4A: cerrada en S4A-W0-1 (S4A-D36).** S3-D98 (orden "Vencimiento más próximo") queda fuera de v0.1 con dueño "backlog v0.2, junto a EP-16". Los "Pendiente de diseño" de esta sección 10 conservan su estado, sin cambio de código, hasta que `docs/design/` los resuelva. Las brechas nuevas del Sprint 4A están en la sección 11, cada una con su slice.

## 11. Sprint 4A: brechas con el diseño

Estado al 28 de octubre de 2026, al abrir el Sprint 4A (S4A-W0-1). Actualizado en V1 (29 de octubre de 2026): filas de F1 a F4 (11.1 a 11.3 y 11.5) y el inventario de las marcas `DESIGN-GAP` de `web/src` (11.6). Fuentes: `docs/ddd/blueprints/sprint-04a-blueprint.md` (S4A-D17, S4A-D19, S4A-D25, S4A-D28, S4A-D29, S4A-D31 a S4A-D36), `docs/ddd/blueprints/sprint-04a-plan.md` y `docs/ddd/DECISIONES.md`, sección "Sprint 4A". Mismos estados que la sección 10. Cada brecha lleva `// DESIGN-GAP:` en el código del slice que la toca; el slice la confirma o la ajusta aquí.

### 11.1 Auditoría (`Auditoria.html`, `/sistema/auditoria`; S4A-F1, US-102 a US-104)

- "Qué cambió" como resumen en la fila: la fila muestra acción, tabla y registro; el resumen de campos solo está en el detalle (`changes` de `GET /audit/:seq`). Aceptada para v0.1. Slice S4A-F1.
- Búsqueda por nombre de socio: el filtro es `subject_member_id` (desde la ficha) y `q` busca en la parte local del correo del usuario; no hay búsqueda por nombre del socio porque el nombre no está en la cadena. Aceptada para v0.1. Slice S4A-F1.
- "Descifrar dato" o "Mostrar" en el detalle: no se ofrece. El servidor sustituye todo valor cifrado por el marcador `{"encrypted": true, "key_id", "alg"}` y el front pinta "Cifrado" con el `key_id` (US-103, S4A-D17, S4A-D52). Aceptada para v0.1. Slice S4A-B4 y S4A-F1.
- "Exportar rango": depende de versión futura (v0.2, EP-16). Slice S4A-F1 deja el `// DESIGN-GAP:`.
- Última firma nocturna ML-DSA: depende de versión futura (v0.3, EP-17 y `sign-audit`). Slice S4A-F1.
- Entidades "Resultado", "Llave" y "Configuración" en el filtro de entidad: el filtro `table` ofrece las tablas auditadas que existen en v0.1 con su nombre `esquema.tabla`; Resultado llega en v0.5 y Llave con EP-18. Depende de versión futura. Slice S4A-F1.
- Columna con valores enmascarados en la lista: la lista no trae valores (solo metadatos); los valores están en el detalle, nunca en claro. Aceptada para v0.1. Slice S4A-F1.
- Selector de usuario por nombre: `GET /users?limit=200` más "Sistema (worker)" = `SYSTEM_USER_ID`, enviado como `user_id`; los nombres son la parte local del correo (S4A-D19). Aceptada para v0.1. Slice S4A-F1.

- Columna "Ver" con "Detalle": el enlace de la primera columna abre el detalle, como pide DESIGN.md; no se repite como columna aparte. Aceptada para v0.1. Slice S4A-F1 (`AuditPage.tsx`).
- Total saturado: el api cuenta hasta 100.001 (S4A-D106) y el encabezado dice "Más de 100.000 entradas". Aceptada para v0.1. Slice S4A-F1.

### 11.2 Inicio (`Inicio.html`, `/`; S4A-F3, US-108 a US-110)

- "Sistema marcó 3 membresías como vencidas": los últimos movimientos excluyen al usuario del sistema (`exclude_user_ids=(SYSTEM_USER_ID,)`, Q10 y US-110): el job de vencimientos y el seed no tapan lo de recepción. Aceptada para v0.1 (gana US-110). Slice S4A-B8 y S4A-F3.
- Saludo "Hola, Ana": el saludo usa la parte local del correo; `display_name` llega en v0.2 con EP-04 (S4A-D19). Depende de versión futura. Slice S4A-F3.
- "Hoy en el box" (sesiones de hoy), "Asistencia de la semana" y "WOD de hoy": `sessions_today`, `attendance_week` y `wod_today` vienen en `null` y la tarjeta dice "Disponible en v0.x" (v0.4 y v0.5). Depende de versión futura. Slice S4A-F3.
- "Por avisar hoy": `notifications_today` y `members_without_consent` en `null` hasta v0.2 (EP-14). Depende de versión futura. Slice S4A-F3.
- Línea de pendientes de pago: el diseño no la dibuja; `members_pending_payment` se muestra con el chip "Pendiente de pago" (Q3, S4A-D29). Aceptada para v0.1. Slice S4A-F3.
- Backend confirmado en el Verde de S4A-B8: `GET /dashboard` trae los cinco conteos de `memberships.service.summary`, `income_month_cop` de `payments.service.summary` (solo admin; `null` para el coach, que tampoco ve montos en las frases: S4A-D118; el KPI de ingresos dice "Solo administración"), `last_movements` sin el sistema (máximo 10, frases de S4A-D28 sin correos ni valores) y los cinco futuros presentes y en `null` (`tests/dashboard/test_service.py`, `test_last_movements.py`, `test_router.py`). Las filas de esta sección se confirman en pantalla con el slice S4A-F3.

- "Vencen en 7 días" se llama "Por vencer": los días salen de Configuración (`expiring_days`) y el chip de /socios usa ese nombre. Las notas "3 vencen hoy", "12 hace más de 15 días" y "vs sept" no tienen dato en `GET /dashboard` (v0.1); quedan sin nota. Aceptada para v0.1; las notas, backlog. Slice S4A-F3.
- "Registrar pago" y "Check-in" del encabezado: el encabezado no lleva botón de pago (el pago se registra desde /pagos o desde la ficha con `?pago=`); Check-in llega con clases (v0.4). Aceptada para v0.1; Check-in, v0.4; "Registrar pago" en el encabezado, backlog. Slice S4A-F3.
- Ingresos del coach: el KPI dice "Solo administración" y no lleva cifra (S4A-D118: el coach no ve finanzas). Aceptada para v0.1. Slice S4A-F3.
- Enlace del KPI de ingresos: `/pagos?from=AAAA-MM-DD&to=AAAA-MM-DD` con días civiles, no un instante UTC (S4A-D121; desviación del plan). Slice S4A-F3.

### 11.3 Planes (`Planes.html`, `/planes`; S4A-F4, US-080 a US-082)

- "Descripción" y "Días para usarlas": el modelo de plan no tiene esas columnas y ninguna historia de v0.1 las crea. Pendiente de diseño (sin dueño de código hasta que el diseño decida si entran al modelo). Slice S4A-F4 deja el `// DESIGN-GAP:`.
- Casilla "Activo" en la edición: activar y desactivar son acciones aparte (`POST /plans/:id/activate` y `/deactivate`); el PATCH rechaza `is_active` con 422 (US-080, US-081). Aceptada para v0.1. Slice S4A-B7 y S4A-F4; backend confirmado en el Verde de S4A-B7 (`tests/plans/test_router_update.py`, `test_router_set_active.py`).
- "Socios con él": entra en el Sprint 4A por `active_members_count` de `GET /plans` (S4A-D25); cierra la fila de 10.12. Slice S4A-B7 y S4A-F4; backend confirmado en el Verde de S4A-B7 (`GET /plans` y `GET /plans/{id}` con una consulta de conteo por página).
- Total partido en activos e inactivos: se muestra "N activos · M inactivos". Slice S4A-F4.

- Detalle de solo lectura (`?plan=`): Planes.html no lo dibuja (el nombre abre "Editar plan"). Se conserva para el enlace del 409 del alta y para quien no puede editar. Aceptada para v0.1. Slice S4A-F4.
- Acciones en la fila como botones con aspecto de enlace, no menú (S4A-D23, S4A-D24, S4A-D124); activar va sin confirmación y desactivar y dar de baja, con `ConfirmModal`. Aceptada para v0.1. Slice S4A-F4.
- "Duración" y "Clases" en columnas propias: Planes.html las junta ("12 clases · 60 días para usarlas"). Aceptada para v0.1. Slice S4A-F4.
- Total con dos lecturas `GET /plans?limit=1&active=…` (`usePlanCount`, S4A-D124; `usePlans` no se puede apagar sin `plans.manage`). Aceptada para v0.1. Slice S4A-F4.

### 11.4 Rutas y contratos del Sprint 4A

- `ROUTES.md` decía "Activar/desactivar: PATCH `active`": corregido en S4A-W0-1 a `POST /plans/:id/activate` y `/deactivate`, más `DELETE /plans/:id`.
- `ROUTES.md` decía `GET /audit?from&to&user&entity&action&q`: corregido en S4A-W0-1 a los nombres reales (`user_id`, `table`, `record_id`, `subject_member_id`, `action`, `q`, `limit`, `offset`) y al detalle `GET /audit/:seq`.
- `GET /audit`, `GET /audit/:seq`, `GET /members/:id/audit` y `GET /dashboard` responden 429 (cubeta `staff-read`, S4A-D45); `POST /audit/verify` usa las cubetas `audit-verify` (S4A-D47). El front muestra el 429 con el mensaje común.

### 11.5 Socios y ficha (S4A-F2 y marcas heredadas de Sprint 2 y 3)

- Pestaña Historial: `Socio_Ficha.html` no la dibuja abierta (su enlace va a `Auditoria.html`, la pantalla del admin). Se usa `HistoryAside` a todo el ancho, sin filtros ni búsqueda por usuario (el api acepta `q`; la pantalla no la ofrece todavía). Aceptada para v0.1; el diseño de la pestaña abierta, Sprint 4B (pantalla de ficha); los filtros, backlog. Slice S4A-F2 (S4A-D32, S4A-D123).
- Caja "Historial reciente" de Datos: el diseño muestra "antes → después" enmascarado ("Cambió teléfono · 310 ••• 221"); el api no manda valores (S4A-D20), solo la frase. Aceptada para v0.1. Slice S4A-F2.
- Frase de vencimientos: "Sistema marcó la membresía como vencida o por vencer" (el recálculo de S4A-B2 también pasa a "por vencer"; el historial no trae el valor nuevo). Aceptada para v0.1. Slices S4A-B2 y S4A-F2.
- Las marcas de socios de Sprint 2 y 3 (`MemberCardList`, `MemberDataTab`, `MemberEditFields`, `MemberFormFields`, `MemberStatusChips`, `MemberDetailPage`, `DeactivateMemberModal`, `MemberFormPage`, `MembersListPage`) siguen con su fila en la sección 10 (10.1 a 10.4) y en el inventario de 11.6.

### 11.6 Inventario de las marcas `DESIGN-GAP` de `web/src` (cierre de V1)

Cierre de V1 (29 de octubre de 2026). `grep -rn "DESIGN-GAP" web/src/features web/src/shared` sin los `.test.` da **58 marcas** en **45 archivos**. Cada marca tiene una fila. La columna de dueño dice "—" cuando la brecha se acepta para v0.1 sin dueño de versión.

| # | Archivo (línea) | Pantalla | Qué pide el diseño y qué se hizo | Decisión / motivo | Slice | Dueño |
|---|---|---|---|---|---|---|
| 1 | `features/system/auditFilters.ts` (36) | Auditoría | Entidades Resultado y Llave en el filtro. Se ofrecen las nueve tablas auditadas hoy (`AUDITABLE_TABLES`). | El api solo audita esas tablas (S4A-D106) | F1 | Resultado: v0.5; Llave: v0.2 (EP-18) |
| 2 | `features/system/components/AuditDetailPanel.tsx` (8-9) | Auditoría | "Descifrar dato" y "Mostrar" por cada cifrado. Solo se pinta "Cifrado" con la llave. | US-103 lo prohíbe en la auditoría; S4A-D52, S4A-D17 | F1 | — |
| 3 | `AuditDetailPanel.tsx` (10-11) | Auditoría | IP de origen y "hash ok · hash anterior ok" por fila. No se muestran. | `AuditDetail` no trae la IP; la integridad se comprueba con "Verificar ahora" (US-104) | F1 | IP: backlog |
| 4 | `AuditDetailPanel.tsx` (12-13) | Auditoría | Valores enmascarados (310•••221). No hay: los cifrados nunca salen de la auditoría. | S4A-D52 | F1 | — |
| 5 | `features/system/components/AuditFilters.tsx` (4-6) | Auditoría | Búsqueda por "Nombre del socio o id del registro". Hay filtro `subject_member_id` desde la ficha y `q` por correo del usuario. | El nombre no está en la cadena (RN-13; S4A-D16) | F1 | — |
| 6 | `AuditFilters.tsx` (7) | Auditoría | Selector de usuario con `GET /users?limit=200` más "Sistema (worker)". Más de 200 cuentas no aparecen en el selector. | `GET /users` no pagina en un select | F1 | backlog (buscador de usuarios) |
| 7 | `features/system/components/EditUserPanel.tsx` (10-12) | Usuarios | Panel con nombre, tabla de permisos por rol y acciones dentro del panel. Las acciones van en la fila y la tabla de permisos no se dibuja. | Nombre: S2-D17 y S4A-D19 (parte local del correo); acciones en la fila: S2-F4b | S2-F4b | Nombre: v0.2 (EP-04); permisos: backlog |
| 8 | `features/system/components/GymSettingsForm.tsx` (4-7) | Configuración · Gimnasio | Cuadro de logo, "Zona horaria" como campo, NIT, ciudad y correo. El logo no entra; la zona es una nota fija (America/Bogota); NIT, ciudad y correo están en el contrato y no en Config.html. | Logo: adjuntos (v0.3); BRECHAS §9 | S2-F5 | Logo: v0.3; resto: backlog |
| 9 | `features/system/components/LinkModal.tsx` (11-13) | Usuarios | "Enviar enlace de nueva contraseña" dentro del panel; el diseño no dibuja dónde se ve el enlace. Es un diálogo propio con el mismo campo y "Copiar". | Decisión de S2-F4b | S2-F4b | — |
| 10 | `features/system/components/MembershipsSettingsForm.tsx` (3-6) | Configuración · Membresías | "Días de gracia", "Check-in vencido" y unidad de carga. Quedan los cuatro parámetros de membresías del contrato. | No están en el contrato de US-058 (BRECHAS §9) | S2-F5 | Check-in y clases: v0.4 (US-154); días de gracia: backlog |
| 11 | `features/system/components/NewUserPanel.tsx` (9-11) | Usuarios | Alta con el panel de edición sin nombre y sin acciones. Tras crear, muestra el enlace, que la pantalla no dibuja. | S2-D17 (nombre) y S2-F4b (acciones) | S2-F4b | Nombre: v0.2 |
| 12 | `features/system/components/PaymentMethodsForm.tsx` (8-10) | Configuración · Medios de pago | Casilla para habilitar cada medio, número de Nequi, llave Bre-B y "Exigir referencia". No se muestran. | El contrato (D24) trae solo `label` y `hint`, con los tres medios siempre habilitados (BRECHAS §10.7) | S3-F4 | backlog |
| 13 | `features/system/components/PrivacySettingsForm.tsx` (9-11) | Configuración · Privacidad | Caja "TV · Datos personales" con textarea de dos líneas. Sección propia con los cuatro campos del contrato. | Decisión tomada (blueprint F5; BRECHAS §9) | S2-F5 | — |
| 14 | `features/system/components/UserRowActions.tsx` (5-6) | Usuarios | DESIGN.md pide filas sin editar ni borrar; Usuarios.html solo tiene "Editar". Las acciones del ciclo de vida van en la fila. | Decisión de S2-F4b (BRECHAS §9) | S2-F4b | — |
| 15 | `features/system/components/VerifyChainButton.tsx` (8-9) | Auditoría | "Última firma nocturna: hoy 02:00 (ML-DSA)". Se muestra la última verificación de la cadena. | La firma llega con `sign-audit` (EP-17) | F1 | v0.3 |
| 16 | `features/system/pages/AuditPage.tsx` (9-10) | Auditoría | Columna "Qué cambió (anterior → nuevo)" en la lista. Los cambios salen solo en el detalle. | La lista no trae antes ni después (RN-13; S4A-D16) | F1 | — |
| 17 | `AuditPage.tsx` (11) | Auditoría | "Exportar rango". No hay botón. | Exportación: EP-16 (US-139) | F1 | v0.2 |
| 18 | `AuditPage.tsx` (12-13) | Auditoría | Columna "Ver" con "Detalle". El enlace de la primera columna abre el detalle, sin dos enlaces por fila. | Decisión de F1 (DESIGN.md: la primera columna enlaza) | F1 | — |
| 19 | `AuditPage.tsx` (14) | Auditoría | Total de entradas. El encabezado dice "Más de 100.000 entradas" cuando el api satura el conteo. | El api satura `total` en 100.001 (S4A-D106) | F1 | — |
| 20 | `features/system/pages/ConfigPage.tsx` (10-13) | Configuración | Ocho secciones apiladas con índice lateral. Pestañas (`?tab=`); solo las secciones con contrato; medios de pago desde S3-F4. | Decisión de S2-D15 | S2-F5 | Canales: v0.2; clases: v0.4; TV: v0.5; horario: backlog |
| 21 | `features/system/pages/UsersPage.tsx` (15-20) | Usuarios | Columna "Usuario" con nombre; rol como píldora; filtro "Equipo (admin y coach)"; orden; acciones en el panel. Hoy el correo hace de nombre, el rol va como texto, no hay filtro Equipo (`role` es un valor), el orden es el del api y las acciones van en la fila. | S2-D17, S4A-D19, S2-F4b | S2-F4b | Nombre: v0.2 (EP-04); filtro Equipo: backlog |
| 22 | `features/dashboard/components/FutureKpis.tsx` (4-5) | Inicio | "Hoy en el box" (clases de hoy con cupos y Check-in). `sessions_today` viene `null` y la tarjeta dice "Disponible en v0.x". | S4A-D29 | F3 | cerrada en S7-F6: `ClassesKpis` lista las sesiones de hoy con hora, coach, ocupación y Check-in; el WOD sigue en v0.5 |
| 23 | `FutureKpis.tsx` (6-7) | Inicio | "Asistencia de la semana" (gráfico, promedio, socios distintos). `attendance_week` viene `null`. | S4A-D29 | F3 | S7-F6: tarjeta con `count` y las marcadas; gráfico, promedio y socios distintos siguen como DESIGN-GAP (backlog EP-21) |
| 24 | `FutureKpis.tsx` (8) | Inicio | "WOD de hoy" (nombre, Ver y Registrar resultados). `wod_today` viene `null`. | S4A-D29 | F3 | v0.5 |
| 25 | `FutureKpis.tsx` (9-10) | Inicio | "Por avisar hoy" (vencen hoy, en 3 días, vencidos, retención, pendientes de WhatsApp). `notifications_today` y `members_without_consent` vienen `null`. | S4A-D29; EP-14 | F3 | v0.2 |
| 26 | `features/dashboard/components/KpiGrid.tsx` (9-11) | Inicio | "Vencen en 7 días" con las notas "3 vencen hoy", "12 hace más de 15 días" y "vs sept". La tarjeta se llama "Por vencer" (días de `expiring_days`); las notas no tienen dato en `GET /dashboard`. | Nombre: el chip de /socios; notas sin dato en v0.1 (S4A-D29) | F3 | Notas: backlog |
| 27 | `KpiGrid.tsx` (12-13) | Inicio | Línea de pendientes de pago. El diseño no la dibuja; `members_pending_payment` enlaza al chip "Pendiente de pago". | Q3; S4A-D29 | F3 | — |
| 28 | `features/dashboard/components/LastMovements.tsx` (7-8) | Inicio | "Sistema marcó 3 membresías como vencidas" no aparece en "Últimos movimientos". | El api excluye al usuario del sistema (Q10; US-110, que gana) | B8 y F3 | — |
| 29 | `features/dashboard/pages/InicioPage.tsx` (6-7) | Inicio | Saludo "Hola, Ana". El saludo usa la parte local del correo ("Hola, ana"). | `display_name` llega en v0.2 con EP-04 (S4A-D19, S4A-D108) | F3 | v0.2 (EP-04) |
| 30 | `InicioPage.tsx` (8-9) | Inicio | "Registrar pago" y "Check-in" en el encabezado. El encabezado no tiene botón de pago (se registra desde /pagos o desde la ficha con `?pago=`); Check-in no existe aún. | S3-D65 (panel `?pago=`) | F3 | Check-in: cerrada en S7-F6 (lleva a la próxima clase de hoy; se oculta si no queda ninguna); "Registrar pago" en el encabezado: backlog |
| 31 | `features/plans/components/PlanDetailPanel.tsx` (7-8) | Planes | Planes.html no tiene detalle de solo lectura: el nombre abre "Editar plan". El detalle `?plan=` se conserva para el 409 del alta y para quien no puede editar. | Decisión de S2-F7 y de S4A-F4 | F4 | — |
| 32 | `features/plans/components/PlanForm.tsx` (19-23) | Planes | "Descripción (la ve el socio en su portal)"; casilla "Activo (se puede vender)"; "Días para usarlas" opcional. Sin descripción; activar y desactivar son POST propios; "Días para usarlas" es obligatorio. | `PlanCreate` y `PlanPatch` no tienen descripción (S4A-D25); S4A-D23; `duration_days` es obligatorio en el api | F4 | Descripción: backlog; resto: — |
| 33 | `features/plans/components/PlanRowActions.tsx` (8-11) | Planes | Planes.html solo dibuja "Editar" en la fila y la casilla "Activo" en el panel. Activar, desactivar y dar de baja van como botones con aspecto de enlace en la fila. | Activar y desactivar son POST y dar de baja es DELETE (S4A-D23, S4A-D24, S4A-D124) | F4 | — |
| 34 | `features/plans/pages/PlansPage.tsx` (21-27) | Planes | Planes.html junta duración y clases ("12 clases · 60 días para usarlas"); también trae descripción, casilla Activo y filtro "Mostrar". Duración y clases van en columnas propias; sin descripción; el filtro se llama "Estado" (Mostrar es el tamaño de página). | S4A-D25; blueprint F7 | F4 | Descripción: backlog; resto: — |
| 35 | `features/members/components/DeactivateMemberModal.tsx` (10-11) | Socio (ficha) | "Dar de baja" en el menú "Más"; el diseño no dibuja la confirmación ni "Reactivar". Es un botón con `ConfirmModal`. | BRECHAS §10.2 (S3-B10) | S3-F1 | — |
| 36 | `features/members/components/MemberCardList.tsx` (11-15) | Socios (móvil) | Socios_Movil.html pagina con "Anterior" y "Siguiente", pone "+ Nuevo" junto al título, dibuja foto y "12 clases · quedan 2". Se usa "Cargar más", botón "+ Nuevo" flotante, sin foto ni clases restantes. | US-072 y D39 (BRECHAS §10.1) | S3-F2 | Foto: v0.3; clases restantes: v0.4 |
| 37 | `features/members/components/MemberDataTab.tsx` (10-14) | Socio (ficha, Datos) | Nombre y parentesco del contacto en claro; "Unidad preferida", "Observaciones de salud" y caja "Adjuntos". El contacto va cifrado y enmascarado; no hay unidad ni observaciones (no están en el modelo); no hay caja de adjuntos. | Campos cifrados de CLAUDE.md; M-5 | S3-F1 | Unidad: v0.6; adjuntos: v0.3; observaciones de salud: backlog |
| 38 | `MemberDataTab.tsx` (19-20) | Socio (ficha, Datos) | Caja de cambios con "antes → después" enmascarado. La caja "Historial reciente" lleva solo la frase, sin valores. | S4A-D20 | F2 | — |
| 39 | `features/members/components/MemberEditFields.tsx` (10-13) | Socio (edición) | Modo editar sin distinguir roles; el diseño no dice cómo se cambia un dato cifrado; secciones de foto, firma, portal, cargas y salud. Se usan "Cambiar", "Quitar" y "Deshacer" sobre la máscara. | BRECHAS §10.3 | S3-F1 | Foto y firma: v0.3; portal: v1.0; cargas: v0.6; salud: backlog |
| 40 | `features/members/components/MemberFormFields.tsx` (5-9) | Socio (alta) | Foto, firma, documento firmado, acceso al portal, unidad de cargas y observaciones de salud. No están en `MemberCreate`. | BRECHAS §9 (Socios · `MemberFormFields.tsx`) | S2-F6 | Foto, firma y documento: v0.3; portal: v1.0; cargas: v0.6; salud: backlog |
| 41 | `features/members/components/MemberHistoryTab.tsx` (11-13) | Socio (ficha, Historial) | `Socio_Ficha.html` no dibuja la pestaña Historial abierta. Se usa `HistoryAside` a todo el ancho, sin filtros ni búsqueda por usuario. | S4A-D32, S4A-D123; sección 11.5 | F2 | Filtros: backlog; diseño de la pestaña: Sprint 4B |
| 42 | `features/members/components/MemberStatusChips.tsx` (9-13) | Socios | "Pendiente de pago" no está en Socios_Lista.html (va con el tono de "Por vencer"). El móvil del diseño trae cuatro chips y "Filtros ▾"; aquí, los ocho chips del escritorio en una fila desplazable. | Q3; BRECHAS §10.1 | S3-F2 | Plegado "Filtros ▾": v1.0 |
| 43 | `features/members/pages/MemberDetailPage.tsx` (17-24) | Socio (ficha) | Foto y cuatro tarjetas de resumen; "Renovar" y "Registrar pago" en el encabezado; menú "Más"; aviso de sin autorización (Q16); "Dado de baja" con "Reactivar". Aquí la tarjeta de Membresía es la de la pestaña; "Renovar" y "Registrar pago" van en las pestañas; "Dar de baja" es un botón. | BRECHAS §10.2 y §10.4 (S3-F1 y S3-F7) | S3-F7 | Foto: v0.3; Asistencia: cerrada en S7-F5 (pestaña `/socios/:id/asistencia`); Último WOD: v0.5; Avisos: v0.2; menú "Más" (WhatsApp): v0.2; portal: v1.0 |
| 44 | `features/members/pages/MemberFormPage.tsx` (11-15) | Socio (alta) | "Guardar y vender membresía". Tras guardar, el alta vuelve a la lista con aviso. | Decisión de S2-F6; BRECHAS §10.3 | S2-F6 | Pendiente de diseño (§10.3) |
| 45 | `features/members/pages/MembersListPage.tsx` (17-21) | Socios (lista) | Columnas de teléfono, última asistencia y "Acción"; documento enmascarado; "Vencido · 5 días", "reanuda 1 nov" y "12 clases · quedan 2". La lista no trae datos cifrados; la asistencia llega con v0.4; "Vence" muestra la fecha con año. | N-01; BRECHAS §10.1 | S3-F2 | Asistencia: cerrada en S7-F5 (columna «Última asistencia», filtro y «12 clases · quedan 2»); teléfono y «Acción» siguen abiertos |
| 46 | `features/members/schemas.ts` (72) | Socios | "Pendiente de pago" no está en Socios_Lista.html. Su etiqueta usa el tono de "Por vencer". | Q3 | S3-F2 | — |
| 47 | `shared/ui/Button.module.css` (80) | Kit | Variante `ghost` no definida en DESIGN.md. | Sin decisión de diseño | — | backlog (definir en DESIGN.md) |
| 48 | `shared/ui/ConfirmModal.module.css` (1) | Kit | tokens.css no define un color de velo para modales. Se usa `--black` al 45 %. | Sin token de velo | — | backlog (token de velo en el diseño) |
| 49 | `shared/ui/Chips.tsx` (3-4) | Kit | "Pendiente de pago" no está dibujado. Se usa el tono de "Por vencer" (borde y texto `--warning`). | Q3; DESIGN.md | S3-F2 | — |
| 50 | `shared/ui/FilterBar.tsx` (3-4) | Kit | Plegado "Filtros ▾" del portal. No se construye aquí. | Llega con el portal | — | v1.0 |
| 51 | `shared/ui/MessagePage.tsx` (4-5) | Kit | El diseño no tiene páginas de error ni de permiso. Se usa una caja como la tarjeta de Login.html. | BRECHAS §9 (Rutas · `NoPermissionPage`, `MessagePage`) | S2-F2 | — |
| 52 | `shared/ui/Modal.module.css` (2-3) | Kit | Velo de modal sin token. Se usa `--black` al 45 %. | Sin token | — | backlog (token de velo) |
| 53 | `shared/ui/Modal.tsx` (7) | Kit | DESIGN.md solo nombra `ConfirmModal`; `Modal` es su hermano para contenido. | BRECHAS §9 (Kit · `Modal.tsx`) | — | backlog (añadirlo a DESIGN.md) |
| 54 | `shared/ui/SideNav.module.css` (102-103) | Kit | Cajón de celular con overlay sin token de velo. Se usa `--black` al 45 %, como SidePanel. | Sin token | — | backlog (token de velo) |
| 55 | `shared/ui/SideNav.tsx` (8-9) | Kit | El diseño no dibuja el cajón en celular ni el modo plegado a iconos de tablet (768 a 1023 px). Se siguen las pautas de US-061 (T3 y T5). | BRECHAS §9 (Panel · `SideNav.tsx`) | S2-F2 | backlog |
| 56 | `shared/ui/SidePanel.module.css` (1-2) | Kit | Sin token de velo ni de ancho del panel. Se usan `--black` al 45 % y dos veces `--sidebar` (464 px). | Sin token | — | backlog (tokens) |
| 57 | `shared/ui/StatusTag.module.css` (34-35) | Kit | Los .dark.html pintan el peligro con el rojo claro y texto blanco; tokens.css no tiene un relleno de peligro que no cambie con el tema. | BRECHAS §9 (Kit · `StatusTag.module.css`) | S2-F4a | backlog (token de peligro por tema) |
| 58 | `shared/ui/StatusTag.module.css` (44) | Kit | Estilo de "Cancelado" no definido. Se usa el de "Congelado". | Sin estilo en DESIGN.md | — | backlog |

Cobertura: las 58 marcas tienen fila. Las marcas de `features/members` y `features/system` que ya tienen fila en la sección 9 o 10 se citan por su archivo en la columna de decisión; la fila de esta tabla es la que cuenta para V1.

## 12. Sprint 4B: brechas con el diseño

El Sprint 4B no agrega pantallas nuevas: continuidad operativa (respaldo, restauración, rotación de llave, despliegue) y release v0.1.0. Las filas de S4B-F1 (deuda de front con dueño: `Tabs` de la ficha a 1440 px y contraste de "automático (aviso)", sección 11.5; regla de lint del `sessionStorage` de `RouteError.tsx`) cierran aquí lo abierto en 11.5 y 11.6. F1 no agrega ningún `// DESIGN-GAP:` nuevo.

| # | Archivo | Brecha | Slice | Estado |
|---|---------|--------|-------|--------|
| 12.1 | `web/src/shared/ui/Tabs.tsx`, `Tabs.module.css` | La barra de nueve pestañas de la ficha recortaba "Adjuntos" a 1440 px con Historial activa (terminaba en x=1466,5; la barra en 1416,5). `DESIGN.md` no fija el ancho de la pestaña deshabilitada: la nota "Disponible en v0.x" se apila bajo el rótulo (mismo texto, `--text-caption`, `--space-1`), y si aun así no cabe (viewport menor) la activa se lleva a la vista con `scrollIntoView({ inline: "nearest", block: "nearest" })`. No es un faltante del diseño: no lleva `// DESIGN-GAP:`. | S4B-F1 | cerrada (preview claro y oscuro; stack en F1.6) |
| 12.2 | `web/src/shared/ui/HistoryAside.module.css` | Contraste de la etiqueta "automático (aviso)": `axe` (`color-contrast`) la deja en `passes` en claro y oscuro sobre una entrada `reveal` simulada. Verificado, sin cambio de CSS. La ruta real sigue sin producirla en v0.1 (`CONTACT_CALLERS` vacío). | S4B-F1 | verificada, sin cambio |
| 12.3 | `web/src/shared/lib/audit-labels.ts` | `table_name` sin etiqueta (`members.import_runs`, `crypto.crypto_keys`) se muestra crudo en Auditoría y en el historial; fijado con pruebas, sin etiqueta nueva. | S4B-F1 | cerrada (comportamiento ya existente) |
| 12.4 | `web/tests/lint/restricted-config.ts` | `sessionStorage` solo en `src/pages/RouteError.tsx` (S4B-D51): regla `no-restricted-globals` y `no-restricted-properties` (`window`/`globalThis`/`self`) en toda `src/`, lista blanca de un archivo exacto y `*.test.*` fuera. Se aplica con `npm test` (`lintSourceTree`: gates `slice-gate` y `run-gates` y job `web` de CI), no con `npm run lint`: `eslint.config.js` no importa `restricted-config.ts` y el hook `config-protection` impide editarlo (riesgo HIGH-1 aceptado; dueño: el usuario, anotado en DECISIONES). Cubre también el acceso calculado `window[k]`; un alias (`const w = window`) es un límite aceptado. | S4B-F1 | cerrada
| 12.5 | `web/tests/e2e/stack/home.spec.ts` | T8 de US-109 (KPI contra `GET /dashboard` y `psql`, Por vencer, grilla en menos de 10 s, `member` a `/mi`): escrita; las consultas de pendientes e ingresos se calibran contra el ensayo. | S4B-F1 / V4 | calibrada en V4 contra el ensayo (`cbbe6bc`: consulta de pendientes alineada con `GET /dashboard`, regex de `E2E_DB_CONTAINER` corregida); `member → /mi` omitido hasta el alta de usuarios `member` (S4B-D209, v1.0) |

## 13. Sprint 5: brechas con el diseño

El Sprint 5 (v0.2) construye en el front las pantallas de avisos, la pestaña Canales, el recibo, las exportaciones, las tarjetas de cuenta por correo y el aviso de custodio. Orden de los slices del front: F1, F2, F3, F5 y F4 (F4 tras el checkpoint de B12; S5-D84). Fuente de verdad: `docs/design/` y `ROUTES.md`.

| # | Archivo | Brecha | Slice | Estado |
|---|---------|--------|-------|--------|
| 13.1 | `docs/design/ROUTES.md` | `wa-link` aparecía como `GET`; es `POST /notifications/:id/wa-link` (efecto: marca `sent`, y devuelve el teléfono descifrado). El front usa `useMutation` con `gcTime: 0` y abre con `noopener,noreferrer` (S5-D59, M-9). | S5-W0-1 | corregida en `ROUTES.md` |
| 13.2 | Ficha del socio, pestaña "Avisos" | Hoy deshabilitada ("Disponible en v0.2"); se habilita con el bloque Canales (US-123) y el historial (US-130). | S5-F3 | cerrada |
| 13.3 | Inicio, tarjeta "Por avisar" y `FutureKpis` (fila 25) | KPI real `notifications_today` y `members_without_consent` calculado (US-132, S5-D80). | S5-F3 | cerrada |
| 13.4 | `Socios_Lista` y `Pagos`, botón "Exportar" (§10.1, §10.8) | CSV de socios y pagos con confirmación; descarga por `api.blob` y `downloadBlob` en `shared/lib`, sin `sessionStorage` ni `localStorage` (S5-D87, L-8). El botón de pagos se deshabilita con el filtro "Retroactivos" (la exportación no lo acepta). | S5-F4 | cerrada |
| 13.5 | Detalle de pago, botón de recibo (§10.8) | `ReceiptButton` descarga el PDF por `api.blob` (120 s de límite, el mismo que las exportaciones) desde el detalle y desde cada fila; admin y coach (`payments.receipt`). El recibo no lleva documento. | S5-F4 | cerrada |
| 13.6 | Recibo PDF, logo | El recibo PDF de `core/pdf.py` (S5-B11, escritor propio, Courier sin incrustar) sale sin logo (S5-D65): ni `reportlab` ni `pillow`; vector propio o una licencia aceptada para el logo. **Dueño: v0.3, titular.** | S5-B11 | aceptada con dueño; recibo sin logo entregado |
| 13.7 | `Config`, pestaña "Canales" (fila 20) | Interruptores de correo, WhatsApp y Telegram, con `credentials_present` calculado (US-122). | S5-F2 | cerrada en F2 (ver 13.22) |
| 13.8 | `ForgotPage` y tarjetas de recuperar y activar cuenta (fila 230) | Mensajes reales de "enlace enviado" y `email_sent` (US-131). | S5-F5 | cerrada en F5 (ver 13.25) |
| 13.9 | Aviso de custodio (OpenBao sellado) | El front muestra el estado `crypto: sealed` y el 503 `crypto_unavailable` con texto en español (US-136). | S5-F5 | cerrada en F5 (ver 13.26) |
| 13.10 | `Auditoría`, "Exportar rango" (fila 17) | Sin endpoint en este sprint: queda el `// DESIGN-GAP:` existente. | v0.3 | aceptada |
| 13.11 | `display_name` (filas 7, 11, 21, 29, EP-04) | No está en US-120 a US-139; la parte local del correo sigue como nombre. **Dueño: v0.3, titular** (S5-D83). | v0.3 | aceptada con dueño |
| 13.13 | `PorAvisarHoy`, "Regenerar lista" | No hay endpoint: el job `notify` genera la lista. El botón se ve deshabilitado con su explicación (`// DESIGN-GAP:` en `TodayPage.tsx`). | S5-F1 | aceptada |
| 13.14 | `PorAvisarHoy`, chip "Ya avisados", filas en gris y "Reenviar" | `GET /notifications/today` solo trae `pending` y `failed` (S5-D219); lo enviado se ve en el historial (F2). Sin el chip ni las filas grises. | S5-F1 | aceptada |
| 13.15 | `PorAvisarHoy`, chips "Vence hoy", "Vence en 3 días", "Vencidos", "Sin entrenar 10+ días" | Piden filtros que el api no tiene en v0.2. Los chips son de canal (`canal` en la URL) y filtran la página cargada; con más de una página solo "Todos" lleva conteo. | S5-F1 | aceptada |
| 13.16 | `PorAvisarHoy`, plan y teléfono enmascarado en la fila, etiquetas "push" | `NotificationOut` no trae plan ni teléfono (nunca viaja, M-9) y no hay push en v0.2: la fila muestra fecha, asunto, mensaje y etiqueta de canal y estado. Un aviso de correo no ofrece WhatsApp (el api responde 409 `wrong_channel`). | S5-F1 | aceptada |
| 13.17 | `SideNav`, entrada "Por avisar hoy" | El grupo "Hoy" exige `classes`, `wods` y `notifications` a la vez (Q25): hasta v0.4 no se ve y la pantalla se abre por URL o desde la tarjeta de Inicio (F3). Las entradas de Avisos (Reglas, Historial) abren desde S5-F2. | S5-F1 | abierta; las entradas de Avisos ya abren (S5-F2) |
| 13.18 | `Notif_Reglas`, eventos y canales de la regla | El diseño dibuja más eventos (quedan N clases, días sin entrenar, socio creado, pago registrado), días separados por coma y canales en orden de intento (push, correo, Telegram, WhatsApp). El contrato (`RuleCreate`) tiene dos eventos (`membership_expiring`, `membership_expired`), un desfase y un canal por regla (correo o WhatsApp manual): una regla de varios días son varias reglas (`// DESIGN-GAP:` en `RuleForm.tsx`). | S5-F2 | aceptada |
| 13.19 | `Notif_Reglas`, tercera pestaña "Historial de envíos" y "Pausada" como acción | El historial es otra pantalla (`/avisos/historial`) y va como enlace del encabezado; activar o pausar se hace al editar ("Regla activa"). | S5-F2 | aceptada |
| 13.20 | `Notif_Reglas`, editor de plantillas | El diseño propone un texto por canal, vista previa "con un socio real" y "Enviarme una prueba"; el contrato es un asunto y un mensaje por plantilla con las variables `{nombre}`, `{plan}`, `{vence}` y `{dias}`, y la vista previa usa datos de ejemplo del servidor (`POST /notification-templates/preview`, solo admin). Sin envío de prueba. | S5-F2 | aceptada |
| 13.21 | `Notif_Historial`, tarjetas de 30 días, "Exportar" y "Detalle del proveedor" | El api no tiene resumen ni exportación de avisos en v0.2 y el aviso guarda un `last_error` de un conjunto cerrado, no la respuesta del proveedor. Sin tarjetas ni botón; el detalle es el motivo en palabras. "Quién" dice "Equipo" o "sistema" (el aviso guarda el id de la cuenta, no su nombre). Filtro por socio por nombre (`q`). | S5-F2 | aceptada |
| 13.22 | `Config`, pestaña "Canales" (cierra 13.7) | `GET` y `PATCH /settings/channels` con `credentials_present` (S5-D204): insignia "Credenciales listas" o "Faltan credenciales en .env" por canal, sin pedir ni mostrar secretos. Sin "Probar envío" ni el nombre del proveedor (el api no los expone); suma el indicativo del país de WhatsApp. | S5-F2 | cerrada |
| 13.23 | `Socio_Ficha`, contenido de la pestaña "Avisos" y tarjeta "Push activo" | El diseño no dibuja el contenido de la pestaña (solo la enlaza a `Notif_Historial.html`) y la tarjeta de resumen habla de push, que no existe para el socio en v0.2. La pestaña (`/socios/:id/avisos`, hija de `notifications`) tiene dos interruptores (Correo, opt-in, y WhatsApp manual) con la nota "sin consentimiento no se avisa" y el historial del socio paginado, sin la columna "Socio". | S5-F3 | aceptada |
| 13.24 | `Inicio`, caja "Por avisar hoy" (desglose y "Abrir lista") | `GET /dashboard` solo manda el total (`notifications_today`): la tarjeta muestra el conteo con enlace a `/avisos/hoy` ("Nadie por avisar" en 0), que sí tiene el desglose. "Sin autorización" (antes "Sin consentimiento"; `members_without_consent`) es otra tarjeta de la sección "Avisos" y desde S6-F5 lleva a `/socios?consent=missing` (fila 14.5); ambas dejaron de decir "Disponible en v0.2". | S5-F3, S6-F5 | cerrada (S6-F5: texto y enlace de la segunda tarjeta; el desglose de la primera sigue aceptado) |
| 13.25 | `ForgotPage`, `NewUserPanel` y `LinkModal` (fila 230) | Cierra 13.8 y H-2: `/recuperar` dice siempre lo mismo (204, 429 tardío, 5xx, red) con el texto de Login.html; con `email_sent: true` Usuarios muestra «Enlace enviado por correo» y NO el token; con `false` o ausente, el enlace copiable de v0.1. | S5-F5 | cerrada |
| 13.26 | Aviso de custodio no disponible | Cierra 13.9: el 503 `crypto_unavailable` activa un aviso global discreto (`shared/ui/CustodyNotice`, `core/custody`) en el panel y el portal, con Retry-After (30 s por defecto), sin reintentos. `docs/design/` no lo dibuja: `// DESIGN-GAP:` en `CustodyNotice.tsx`. El estado `crypto` de `/health` no se consulta desde el front. | S5-F5 | cerrada con DESIGN-GAP |
| 13.12 | Licencias | Sin dependencias de ejecución nuevas; `pypdf` solo en desarrollo (BSD-3); la imagen de OpenBao (MPL-2.0 sin modificar), Mailpit (MIT, solo desarrollo), `python:3.12-alpine` (PSF-2.0, solo desarrollo) y `curl` (licencia curl, `apex-backup` desde B13) van en el bloque fijo de `NOTICE` (S5-D43, S5-D105). | S5-W0-1 | cerrada |

## 14. Sprint 6: brechas con el diseño

El Sprint 6 (v0.3) construye en el front el estado de la firma en Auditoría, la pantalla Llaves, la foto y la autorización de datos en `Socio_Form`, la pestaña Adjuntos y la tarjeta de socios sin autorización. Orden de los slices del front: F1, F3, F4, F5 y F2 (F2 tras el checkpoint de R1; S6-D70). Fuente de verdad: `docs/design/` y `docs/design/ROUTES.md`. Las diferencias de contrato se cerraron en T-DOC (S6-W0-1, `docs/ddd/DECISIONES.md`, «Contradicciones de contrato cerradas en T-DOC»).

Arrastradas del §13: la 13.26 queda cerrada en S6-B1 (el aviso de custodio ya existe; el estado del proveedor se lee en `GET /crypto/keys`, `summary.provider.state`, y la pantalla Llaves llega en F3); la 13.6 (logo del recibo), la 13.10 («Exportar rango» de Auditoría) y la 13.11 (`display_name`) siguen abiertas con su dueño.

| # | Archivo | Brecha | Slice | Estado |
|---|---------|--------|-------|--------|
| 14.1 | `docs/design/ROUTES.md`, filas de `/socios/nuevo` y `/socios/:id` | La subida no era multipart: `POST /members/:id/attachments?kind=photo\|consent\|other` con el archivo como cuerpo crudo (S6-D59, E1). Corregida en T-DOC. | S6-W0-1 | corregida en `ROUTES.md` |
| 14.2 | `Socio_Form.html`, foto del socio | La pantalla no dibuja un campo de foto. El front lo agrega con los componentes compartidos y un `// DESIGN-GAP:` (US-148). | S6-F4 | cerrada en S6-F4: `PhotoField` (arriba de «1 · Identificación», con la vista previa circular de la ficha, JPEG o PNG hasta 5 MB) con un `// DESIGN-GAP:` en `MemberFormFields.tsx`; valida tipo y tamaño en el cliente («La foto supera 5 MB») sin perder el formulario y la sube tras guardar (`api.upload`, `?kind=photo`); en la edición la foto nueva reemplaza a la vigente. Si la subida falla, el socio queda creado y se avisa «El socio quedó creado sin foto». |
| 14.3 | `Socio_Form.html`, autorización de datos | La casilla `data_consent` existe; la versión vigente de la política (solo lectura) y el archivo opcional de la autorización no están dibujados (US-149). La obligación solo nace con `consent_required_from` (S6-D46). | S6-F4 | cerrada en S6-F4: `ConsentSection` con la casilla existente, la fecha de aceptación «ahora en Bogotá» y la versión vigente (de `GET /settings/privacy`, o «versión no registrada»; para un coach, que no puede leerla, «Se registra la versión vigente al guardar»), las dos de solo lectura y sin viajar en el cuerpo; el archivo opcional del documento firmado (PDF, JPEG o PNG, 5 MB) se sube como `kind=consent` tras guardar. El 422 de `data_consent_at` se muestra bajo la casilla (US-149). |
| 14.4 | `Socio_Ficha.html`, pestaña Adjuntos | El diseño enlaza la pestaña y dibuja una caja «Adjuntos» dentro de Datos, pero no la tabla ni la descarga; la foto se muestra como `blob:` en memoria, sin fila de auditoría por vista (ADR-007, S6-D37). El coach solo ve fotos. | S6-F3 | cerrada en S6-F3: la pestaña `/socios/:id/adjuntos` (hija de `members`, sin `disabledUntil`) usa el patrón de tabla y paginación de Pagos con un `// DESIGN-GAP:` en `AttachmentsTab.tsx`; «Descargar» por `api.blob` y `a[download]` (L-2); en `consent` y `other` el coach ve «Solo administradores» (M-6, acción `attachments.download.restricted`); «Subir archivo» no está aquí, vive en el alta y la edición (14.2, F4). |
| 14.5 | `Inicio.html`, tarjeta de socios sin autorización | Pasa de `FutureKpis` a `KpiCard` con enlace a `/socios?consent=missing` (US-151); el KPI ya existe (S5-D240). Hecho: `NotificationKpis` ("Sin autorización", «Todos con autorización» en 0; un null no es enlace) y `?consent=missing` en `MembersListPage`, `api.ts` y `ExportButton`. | S6-F5 | cerrada |
| 14.6 | `Auditoria.html`, estado de la firma y «Verificar» | Muestra el estado de la última firma («Firma atrasada» pasada 48 h) y la verificación suma las firmas; sin estado parcial por custodio sellado (S6-D62). La API entrega los datos de firmas como campos planos en `VerifyResultOut` (`signatures_checked`, `signatures_valid`, `first_invalid_signature_seq`, `last_valid_signature_seq`, `last_valid_signature_at`, `last_valid_signature_algorithm`; S6-A3) y `GET /audit/signatures/latest` (`latest`, `last_valid`, `is_late`, `state`); F1 consume esos planos, no el objeto anidado de US-142. «Exportar rango» sigue en 13.10. | S6-F1 | cerrada en S6-F1: `SignatureStatus` sobre `Verificar ahora` (Íntegra, Alterada, Firma atrasada, Sin firmas; el estado lo trae `GET /audit/signatures/latest`, sin regla en el front) y la verificación suma `signatures_checked`, `signatures_valid` y `first_invalid_signature_seq`; el texto real es `Ed25519` y el `DESIGN-GAP` de «ML-DSA» desaparece. Sin estado parcial por custodio sellado (D81). |
| 14.7 | `Llaves.html`, inventario, bitácora, trabajos, rotación y CBOM | «Proveedor activo» sale de `crypto_keys`; «Rotar» deja la llave anterior en `decrypt_only`; la llave de firma (`sign`) no se rota (409 `purpose_not_rotatable`); el CBOM no trae referencias de `sign` (US-143 a US-146). | S6-F2 | cerrada en S6-F2: `/sistema/llaves` con `KeysPage` (tarjetas de `summary`, `Tabs` Inventario, Bitácora y Trabajos en `?tab=`), `KeysInventory` (filtros `purpose`, `state` y `provider` en la URL, «Rotar» solo en filas `active` de propósito `encrypt`), `CryptoOpsLog` (rango de Bogotá validado con la regla de `check_instant_range` y 366 días), `CryptoJobs` (barra con porcentaje en texto, relectura de 5 s solo con un trabajo pendiente o en curso), `RotateKeyModal` (motivo de 1 a 200, `ROTAR` exacto, salto a Trabajos) y `ExportCbomButton`. Tres `DESIGN-GAP` aceptados en 14.15 a 14.17. |
| 14.8 | Licencias | Ninguna dependencia de ejecución nueva (`python-multipart` no entra); `boto3` y `botocore` solo en el grupo opcional `s3`; Caddy 2.11.3 (Apache-2.0) y `alpine:3.22` (MIT, solo `tls-smoke`) van en el bloque fijo de `NOTICE`. | S6-W0-1 | cerrada |
| 14.9 | `Socio_Ficha.html` y `Socios_Movil.html`, foto del socio | El círculo «foto» del encabezado y de la tarjeta pasa a `MemberPhoto` (`PageHeader` gana `leading`; la tabla de `/socios` y las tarjetas muestran la miniatura): `alt` fijo «Foto del socio», `blob:` en memoria revocado al desmontar y marcador sin foto; la lista pide una foto por fila con `photo_attachment_id` (cubeta `attachments-photo`, 600/min). El `DESIGN-GAP` de «Sin el círculo de la foto» de `MemberCardList` se cierra. | S6-F3 | cerrada |
| 14.10 | Contrato `GET /members/{id}/attachments` | `AttachmentOut` trae `uploaded_by` (UUID) pero no el nombre de quien subió: la tabla muestra «Usuario <8 hex>» y prefiere `uploaded_by_name` si el api lo suma. `BLOB_CONTENT_TYPES` suma `image/jpeg` e `image/png`; `application/json` solo va en el `Accept` (S6-D120) y un 200 JSON se entrega únicamente si la llamada lo pide con `BlobOptions.allow` (el CBOM, S6-F2). | S6-F3 | abierta (nombre de quien subió: decisión de contrato) |
| 14.11 | `Socio_Form.html` y la edición, subida de archivos | `api.upload` (cuerpo crudo, nunca `FormData`, `?kind=`, 35 s: el api corta a los 30 s y el cliente espera 5 s más, S6-D123) cumple `no-direct-fetch`; el 413 de Nginx (sin envelope) se normaliza a `file_too_large`. Un fallo de subida no deshace el guardado: «El socio quedó creado sin foto» (alta) o «Los cambios se guardaron, pero la foto no se subió» (edición), con enlace a la ficha. | S6-F4 | cerrada |
| 14.12 | Contrato `GET /settings/privacy` | Solo el admin puede leerla (el coach recibe 403): el formulario del socio, que también usa el coach, no puede mostrarle la versión vigente y le dice que se registra al guardar. Decisión de contrato abierta: exponer la versión vigente (solo el texto de la versión) a `members.create`. | S6-F4 | abierta (decisión de contrato) |
| 14.13 | `Socios_Lista.html`, chip «Sin autorización» | El diseño no dibuja este filtro. Va como un grupo de `Chips` propio («Autorización», un solo chip activo) entre los chips de estado y la `FilterBar`, solo mientras `?consent=missing` está en la URL; quitarlo limpia la URL. Un valor distinto de `missing` se ignora (el api respondería 422). `// DESIGN-GAP:` en `MembersListPage.tsx`. El chip «Todos» sigue mostrando el total sin `consent` (revisión L5, aceptada). | S6-F5 | aceptada |
| 14.14 | `Config.html`, «Autorización obligatoria desde» | El diseño no trae el texto de ayuda. Se agrega: «Desde esa fecha el alta exige la autorización de datos del socio. Antes de esa fecha el alta puede seguir sin ella. Déjalo vacío si aún no aplica.» (S6-C3). | S6-F5 | aceptada |
| 14.15 | `Llaves.html`, tarjeta «Rotación vencida o próxima (30 días)» | El api no define un plazo de rotación (no hay «Límite»; solo `age_days`), así que nada se puede contar como vencido. La tarjeta lleva el nombre acordado, «Rotación vencida (30 días)», y muestra la antigüedad (`age_days`) de la llave activa más antigua con la nota «días la llave activa más antigua». Decisión de contrato abierta: publicar la política de rotación (`rotation_due_at` o `rotation_days`) para contar de verdad. `// DESIGN-GAP:` en `KeysSummaryCards.tsx`. | S6-F2 | abierta (decisión de contrato) |
| 14.16 | `Llaves.html`, columnas y filtros | El diseño tiene «Dónde vive» y «Límite»: pasan a «Proveedor» y «Antigüedad» (lo que el api da); «Verificar estado del proveedor» no tiene endpoint (el estado llega en `summary.provider` y el aviso global de custodio cubre el sellado); el motivo de la rotación es texto libre de 1 a 200 caracteres, no la lista del diseño (`RotateIn.reason`). Las pestañas se llaman Inventario, Bitácora y Trabajos. `// DESIGN-GAP:` en `KeysInventory.tsx`, `RotateKeyModal.tsx` y `KeysPage.tsx`. | S6-F2 | aceptada |
| 14.17 | `Llaves.html`, bitácora de operaciones | El diseño filtra por usuario, llave y resultado y nombra al usuario y al socio. `GET /crypto/ops` acepta `user_id`, `key_id` y `result`, pero no devuelve el correo del usuario; la fila dice «Usuario <8 hex>» (o «Sistema (worker)») y no muestra el `record_id` (dato personal). La pantalla filtra por fechas y operación. `// DESIGN-GAP:` en `CryptoOpsLog.tsx`. | S6-F2 | aceptada |

## 15. Sprint 7: brechas con el diseño

El Sprint 7 (v0.4) construye en el front Horario, Sesiones, CheckIn (en `GymLayout`), la pestaña Asistencia de la ficha, el filtro de última asistencia y las tarjetas de clases de Inicio. Orden de los slices del front: F1 a F6 (S7-D1). Fuente de verdad: `docs/design/` y `docs/design/ROUTES.md`. Las diferencias de contrato se resuelven aquí antes de codificar (decisiones en `DECISIONES.md`, S7-D8 a D27).

| # | Archivo | Brecha | Slice | Estado |
|---|---------|--------|-------|--------|
| 15.1 | `Horario.html`, franja con varios días | La pantalla edita UNA franja con varios días a la vez. El modelo de US-155 (una fila por día) cambia: `weekdays smallint[]` en una sola fila (S7-D9). | S7-A2 | resuelta en el plan |
| 15.2 | `Horario.html`, nombre de la franja | La pantalla lleva un nombre («CrossFit», «Open box»): columna `name` (1 a 40), nula (S7-D9). | S7-A2 | resuelta en el plan |
| 15.3 | `Horario.html`, «Vigente desde» | Columna `valid_from date NOT NULL` (por defecto hoy en Bogotá); el generador no crea sesiones antes de esa fecha (S7-D9, S7-D10). | S7-A2 | resuelta en el plan |
| 15.4 | `Horario.html`, coach «Open box · sin coach» | `default_coach_id` es opcional; si viene, debe ser un admin o coach activo (`is_active_staff`, S7-D7, S7-D9). | S7-A2 | resuelta en el plan |
| 15.5 | `Horario.html`, aviso «al guardar se regeneran las sesiones futuras» | Contradice Q23: un `PATCH` nunca toca sesiones. El texto se reemplaza por «Los cambios valen para las sesiones que aún no se generaron. Para mover las ya generadas usa "Cancelar sesiones futuras"» con `// DESIGN-GAP:` (S7-D9). | S7-F2 | abierta hasta F2 |
| 15.6 | `CheckIn.html`, banderas | El diseño dibuja cinco avisos; el contrato tiene siete banderas (`pending_payment`, `other_day`; S7-D12, S7-D27). `web/src/features/classes/flags.ts` agrega «Pendiente de pago» y «Otro día». | S7-F4 | resuelta en F4 (`features/classes/flags.ts` y `StatusTag flag`); S7-V7f (M-6): «Congelado» y «Pendiente de pago» llevan el mismo tono que como estado de membresía (neutral y advertencia); «Vencido» y «Sin plan» siguen en rojo; otro día, cupo lleno y fuera de horario, advertencia |
| 15.7 | `CheckIn.html`, modo tablet | Sin enlaces al panel ni datos cifrados, cierre a los 10 minutos de inactividad y contraseña para salir del modo (S7-D24); no hay token de dispositivo hasta v0.5. | S7-F4 | resuelta en F4 (`GymLayout` tablet, `docs/operacion/clases.md`) |
| 15.8 | `Socio_Ficha.html`, «racha» | El backend no calcula rachas: `// DESIGN-GAP:` en la pestaña Asistencia (S7-D15). | S7-F5 | resuelta en F5 (`features/classes/tabs/MemberAttendanceTab.tsx`, sin racha) |
| 15.9 | `Inicio.html`, gráfico por día, promedio y socios distintos | `attendance_week` trae solo `count` y `flagged_count` (S7-D16): el gráfico, el promedio y los socios distintos quedan `// DESIGN-GAP:`. | S7-F6 | cerrada en F6 (tarjeta con `count` y las marcadas; gráfico, promedio y socios distintos siguen como DESIGN-GAP, dueño: backlog de EP-21) |
| 15.10 | Filas 22, 23, 30 y 45 del §11.6 y 13.17 del §13 | Inicio: «Hoy en el box» y «Asistencia de la semana» (22, 23); «Check-in» en el encabezado (30); última asistencia y «12 clases · quedan 2» en la lista de socios (45); «Por avisar hoy» visible sin esperar a `wods` (13.17, S7-D21). Se cierran en F6, F4, F5 y F1 respectivamente. | S7-F1 a F6 | cerrada (F6 cerró 22, 23 y 30) |

## 16. Sprint 8: brechas con el diseño

El Sprint 8 (v0.5) construye Movimientos, Benchmarks, WOD_Lista, WOD_Form, WOD_Detalle, Resultados_Registro, la pestaña Resultados de la ficha, la tarjeta «WOD de hoy», la pestaña TV de Configuración y la pantalla TV. Cada brecha lleva `// DESIGN-GAP:` en el código del slice que la toca. Fuentes: `docs/ddd/blueprints/sprint-08-blueprint.md`, `sprint-08-plan.md` y `DECISIONES.md`, sección «Sprint 8».

| # | Pantalla | Brecha | Decisión | Estado |
|---|----------|--------|----------|--------|
| 16.1 | `Movimientos.html` | Alias, «lb» y «Tipos de récord»: todo se guarda en kg (N-45); los récords son de EP-24. La pestaña Benchmarks no está dibujada. | S8-D5, S8-D6 | resuelta en el plan (F1) |
| 16.2 | `WOD_Form.html` | «Guardar borrador», «Publicar antes del día», «Agregar bloque» y «Duplicar un WOD anterior»: todo WOD guardado está publicado; la TV solo muestra el de hoy. | S8-D7 | resuelta en el plan (F2) |
| 16.3 | `WOD_Lista.html` | «2 sesiones faltan»: el contador no tiene contrato. | S8-D8 | resuelta en el plan (F2) |
| 16.4 | `WOD_Detalle.html` | «vs. anterior», el récord automático (EP-24) y «Nota (opcional)» (un texto libre del coach sobre un socio puede ser dato de salud). | S8-D12, S8-D14 | resuelta en el plan (F3, F4) |
| 16.5 | `TV.html` | El diseño rota tres grupos por sexo y nivel; por privacidad y Q22 la TV muestra un ranking único «Todos» con la etiqueta de nivel por fila. | S8-D19 | resuelta en el plan (F6) |
| 16.6 | `TV.html` | Sin conexión: conserva lo último con «Sin conexión»; el diseño no lo dibuja. | S8-D20 | resuelta en el plan (F6) |
| 16.7 | `Config.html`, pestaña TV | «Abrir» sin token guardado: el enlace solo se ve tras regenerar. | S8-D32 | resuelta en el plan (F5) |
| 16.8 | Panel · `nav.ts` | «Pantalla · Abrir pantalla TV» no entra; la TV se abre con el enlace `/tv#token=…` (S8-D32). | S8-D32 | resuelta en el plan (F5) |
| 16.9 | Resultados | `POST /results/{id}/validate` pasa a EP-25 (sección 4). | S8-D29 (4) | movida |

## 17. Sprint 9: brechas con el diseño

El Sprint 9 (v0.6) construye `Atleta_Perfil` (pestaña Atleta de la ficha, `/socios/:id/atleta`) con las subpestañas Resumen, Medidas, RMs, Récords y Benchmarks. Cada brecha lleva `// DESIGN-GAP:` en el código del slice que la toca. Fuentes: `docs/ddd/blueprints/sprint-09-blueprint.md`, `sprint-09-plan.md` y `DECISIONES.md`, sección «Sprint 9».

| # | Pantalla | Brecha | Decisión | Estado |
|---|----------|--------|----------|--------|
| 17.1 | `Atleta_Perfil.html` | La tabla de medidas con valores en claro y la gráfica de peso exigen descifrar N filas; las listas y el resumen muestran «•••» (`has_*`). «Cintura» y las medidas configurables no existen. | S9-D16 | difiere a EP-25 (`list_metrics_revealed`, US-191) |
| 17.2 | `WOD_Detalle`, `Resultados_Registro`, TV | «PR», «vs. su anterior» y «récord automático»: exigirían `results -> athletes` o `tv -> athletes` y el quiosco no llama a `/athletes/*`. | S9-D25 (2) | backlog, sin historia |
| 17.3 | `Movimientos.html` | «Unidad preferida» (lb), «Tipos de récord», 3RM, 5RM y «máx. reps»: RM = 1RM en kg sobre movimientos con `unit = kg` (N-45). | S9-D25 (3) | `DESIGN-GAP` |
| 17.4 | `Socio_Ficha` | `members.hide_on_tv`: quien decide ocultarse es el socio desde el portal; la TV ya excluye bajas y socios sin autorización. | S9-D25 (1), S9-D37 P4 | dueño «posterior a v1.0» (S10-D7); no entra en el Sprint 10 |
| 17.5 | `Atleta_Perfil.html` | «Registrar medidas» se deshabilita, con enlace a la ficha, si el socio no tiene autorización de datos vigente (409 `consent_required`). | S9-D29 | resuelta en el plan (F1) |
| 17.6 | `Atleta_Perfil.html` (Benchmarks) | La columna «Escaló» (a qué nivel llegó el socio) no está en el contrato: `AttemptOut` no la trae. Va una nota «Solo se compara entre intentos del mismo nivel.» en `BenchmarksTab.tsx`. La serie y la gráfica (`TrendChart`) sí existen (S9-F3). | S9-D25 (3), S9-F3 | `DESIGN-GAP` |
| 17.7 | `Atleta_Perfil.html` (Récords) | «Editar» un récord: el api no edita; se invalida el anterior y se registra uno nuevo (`RecordsTab.tsx`, `RecordPanel.tsx`). | S9-D13 | `DESIGN-GAP` |
| 17.8 | `Atleta_Perfil.html` | «Exportar progreso» y «Laura (portal)»: no hay ruta de exportación del atleta ni portal en v0.6 (`AthleteTab.tsx`, `SummaryCards.tsx`). | S9-D25, EP-25 | `DESIGN-GAP`, portal en v1.0 |
| 17.9 | `Atleta_Perfil.html` (RMs y Récords) | 3RM, 5RM, «máx. reps» y unidad preferida en `RmsTab.tsx` y `RecordPanel.tsx`: mismo caso que la fila 17.3. | S9-D25 (3) | `DESIGN-GAP` |

## 18. Sprint 10: brechas con el diseño del portal

El Sprint 10 (v1.0) construye las seis pantallas del portal (`Portal_Inicio`, `Portal_Pagos`, `Portal_WODs`, `Portal_Progreso`, `Portal_Datos` y `Portal_Avisos`), la bandeja de validación y el menú del CBOM. Regla (S10-D46): el api no inventa datos para pintar el diseño; lo que no existe queda como `// DESIGN-GAP:` en el código y como fila aquí, con dueño «posterior a v1.0». Fuentes: `docs/ddd/blueprints/sprint-10-plan.md` y `sprint-10-blueprint-portal.md`.

| # | Pantalla | Brecha | Decisión | Estado |
|---|----------|--------|----------|--------|
| 18.1 | Listas del portal | El diseño no usa `Pagination`: las listas del portal usan «Cargar más» sobre `limit` y `offset` (25 por tanda) con el componente compartido nuevo `LoadMore`. | S10-D46 | resuelta en el slice F1 |
| 18.2 | `Portal_Pagos.html` | Un pago anulado propio se muestra con la etiqueta «Anulado», sin motivo y sin botón «Recibo». El diseño no dibuja el estado. | S10-D13, S10-D30, S10-D46 | `DESIGN-GAP` en `PortalPayments` |
| 18.3 | `Portal_Inicio.html` | Contador de avisos, «nuevo PR», «Clases asistidas», «Racha» y «Próxima clase»: no hay reservas ni lectura de asistencia para el socio. | S10-D46 | `DESIGN-GAP`, posterior a v1.0 |
| 18.4 | `Portal_WODs.html` | «Buscar», filtros por fecha y movimiento, «Pedir corrección» (el texto dice «Si ves un error, dile a tu coach») y la marca «PR» del historial. | S10-D46 | `DESIGN-GAP`, posterior a v1.0 |
| 18.5 | `Portal_Progreso.html` | «Unidad: kg · cambiar» (unidad en libras) y «máx. reps»: RM = 1RM en kg (N-45; mismo caso que 17.3). | S10-D46 | `DESIGN-GAP`, posterior a v1.0 |
| 18.6 | `Portal_Datos.html` | «Cambiar foto» (se muestran iniciales) y «Unidad para cargas». El cambio del correo de acceso por el propio socio tampoco entra. | S10-D46, S10-D7 | `DESIGN-GAP`, posterior a v1.0 |
| 18.7 | `Portal_Avisos.html` | «Telegram» (canal interno, N-34), push del WOD del día (no hay disparador; el texto dice «vencimiento y récords») y la frase «siempre llegan por algún canal» (N-33 deja apagarlos todos; el texto lo advierte). | S10-D46 | `DESIGN-GAP`, posterior a v1.0 |
| 18.8 | `Llaves.html` | El menú «Exportar CBOM» con dos formatos y la columna «Envoltura» no están en el diseño. | S10-D60 | `DESIGN-GAP` en F8 si el diseño no los dibuja |
| 18.9 | `Socio_Ficha` | `members.hide_on_tv` sigue fuera de v1.0 (fila 17.4). Tampoco entran: rotación de la fila `kem`, autorización de datos otorgada desde el portal y modo sin conexión. | S10-D7, S10-D15 | dueño «posterior a v1.0» |
