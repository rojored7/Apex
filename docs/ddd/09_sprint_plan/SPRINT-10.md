# Sprint 10 · v1.0: portal del socio y cierre criptográfico post-cuántico

- Versión: v1.0.
- Épicas: EP-25 (portal del socio) y EP-26 (cierre criptográfico post-cuántico).
- Tamaño: 15 historias, 66 puntos y 284 h relativas (EP-25: 184 h; EP-26: 100 h).
- Nivel de detalle: waves y slices del plan conjunto `docs/ddd/blueprints/sprint-10-plan.md` (47 slices, más la wave V de 9 pasos). Manda ese plan y sus enmiendas (S10-D23 a S10-D77 en `docs/ddd/DECISIONES.md`).
- Historias del sprint: US-185, US-186, US-187, US-188, US-189, US-190, US-191, US-192, US-193, US-194, US-195, US-196, US-197, US-198, US-199.
- Rama `feat/sprint-10-portal-socio`. Cabeza de Alembic de partida: `0044_body_metrics_time_checks`.

## Objetivo

Que cada socio entre a su propio portal de cinco pestañas (Inicio, Pagos, WODs, Progreso y Yo). Desde ahí:
- ve su membresía, sus pagos y sus recibos;
- envía resultados para que el coach los valide;
- ve su progreso;
- corrige sus datos de contacto;
- elige sus canales, incluido web push, y recibe el aviso de récord nuevo.

Además se cierra la parte criptográfica:
- los respaldos salen firmados por el bus de criptografía;
- el CBOM se puede exportar también en CycloneDX;
- las DEK se pueden re-envolver con ML-KEM-768 por un trabajo reanudable, apagado por defecto y solo probado en bases de prueba.

## Demo al final del sprint

1. **Cuenta del portal.** El admin crea la cuenta desde la ficha del socio. El correo de activación sale con el propósito `auth_link` (N-21, N-36). El correo de acceso queda cifrado con índice ciego (`auth.users.email` es nulo en una cuenta `member`; S10-D26).
2. **Acceso propio.**
   - El socio entra y ve sus 5 pestañas.
   - Un `/me/payments/{id}/receipt.pdf` de otro socio responde 404 (N-47). Un pago propio anulado aparece sin recibo y sin motivo (S10-D30).
3. **Resultados.**
   - El socio envía su resultado del WOD de hasta 7 días atrás; queda `pending` y no aparece en el leaderboard.
   - El coach lo valida desde la bandeja y se emite `WodResultValidated`; otro envío se descarta con un motivo de lista cerrada y el socio lo ve «Descartado».
   - Si mejora su RM, el socio recibe un aviso de récord. La fila `pending` se inserta en la misma transacción y la envía el tic del worker (N-37, S10-D42).
4. **Mis datos.**
   - El socio cambia su teléfono: se recifra y se reindexa; `PATCH /me` responde 204.
   - No puede cambiar documento, nombres, sexo ni fecha de nacimiento (Q24); el documento se ve enmascarado.
   - Cambiar la contraseña revoca sus otras sesiones.
5. **Respaldos firmados (S10-D56).**
   - El respaldo nocturno sale firmado por el bus con `backup.signature`: ML-DSA-65, o Ed25519 si Transit no interopera (Q27, S10-D55). La firma se guarda en `crypto.backup_signatures`.
   - `backup_check` verifica la firma (`firma_bus`); una inválida marca el respaldo como dañado y una ausente solo alerta (S10-D17).
   - La firma del respaldo N queda dentro del respaldo N+1. Al restaurar N+1 en una base limpia, `verify-backup` da 0 para N y 3 para N+1 (sin firma dentro); eso es lo esperado.
   - Los respaldos anteriores a v1.0 no tienen firma del bus (N-48).
6. **Re-envoltura con ML-KEM-768 (solo en bases de prueba, S10-D3).**
   - `rewrap-keys` re-envuelve las DEK (formato `apxk1`, 1.173 bytes) con confirmación literal, rol admin y respaldo firmado previo. Al matar el proceso a mitad, otro proceso lee y reanuda.
   - `GET /crypto/cbom` y `cli cbom` ofrecen el CBOM también en CycloneDX, sin cambiar el JSON de US-146.
   - En v1.0 ninguna base real tiene filas `kem` ni `ML-KEM-768`: `CRYPTO_WRAP_ALG` queda en `classic`.

## Dependencias de sprints anteriores

- **Sprint 9:**
  - US-179 (patrón de `reveal`);
  - US-180 a US-184 (consultas de athletes);
  - US-181 (emite `PersonalRecordSet`).
- **Sprint 8:**
  - US-168 (`GET /wods/today`, que no se abre al socio);
  - US-169 y US-170 (modelo, trigger y corrección);
  - US-171 (el leaderboard solo muestra resultados validados).
- **Sprint 6:**
  - US-152 y US-153 (TLS: la Push API no funciona sin HTTPS fuera de `localhost`);
  - US-140 y US-141 (patrón de firma);
  - US-143 a US-146 (inventario, jobs y CBOM).
- **Sprint 5:**
  - US-121, US-123, US-124, US-125, US-129 y US-131 (reglas, preferencias, `notify`, historial y correo directo);
  - US-133 a US-136 (OpenBao);
  - US-137 (recibo PDF).
- **Sprints 4A y 4B:**
  - US-114, US-115 y US-116 (respaldo, `backup_check` y respaldo de la KEK);
  - US-113 (`job_runs`).
- **Sprints 2 y 3:**
  - US-041, US-045, US-047, US-048 y US-052 (auth, contraseña, activación y `resend-link`);
  - US-073, US-074, US-075 y US-077 (ficha, `reveal`, edición y `contact_for_notification`);
  - US-092 y US-095 (consultas de membresías y de pagos).
- **Sprint 1:** US-024 (`crypto_jobs`) y US-027 (firma).

## Historias en orden de ejecución (por bloques)

1. **Bloque A · Cuenta y autorización propia (EP-25).**
   - US-185 · Crear la cuenta de portal: la ruta va en `auth/router.py`; el módulo `auth` no importa `members` (ciclo): usa el puerto `MemberPort` que registra `members` (S10-D25). El correo de acceso se guarda cifrado con índice ciego (S10-D26).
   - US-186 · Autorización propia en las rutas `/me`: `require_member`, `OwnerDep`, `extra = "forbid"`, prueba de arquitectura y anti IDOR.
2. **Bloque B · Lecturas del portal (EP-25).**
   - US-187 · Inicio.
   - US-188 · Mis pagos y recibos, con la descarga auditada como `download`; el pago anulado propio se ve sin recibo.
   - US-191 · Mi progreso, con las medidas en claro (una fila `decrypt` y una `reveal` por petición).
3. **Bloque C · Resultados del socio (EP-25).**
   - US-189 · Mis WODs y enviar resultado.
   - US-190 · Validar y descartar (lista cerrada de motivos) los resultados enviados, con la bandeja en el panel.
4. **Bloque D · Datos y avisos (EP-25).**
   - US-192 · Mis datos y contraseña: `PATCH /me` responde 204, documento enmascarado.
   - US-193 · Mis avisos y canales: `email`, `whatsapp_link` y `push`, sin Telegram (N-34).
   - US-194 · Suscripción web push:
     - `push_subscriptions` con las llaves en claro (N-09), baja lógica y anfitriones permitidos;
     - `WebPushChannel` con `pywebpush` (MPL-2.0 sin modificar) y `py-vapid`; la llave privada VAPID solo la reciben `worker` y `tools`.
   - US-195 · Aviso de récord nuevo.
5. **Bloque E · Cierre criptográfico (EP-26).**
   - US-196 · Firma de respaldos por el bus, desde un job del worker (`backup_sign`) y no desde el contenedor de respaldo; tabla `crypto.backup_signatures`, sin archivo `.sig.json`.
   - US-197 · CBOM en CycloneDX.
   - US-198 · Envoltura de llaves con ML-KEM-768 por HPKE de `cryptography` (sin `liboqs`, sin imagen nueva): formato `apxk1` de 1.173 bytes con etiqueta de autenticación, congelado en K0. `wrap_algorithm` se introduce en tres pasos.
   - US-199 · Re-envoltura reanudable de DEK: una transacción por llave, verificación antes del `UPDATE`, respaldo firmado previo, `kind` nuevo `rewrap_dek`.

## Waves y slices (47)

Los slices de backend van en serie en el árbol principal; el front, en su worktree. Detalle de cada slice (archivos, rojo esperado, gates, dependencias) en `docs/ddd/blueprints/sprint-10-plan.md`, sección 2 y enmiendas de las secciones 9 y 10.

- **Wave 0 (5):** W0-1 documentos y decisiones; W0-2 cubetas, `VAPID_*`, catálogos y línea base; W0-3 `require_member` y prueba de arquitectura de `/me`; W0-4 `sw.js`, manifiesto y Nginx; W0-5 sondas del cripto (HPKE con ML-KEM-768, ML-DSA-65, guarda diferida y sonda de Transit). Sin `liboqs` en la Wave 0 (S10-D2).
- **Wave 3a (9):** A1 puerto `MemberPort` e índice único por socio (`0045`); A2-0 partición de `auth/users.py` (refactor); A2 correo de acceso cifrado (`0046`); A3 cuenta de portal; A4 sesión del socio y alias de contraseña; B1 inicio y WOD de hoy; B2 pagos y recibo; B3 progreso (récords, RMs y benchmarks); B4 medidas en claro.
- **Wave 3b (3):** C1 envío del socio (`0047`); C2 validar y descartar (`0048`); C3 tablet y quiosco frente a un `pending`.
- **Wave 3c (8):** D1 mis datos; D2 suscripciones push (`0049`); D3 canales y avisos del socio (`0050`); D4 partición del envío (refactor); D5 reglas, plantillas y canal `push` (`0051`); D6 canal web push (`0052`); D7 intervalo por consola y tic del worker; D8 aviso de récord.
- **Wave 3d (5):** Q1 CBOM CycloneDX; G0 `service_rules.py` fuera de `core/crypto/service.py` (refactor, S10-D71); G1 puerto de firma por clase y ML-DSA-65; G2 tabla, firma y job (`0053`, ADR-008); G3 verificación en `backup_check`, `sign-backup` y `verify-backup`.
- **Wave 3e (7):** K0 congelación del formato `apxk1` (ADR-009; punto de parada 3); K1 `wrap_algorithm` (`0054`, `0055`); K2 fila `kem` y envoltura `apxk1` (`0056`; ADR-002); K3 `CRYPTO_WRAP_ALG`; K4 comandos de custodia con filas ML-KEM; R1 `rewrap-keys` (`0057`); R2 ensayo con muerte real del proceso.
- **Wave 3f (2):** X1 deuda S10-D10 (el api en OpenBao en `prod-smoke`); X2 ensayo de re-envoltura en el smoke.
- **Wave 5a (4):** F1 habilitar el portal, Inicio y Pagos; F2 WODs y envío; F3 Progreso; F4 Mis datos y contraseña.
- **Wave 5b (4):** F5 Avisos y push; F6 panel: acceso al portal y bandeja; F7 panel: avisos y configuración; F8 sistema: CBOM, llaves y trabajos.
- **Wave V (9 pasos):** V1 gates completos; V2 datos de `apex-db-1`; V3 `prod-smoke` en Linux (dos variantes), ensayo, restauración y rollback; V4 demos 1 a 6; V5 E2E; V6 rendimiento; V7 revisión de Fase 4; V8 `verify-delivery` con TLS; V9 release `1.0.0`, push y limpieza.

Waves de construcción: 9. Orden: W0-1 a W0-5 · A1 a A4 (con A2-0), B1 a B4 · C1 a C3 · D1 a D8 · Q1, G0 a G3 · K0 a K4, R1, R2 · X1, X2 · F1 a F4 · F5 a F8 · V1 a V9.

## Migraciones que aplica

Trece, en una sola cadena sin huecos, de `0045` a `0057` (S10-D24):
- `0045_auth_users_member_unique` (A1; US-185).
- `0046_auth_users_login_cipher` (A2; US-185; S10-D22 y S10-D26).
- `0047_results_source_portal` (C1; US-189).
- `0048_results_reject` (C2; US-190; S10-D34).
- `0049_members_push_subscriptions` (D2; US-194).
- `0050_channel_prefs_push` (D3; US-193 y US-194).
- `0051_notif_rules_push_record` (D5; US-195): agrega `push` al CHECK de canales.
- `0052_notifications_record_target` (D6; US-195): `membership_id` pasa a ser nulo (N-37) y entra el destino del récord.
- `0053_crypto_backup_signatures` (G2; US-196).
- `0054_crypto_keys_wrap_alg` y `0055_crypto_keys_wrap_alg_nn` (K1; US-198): cambio en tres pasos (columna nula, llenar, obligatoria); el llenado es la excepción a la regla de datos 8 (S10-D6).
- `0056_crypto_keys_purpose_kem` (K2; US-198): también extiende la guarda de `0003`.
- `0057_crypto_jobs_kind_rewrap_dek` (R1; US-199; 32 caracteres exactos).

Las `0090` a `0098` de la primera versión de este documento no existen.

## Endpoints que expone

Rutas nuevas del api: 25 (21 `/me/*` y 4 del panel). Rutas de quiosco: 12, sin cambio. Rutas públicas: 8, sin cambio.

- **Cuenta de portal (admin, en `auth/router.py`):** `POST` y `GET /api/v1/members/{member_id}/portal-account`.
- **Rutas `/me` (rol `member`, con `require_member`; módulo `portal`, salvo la contraseña que vive en `auth`):**
  - `GET` y `PATCH /api/v1/me` (el `PATCH` responde 204);
  - `POST /api/v1/me/password` (alias de `POST /auth/me/password`; cubeta `password-change`);
  - `GET /api/v1/me/summary` y `GET /api/v1/me/wod-today`;
  - `GET /api/v1/me/payments` y `GET /api/v1/me/payments/{payment_id}/receipt.pdf`;
  - `GET` y `POST /api/v1/me/results`;
  - `GET` y `POST /api/v1/me/metrics`;
  - `GET /api/v1/me/records`, `GET /api/v1/me/rms`, `GET /api/v1/me/benchmarks` y `GET /api/v1/me/benchmarks/{benchmark_id}`;
  - `GET` y `PATCH /api/v1/me/channels`;
  - `GET /api/v1/me/notifications` (solo `sent`);
  - `GET /api/v1/me/push-public-key`;
  - `POST` y `DELETE /api/v1/me/push-subscription` (el `DELETE` es baja lógica).
- **Validación (coach y admin, fuera del quiosco):** `POST /api/v1/results/{result_id}/validate` y `POST /api/v1/results/{result_id}/reject` (cuerpo `{reason}` de la lista cerrada `marca_incorrecta`, `no_asistio`, `duplicado`, `otro`).
- **Cambios en endpoints existentes:**
  - `GET /api/v1/crypto/cbom`, con el formato CycloneDX como extensión;
  - `GET /api/v1/crypto/jobs`, con los jobs `rewrap_dek`;
  - el inventario de llaves de `/crypto`, con la columna de envoltura y la fila `kem`;
  - los resultados de un WOD, con el filtro `status` (bandeja `pending`), y los WODs, con `pending_count`;
  - `GET /api/v1/users`, sin las cuentas `member` por defecto y con `email` nulo en ellas;
  - `POST` y `PATCH /api/v1/notification-rules`, con el canal `push` y el disparador de récord;
  - la sección `channels` de la configuración, con `push` (el intervalo `send_interval_s` solo se cambia por consola).

Comandos de CLI nuevos: `push-interval`, `vapid-keys`, `cbom`, `sign-backup`, `verify-backup` y `rewrap-keys`. Ampliados: `init-keys` (clases `backup.signature` y `key.wrap`, y `--algorithm`), `init-keys --migrate-layout` y `seed-notifications`. Jobs del worker: `backup_sign` y el tic `push_tick`.

## Tests de arquitectura que deben pasar

- Toda la suite anterior.
- `test_me_routes_owner_only.py` (US-186): toda ruta bajo `/api/v1/me` declara `require_member`, sin `member_id` en parámetros ni cuerpo, y con `extra="forbid"`; más `tests/portal/test_idor.py` parametrizada sobre `ME_ROUTES`.
- `test_member_forbidden_in_panel.py`: un `member` recibe 403 en el panel.
- `test_portal_schemas_clean.py`: las salidas de `portal` no llevan campos del personal.
- `test_reveal_single_door.py`: cuatro puertas de `reveal`, por nombre (la cuarta es `auth/login_email.py`).
- `test_third_party_confinement.py`: `pywebpush` y `requests` solo en `notifications/channels/webpush.py`; `jsonschema` sin importadores en `src`; `oqs` y `liboqs-python` rechazados por nombre.
- `test_banned_imports.py`: `mlkem` y `hpke` solo en `core/crypto/kem.py`.
- `test_audited_tables.py`: `push_subscriptions.endpoint` y sus llaves quedan fuera del diff de auditoría.
- `test_adr_docs.py`: nueve ADR (008 en G2 y 009 en K0).
- `test_rewrap_guard.py`: la guarda de base corre antes de cargar llaves y `--i-know-real-database` no aparece fuera de `re-envoltura.md`.
- `test_every_route_has_role.py` sobre las rutas `/me`.

## Riesgos y mitigación

1. [ALTA] IDOR en `/me/*`: `OwnerDep` como única fuente del socio, prueba de arquitectura y `test_idor.py` por ruta.
2. [ALTA] Formato `apxk1` fijado con un error: K0 con vector y revisión antes del checkpoint; `CRYPTO_WRAP_ALG` apagado.
3. [ALTA] Una DEK inutilizable tras re-envolver, o una ejecución fuera de una base de prueba: verificación antes del `UPDATE`, una transacción por llave, respaldo firmado, R2, X2 y la guarda de base.
4. [ALTA] El correo de acceso cifrado deja a los socios fuera con el custodio sellado: el personal entra por correo en claro; la decisión sobre el socio queda como pregunta (plan, sección 8).
5. [ALTA] SSRF por el `endpoint` de la suscripción: cadena exacta, anfitriones permitidos, sin redirecciones ni proxies del entorno.
6. [ALTA] La migración de llenado de `wrap_algorithm` falla en producción: sonda de W0-5 y pruebas desde `0044` con los tres tipos de fila.
7. [MEDIA] ML-DSA de Transit no interopera: sonda de W0-5 y `--algorithm Ed25519` explícito.
8. [MEDIA] El push de récord llega con retraso: el tic del worker (`push_tick`) corre aparte del job de las 07:00.
9. [MEDIA] La entrega real de push y el rollback por `downgrade` pueden no ser demostrables: se declaran «no probado» con esas palabras.

## Definición de hecho del sprint

- Definición de hecho común del README.
- E2E:
  - activación de la cuenta del portal;
  - las 5 pestañas;
  - envío, validación y descarte de un resultado;
  - push de récord con el emisor sustituido y el service worker por CDP (la entrega real se intenta una vez y se dice tal cual).
- Ensayo de re-envoltura con muerte real del proceso a mitad del job y su reanudación (solo `apex_test` y `apex-smoke`).
- Respaldo firmado, verificado en una restauración limpia (S10-D56).
- Seguridad, revisada por `security-reviewer`:
  - anti IDOR;
  - lista blanca de campos editables;
  - `push_subscriptions` fuera de los logs y de la auditoría;
  - llave privada VAPID fuera del api;
  - formato `apxk1` con su etiqueta;
  - `rewrap-keys` solo con la confirmación literal, rol admin y guarda de base.
- `verify-delivery` sobre el stack con TLS. Se etiqueta `v1.0.0`.
