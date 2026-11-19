# Plan de implementación · Sprint 10 · v1.0: portal del socio (EP-25) y cierre criptográfico post-cuántico (EP-26)

Estado: propuesto para crítica (`plan-critic`) antes de ejecutar

> Fase 2 de `/flow-update`. Solo plano: no cambia código. Une `sprint-10-blueprint-portal.md` (S10-P1 a P25) y `sprint-10-blueprint-cripto.md` (S10-C1 a C23, anexo A) con `sprint-10-seguridad-diseno.md` (H-1, H-2, M-1 a M-12, L-1 a L-12) y las decisiones S10-D1 a S10-D22. Imita `sprint-09-plan.md` (alias, P-MIG, P-ROL, P-API, P-REBUILD, P-GATES, P-CAT, P-E2E, ciclo de slice, waves, V1 a V9).

Veredicto de impacto: AMARILLO (condiciones C1 a C9 incorporadas; mapa en la sección 8).

- Rama `feat/sprint-10-portal-socio`, HEAD de partida `2feb851`. Cabeza de Alembic: `0044_body_metrics_time_checks`. Este sprint añade trece migraciones, `0045` a `0057`, en una sola cadena sin huecos (S10-D24).
- Entradas, en el orden en que mandan: S10-D1 a S10-D22 (`DECISIONES.md`), `sprint-10-seguridad-diseno.md`, los dos blueprints, `sprint-10-impacto.md`, las dos exploraciones, `SPRINT-10.md`, US-185 a US-199, `CLAUDE.md` y, como plantilla, `sprint-09-plan.md`. Donde un blueprint y la revisión de seguridad chocan, manda la revisión; donde cualquiera choca con una decisión S10-D1 a D22 o con una precisión de este plan (sección 1), manda este plan.
- Doctrina: TDD por slice con rojo medido antes del verde, deuda cero (todo HIGH y MEDIUM es un paso; todo LOW se corrige o se acepta con número, S10-D61), ejecución al 100 % sin pausas salvo las paradas.
- Modelos: Fable diseña y revisa (`plan-critic`, `security-reviewer`, `database-reviewer`, Fase 4). Sonnet ejecuta Rojo, Verde, front, DevOps y QA. Haiku hace lo mecánico (T-DOC, conteos de catálogo, P-API, versión, limpieza).
- Nombres de slice: los del portal conservan los suyos salvo el bloque A, que pasa de dos a cuatro slices. Los de cripto se renombran para no chocar con los del portal: A1 → Q1, B1 a B3 → G1 a G3, F1 → F8, E0-1 se funde en W0-1 y E0-2 pasa a W0-5; entra K0 (congelación del formato).
- Paradas (además de las de la doctrina):
  1. **`rewrap-keys`, `init-keys --data-class key.wrap` y `CRYPTO_WRAP_ALG=ML-KEM-768` solo sobre `apex_test`, bases `*_smoke` y `*_ensayo` y desechables, siempre con respaldo firmado previo (S10-D3).** Nunca en `apex-db-1` ni en producción. Ningún agente ni guion pasa `--i-know-real-database`. Antes de cualquier otra base: se para y se pregunta.
  2. **ADR.** Solo se tocan `ADR-002` y los dos ADR nuevos (008 y 009), autorizados por S10-D2 y S10-D18, cada uno en su slice (G2, K0 y K2). Si al escribir hiciera falta tocar ADR-004, ADR-005, ADR-006 o ADR-007, se para y se pregunta (S4B-D47).
  3. **El formato `apxk1` se congela en K0** con su vector y la aprobación de `security-reviewer`. Después de K0 no se cambia prefijo, suite, `info` ni etiqueta; K1 y K2 no empiezan sin el checkpoint de K0.
  4. Cualquier escritura en `apex-db-1` fuera de: P-MIG; el `dbsetup` único de V2; `seed-notifications`, `push-interval` e `init-keys --data-class backup.signature` (V2); la evidencia por curl de cada slice (socios, WODs y resultados ficticios creados por el propio slice, con su id al cuaderno); los smokes de cierre de wave; los E2E; las demos de V4 y V8.
  5. `down -v`, `docker volume rm` o `wsl --shutdown` en cualquier proyecto (única excepción: el proyecto `apex-smoke`); arrancar o tocar `dian-*` o `apex-ensayo`. `bootstrap.sh --reissue-tokens` solo en `apex-smoke` (S10-D19).
  6. Cambiar el blob `apx1`, el serializador de auditoría (ADR-004) o editar una migración ya aplicada en `apex-db-1` (se crea otra).
  7. Un `git push` rechazado por el sistema de permisos o por la protección de `main`: se entregan los comandos exactos. Ningún subagente hace push (S9-D41).
  8. El tope de consumo del 80 %: se cierra el slice en curso y se reporta.
  9. La sonda de Transit (W0-5) en rojo no para el sprint: G1 entrega OpenBao con Ed25519 y se anota (S10-D55).

## 0. Convenciones comunes

Valen sin cambio los alias 1 a 15, el ciclo estándar de slice (pasos 0 a 10), P-MIG, P-ROL, P-API, P-REBUILD, P-GATES, P-CAT y P-E2E de `sprint-09-plan.md` §0, con `sprint-10` donde decía `sprint-09` (cuaderno `docs/scratch/sprint-10.md` y `sprint-10-front.md`; worktree `.claude/worktrees/sprint-10-front`, rama `sprint-10-front`; volcados `docs/scratch/sprint-10-antes-00NN.dump`). Se repite lo esencial y se anota lo que cambia.

1. `DC`, `DCE2E`, `PSQL`, `TEST_DATABASE_URL`, un solo `pytest` a la vez, vitest con `--maxWorkers=2`, `MSYS_NO_PATHCONV=1`, banderas `apex-migracion.flag` y `apex-e2e.flag`, una carpeta con un solo agente que confirma, `GIT_SHA` en cada build, gates largos en segundo plano con Monitor.
2. **Secretos.** Además de lo de S9: nunca se imprimen la llave privada VAPID, un `endpoint` de suscripción, `p256dh`, `auth`, un enlace de activación, el correo de un socio, una semilla ni un valor revelado. Al cuaderno solo va «coincide» o un conteo. `vapid-keys` se corre solo en pruebas y en `apex-smoke`, con `--out` a un archivo 600 que se borra al cerrar.
3. **`slice-gate.sh`, nombres reales (verificado en el guion).** Módulos del api: `core/<x>` (un nivel: `core/config`, `core/ratelimit`, `core/security`, `core/backup_sign`), `crypto` (no `core/crypto`), `main`, `worker`, `cli` (incluye `cli_ops/` y `cli_manifest.py`), `architecture` y `<modulo>` de `modules/`. No existen los módulos `docs` ni `scripts`: un slice de solo documentos o guiones sella con `slice-gate.sh architecture`. Cada argumento de prueba es un ARCHIVO bajo `api/tests/` (una carpeta se rechaza); `tests/architecture` se agrega solo. Ruff y mypy corren solo sobre el módulo nombrado: por cada otro módulo tocado se corre antes un gate no sellante. El último gate sella y cualquier cambio posterior lo invalida.
4. **P-MIG** aplica a las trece migraciones. Paso 0 (bandera y `$DC stop api worker` antes de escribir un solo archivo) en A1, A2, C1, C2, D2, D3, D5, D6, G2, K1, K2 y R1. Volcado antes de `0045`, antes de `0049`, antes de `0052`, antes de `0053` y antes de `0054`. El `downgrade` en `apex-db-1` se omite y se anota cuando perdería datos reales. Las pruebas de migración usan «está en la cadena de head», nunca «es head».
5. **P-ROL.** Tablas clasificadas: 32 hoy, 33 tras `0049` (`members.push_subscriptions`), 34 tras `0053` (`crypto.backup_signatures`). Grants por columna nuevos: `auth.users` (A2), `results.wod_results` (C2), `members.push_subscriptions` (D2). Cada uno con `test_db_grants.py`, `test_api_role_paths.py` y `test_worker_role_paths.py` en el mismo slice.
6. **P-API.** Slices que cambian contrato: A2, A3, A4, B1 a B4, C1, C2, D1, D2, D3, D5, D6, Q1, K1, K2 y R1. Solo el backend toca `docs/openapi.json` y `web/src/core/api/types.ts`. Un valor de enumeración nuevo que el front valida con Zod (`kind`, `purpose`, `wrap_algorithm`, `source`, `channel`, `trigger`) va en el MISMO checkpoint que su línea del front, en el árbol principal.
7. **P-REBUILD.** `restart worker` tras C2, D4, D6, D7, D8, G2 y G3. Imagen del api reconstruida tras D6 (dependencia nueva `pywebpush`) y al cierre de cada wave con migraciones. `web` tras W0-4 y cada slice F.
8. **P-CAT.** Además de S9: `ME_ROUTES` de `test_me_routes_owner_only.py` crece con cada ruta; las ocho variables nuevas salen de `CLAVES_SIN_RUTA_TODAVIA` en el slice de su primera ruta; `tests/conftest.py` limpia `members.push_subscriptions` antes de `members` y `crypto.backup_signatures` antes de las llaves, con los triggers apagados y rearmados por nombre; la clase `auth.login_email` cambia todo conteo de clases cifradas (`grep -rn "encrypting_specs\|REGISTRY\|LIMPIAR_LLAVES" api/tests` antes de A2).
9. **P-E2E.** El `sed` del job E2E de `ci.yml` sube también las ocho variables nuevas. Antes de cada corrida: `seed-benchmarks`, `derive-records` y `seed-notifications` (idempotentes).
10. **Agentes por defecto.** Rojo `backend-qa-executor` o `frontend-qa-automation` (Sonnet); Verde `backend-implementor` o `frontend-ux-engineer` (Sonnet); DevOps y QA (Sonnet); revisiones `security-reviewer` en todos y `database-reviewer` en todo slice con migración o grants (Fable); documentos, P-API y conteos (Haiku).

## 1. Decisiones (bloque «## Sprint 10» de `docs/ddd/DECISIONES.md`, se copian en W0-1 a continuación de S10-D22)

S10-D1 a S10-D22 quedan como están. Las propuestas S10-P1 a P25, S10-C1 a C23 y las correcciones de seguridad pasan a S10-D23 en adelante. Donde dice «como en el blueprint», el texto se copia de la propuesta citada con los cambios que aquí se nombran.

**S10-D23 · Alcance, orden y nombres (S10-P1, S10-C2).** Un solo plan: Wave 0 (W0-1 a W0-5), 3a (A1 a A4, B1 a B4), 3b (C1 a C3), 3c (D1 a D8), 3d (Q1, G1 a G3), 3e (K0 a K4, R1, R2), 3f (X1, X2), 5a (F1 a F4), 5b (F5 a F8) y V1 a V9. 45 slices. Ninguna historia se parte entre waves, con dos excepciones escritas: US-194 tiene su parte de Nginx y service worker en W0-4 (infraestructura que debe existir antes de cualquier ruta) y US-192 CA7 (contraseña) va en A4 porque es un alias de `auth`.

**S10-D24 · Cadena única de migraciones (ajusta S10-D8, S10-P2 y S10-C1).** Trece, ids de 32 caracteres o menos:
- `0045_auth_users_member_unique` (A1).
- `0046_auth_users_login_cipher` (A2; S10-D22).
- `0047_results_source_portal` (C1).
- `0048_results_reject` (C2; S10-D34).
- `0049_members_push_subscriptions` (D2).
- `0050_channel_prefs_push` (D3).
- `0051_notif_rules_push_record` (D5).
- `0052_notifications_record_target` (D6).
- `0053_crypto_backup_signatures` (G2).
- `0054_crypto_keys_wrap_alg` y `0055_crypto_keys_wrap_alg_nn` (K1).
- `0056_crypto_keys_purpose_kem` (K2).
- `0057_crypto_jobs_kind_rewrap_dek` (R1; 32 caracteres exactos).
Toda referencia de los blueprints a `0046` a `0055` se lee con este corrimiento. Las `0090` a `0098` de `SPRINT-10.md` no existen.

**S10-D25 · Puerto `MemberPort` (S10-P3; S10-D12; M-1).** Como en el blueprint: `auth/member_port.py` con `MemberLogin`, `login_email`, `is_alive`, `set_member_port`; lo registra `members/service.py`; implementación en `members/contact.py::account_login_email` con el literal `"auth_link"` y `fields={"email"}`; arista única nueva `(members, auth)`. Se suma por M-1: `auth.service.revoke_sessions_for_member(session, member_id)` (revoca los refresh y fija `tokens_valid_after`), que `members` llama al dar de baja un socio por la arista que ya existe.

**S10-D26 · Correo de acceso de las cuentas `member` cifrado (S10-D22; H-2).**
- Clase nueva `auth.login_email`: `DataClassSpec("auth.login_email", True, "email", False, "str", ("auth.users.email_cipher",))`. La DEK y la llave de índice las crea el arranque del api, como `athlete.metric` (sin paso `init-keys`). `aad` = id del usuario. Se rota por las columnas del registro.
- `0046`: `auth.users` gana `email_cipher text NULL` y `email_idx text NULL`; `email` pasa a admitir nulo; CHECK `ck_users_login_shape`: una cuenta `member` tiene `email` nulo y los dos campos nuevos; una cuenta del personal tiene `email` y los dos nuevos nulos; CHECK de forma del blob (`apx1.` completo, por expresión regular); índice único parcial `uq_users_email_idx_alive (email_idx)` para las cuentas vivas. `upgrade` aborta nombrando el conteo si ya existe una fila con rol `member` (hoy `create_user` no las permite). `downgrade` aborta si existe una cuenta `member`.
- Grants (mismo slice): `apex_api` suma `UPDATE (email_cipher, email_idx)` en `auth.users` (rotación desde la pantalla); `apex_worker` no cambia (ya no hay correo de socios en claro que leer).
- `auth/login_email.py` (privado nuevo): `seal(user_id, correo) -> (blob, idx)`, `find_member_user(session, correo)` (por índice ciego) y `_decrypt_login_email(user, purpose: Literal["auth_link", "self"])`, que es la cuarta puerta de `reveal` del sistema y la única de `auth` (`test_reveal_single_door.py` pasa de tres a cuatro, por nombre).
- Login y `forgot`: se busca primero por `email` en claro (personal) y después por índice (socios). `email_taken` compara contra los dos. Con el custodio sellado no se puede calcular el índice: la búsqueda de socios se omite y la respuesta es la de credenciales inválidas, con una línea de log sin el correo; el personal sigue entrando. Se elige así para no delatar durante el sellado si un correo es del personal. Es el valor por defecto de este plan y queda como pregunta al usuario (sección 8).
- `GET /users`: excluye las cuentas `member` por defecto; con `role=member` las lista sin correo (`email = null`, con `member_id` para enlazar la ficha); `q` sobre ellas solo acepta un correo completo y busca por índice. No descifra.
- `GET /auth/me` de un socio devuelve su correo descifrado con propósito `self` (una fila `decrypt`; sin fila `reveal`: es su propio dato y la pantalla lo necesita en cada carga; se acota con la cubeta por IP existente y `gcTime` del front).
- Ningún evento, log ni alerta lleva el correo de una cuenta `member`. La auditoría de `auth.users` guarda el blob, nunca el claro.

**S10-D27 · Sesión del socio y `require_member` (S10-P4; M-1; M-10).** Como en el blueprint, más:
- `MemberSession.member_id` sale del `Principal` releído de la base, nunca del claim.
- `is_refresh_usable` de una cuenta `member` exige `member_port().is_alive`; `reset` y `activate` de una cuenta cuyo socio está de baja consumen el token y no abren sesión; reactivar al socio no revive sesiones viejas.
- Cubeta por usuario `password-change` (5 cada 15 minutos) en `POST /auth/me/password` y en `POST /me/password`; Nginx gana `location = /api/v1/me/password` con `auth-zone`.

**S10-D28 · Cuenta de portal (S10-P5; L-1).** Como en el blueprint, con el correo guardado según S10-D26 y `activation_url` nulo cuando `email_sent` es verdadero (solo viaja si el correo no salió).

**S10-D29 · Módulo `portal` y esquemas propios (S10-P6).** Como en el blueprint: sin `models.py`, router plano, proyección campo a campo, lista de campos prohibidos, siete aristas, `MODULOS_DE_LECTURA`, `GET /wods/today` no se abre al socio.

**S10-D30 · Inicio, pagos y recibo (S10-P9, S10-P10; S10-D13; M-4).** Como en el blueprint. Un pago anulado propio aparece en la lista con `voided = true` y sin motivo; su recibo responde 404 `payment_not_found` antes de rendir y de auditar.

**S10-D31 · Medidas en claro del socio (S10-P11; M-9; L-6).** Como en el blueprint (lote con UNA fila `decrypt` y UNA `reveal` por petición, tope 50, sin cuarta puerta en `athletes`). Se suma: una sola medida propia por `measured_on` (la segunda del día registrada por el propio socio da 409 `metric_exists_for_day`, comprobada bajo `lock_member`; el coach no tiene ese tope). `docs/operacion/portal.md` y la ayuda del panel dicen que el socio ve las notas que el personal escribió sobre él.

**S10-D32 · Envío y validación (S10-P12; L-7).** Como en el blueprint, con dos cambios: (1) el grant `UPDATE (validated_by, validated_at)` de `apex_api` pasa de C1 a C2, junto a `0048` y a la prueba que corre como `apex_api`; (2) `validate_result` responde 403 `forbidden` a un coach cuyo `Principal.member_id` coincide con el socio del resultado. Residual aceptado: una cuenta de coach no lleva `member_id` (`validate_user_role` lo impide), así que un coach con cuenta de socio aparte no se detecta; lo cubre la auditoría (`validated_by`) y la guía lo dice.

**S10-D33 · Tablet y quiosco frente a un `pending` (S10-P7).** Como en el blueprint: validar, reemplazar o descartar; el quiosco no gana rutas (12) y solo reemplaza.

**S10-D34 · Descartar un envío (corrige S10-P8; S10-D14; M-5).** S10-P8 decía que no hace falta migración. No es así: `results.require_successor()` de `0040` exige sucesor a toda fila apagada que no esté `voided`, y un descarte no tiene sucesor. `0048_results_reject`:
- Columnas `rejected_by uuid`, `rejected_at timestamptz`, `reject_reason text`, las tres nulas.
- CHECK `ck_wod_results_reject_reason` (`marca_incorrecta`, `no_asistio`, `duplicado`, `otro`), `ck_wod_results_rejected_shape` (las tres o ninguna) y `ck_wod_results_rejected_state` (un descartado es `pending`, no vigente y de origen `portal`).
- `guard_wod_results_update` nueva (cuerpo literal de `0040` más el tramo de descarte): los tres campos pasan de nulo a valor solo en el `UPDATE` que apaga un `pending` vigente de origen `portal`, sin cambiar `status`, y no se reescriben. `require_successor`: una fila con `rejected_at` no exige sucesor. `guard_wod_results_insert`: una fila nunca nace descartada.
- `downgrade` aborta si hay filas descartadas.
- Grants: `apex_api` suma `UPDATE (validated_by, validated_at, rejected_by, rejected_at, reject_reason)`.
- `POST /results/{result_id}/reject` recibe `{reason}` de la lista cerrada, sin texto libre. El socio lo ve en `/me/results` con `status = "rejected"` y `reject_reason` (el front pone el texto); nunca quién lo descartó. El motivo no viaja en eventos ni logs. Puede enviar otro dentro de la ventana.

**S10-D35 · Mis datos (S10-P20; M-2; M-3; M-9).** Como en el blueprint, con estos cambios:
- `update_own` comprueba `set(campos) <= OWN_EDITABLE_FIELDS` dentro de `members`, arma el `MemberPatch` campo a campo y llama a `changes.update` con `role="member"`; `ensure_can_change` rechaza para `member` todo lo que no esté en la lista.
- `MeOut.document` va enmascarado en memoria y no se descifra para el `reveal`; en claro solo teléfono, correo, contacto de emergencia y `birth_date`.
- `PATCH /me` responde 204 sin releer; el front invalida y vuelve a pedir `GET /me` (que cuenta en `portal-reveal`).

**S10-D36 · `members.push_subscriptions` (S10-P13; M-6; L-2).** Como en el blueprint, con:
- `valid_push_endpoint`: ASCII, expresión completa `^https://[a-z0-9.-]+/[A-Za-z0-9._~%:/?=&+-]+$`, sin `@`, `\`, espacios, puerto ni punto final; anfitrión por igualdad (`fcm.googleapis.com`, `updates.push.services.mozilla.com`) o por sufijo con punto (`.push.apple.com`, `.notify.windows.com`). Se guarda y se envía esa misma cadena; el CHECK de `0049` repite la forma.
- Un `endpoint` vivo de OTRO socio con llaves distintas: 409 `push_endpoint_in_use` sin tocar la existente. Solo se reemplaza cuando coinciden `p256dh` y `auth`.

**S10-D37 · Canales, autorización y lista de avisos (S10-P14; S10-D15).** Como en el blueprint: `push` en `0050`; `effective_channels` con `has_push_target`; 409 `consent_required`; la autorización no se otorga desde el portal; `/me/notifications` solo `sent`.

**S10-D38 · Envío por canal y `WebPushChannel` (S10-P15; S10-D1; M-6; M-7; M-8; L-3).** Como en el blueprint (`Delivery`, `sending_email.py`, `sending_push.py`, `map_push_status`, `0052`), con:
- `WebPushChannel` usa una `requests.Session` con `max_redirects = 0` y `trust_env = False`: `requests` queda permitido solo en `notifications/channels/webpush.py` (ajusta la regla de S10-D1 en `test_third_party_confinement.py`; `aiohttp` sigue sin importadores). Un 3xx sale `refused`.
- `VAPID_PRIVATE_KEY` solo en `worker` y `tools`; el api arranca con `VAPID_PUBLIC_KEY` sola. La regla «las tres o ninguna» rige en el arranque del worker cuando `push.enabled`. `vapid-keys --out <archivo>` crea el archivo con `O_EXCL` y modo 600; no imprime la privada.
- `urllib3`, `requests`, `pywebpush` y `py_vapid` fijos en WARNING en `core/logging.py` aunque `LOG_LEVEL` sea DEBUG; `webpush.py` captura todo, traduce y relanza `from None` sin `exc_info`; `verbose=False`.
- La `url` del push la arma el servidor de una lista fija (`/mi`, `/mi/progreso`, `/mi/avisos`), nunca la plantilla.

**S10-D39 · Intervalo del envío push por consola (S10-P16; S10-D4; L-5).** Como en el blueprint (sección `channels`, cota 60 a 3.600, `update_section` conserva el valor, `push-interval`, puerta con TTL de 30 s). Se suma: el worker valida lo leído con la misma cota; un valor fuera de cota (edición directa en la base) se trata como 300 y alerta una vez (`push_interval_invalid`).

**S10-D40 · Tic del worker y candado (S10-P17).** Como en el blueprint: `push_tick` cada 30 s, `should_send_push`, `worker/push.py`, candado de pasada `pg_try_advisory_xact_lock(4_270_011, 0)`, sin `claim_run`, alerta tras tres fallos, el job de las 07:00 drena también `push`. La clave del candado se confirma libre en el Rojo de D7 (`grep -rn "4_270_0" api/src`).

**S10-D41 · Reglas y plantillas (S10-P19; L-3).** Como en el blueprint (`0051`, `VARIABLES_BY_TRIGGER`, `seed-notifications`). Se suma: `VARIABLES_BY_TRIGGER` no admite nunca un campo cifrado ni una medida, con prueba pura que lo fija.

**S10-D42 · Aviso de récord (S10-P18).** Como en el blueprint: `athletes` emite fuera de su savepoint, `PersonalRecordSet.restored`, `PersonalRecordInvalidated`, `notifications/records.py` con handler blando, `record_notice`, arista `(notifications, athletes)`, `target_date = today_bogota()`.

**S10-D43 · Cubetas (S10-P21; M-9; M-10).** Ocho cubetas por usuario y ocho variables: `portal-read` (120/min), `portal-write` (20/min), `portal-write-day` (200/día), `portal-reveal` (10/min), `portal-reveal-day` (100/día), `portal-receipt` (10/min), `portal-receipt-day` (50/día) y `password-change` (5 cada 15 min; `USER_PASSWORD_CHANGE_LIMIT_PER_15MIN`). Quedan 36 cubetas y 35 variables `USER_*`. La revisión de seguridad decía 35 cubetas porque no contó `password-change`. EP-26 no suma ninguna.

**S10-D44 · Partición de archivos al borde de 800 líneas (S10-P22; S10-C7).** Como en el blueprint del portal. `core/config.py` (753): las reglas puras de VAPID van en `core/config_portal.py`; si al llegar K3 pasa de 780, los campos de cifrado salen a `core/config_crypto.py` y `config.py` los reexporta. `PRIVATE_HELPERS`: `auth` suma `member_port`, `login_email` y `portal_accounts`; `members` suma `own` y `push`; `results` suma `submit` y `validate`; `notifications` suma `sending_email`, `sending_push` y `records`; `portal` nace con `summary`.

**S10-D45 · Service worker, manifiesto y Nginx (S10-P23; S10-D16; L-4).** Como en el blueprint. Se suma: `location = /sw.js` con CSP propia (`default-src 'none'; img-src 'self'`), `X-Content-Type-Options: nosniff` y tipo `text/javascript`; la prueba de `sw.js` prohíbe `importScripts` y `fetch`, y rechaza `//x`, `https://x` y `javascript:` en `notificationclick`. El registro solo ocurre en el portal y tras el gesto del socio. Si el icono de la notificación no carga con esa CSP, lo decide el E2E de F5 y se anota.

**S10-D46 · Diseño contra plan (S10-P24).** Como en el blueprint: `LoadMore`, chips de año, los DESIGN-GAP listados con fila en `BRECHAS.md` y dueño «posterior a v1.0». Los pagos anulados se muestran (S10-D13), con `// DESIGN-GAP:` en `PortalPayments`.

**S10-D47 · Documentos (S10-P25; S10-C23).** Lista de W0-1 (sección 2). Cada slice corrige en su checkpoint lo que depende de su código.

**S10-D48 · Envoltura ML-KEM: HPKE y formato `apxk1` autenticado (S10-C3, S10-C4; H-1). Irreversible; se congela en K0.**
- Suite `hpke.Suite(KEM.MLKEM768, KDF.HKDF_SHA256, AEAD.AES_256_GCM)`, modo base, de `cryptography`. Sin `liboqs`.
- `wrapped_material = b"apxk1" || enc || ct || tag`: 5 + 1.088 + 48 + 32 = **1.173 bytes** fijos.
- `info = b"apx-dek-wrap-kem-v1\n" + key_id + b"\n" + kem_id` (los dos UUID en minúsculas, ASCII): ata la envoltura a la fila de la DEK y a la fila `kem`.
- `tag = HMAC-SHA-256(K_auth, info || enc || ct)`, con `K_auth = HKDF-SHA-256(semilla, info = b"apx-dek-wrap-auth-v1")`.
- `kem_open` comprueba la etiqueta con `hmac.compare_digest` ANTES de desencapsular. Todo fallo (prefijo, largo, etiqueta, `InvalidTag`) da el mismo `CryptoError("unwrap_failed", ...)`.
- Propiedad que se escribe en el ADR-009: una envoltura solo la produce quien puede abrir la semilla. Se renuncia a «envolver sin el custodio».
- El vector del anexo A del blueprint queda anulado; K0 genera el nuevo.
- El blob de datos `apx1.` no cambia.

**S10-D49 · Vocabulario y columnas de `crypto_keys` (S10-C5; L-10).** Como en el blueprint (`wrap_algorithm` con `A256GCMKW`, `transit-aes256-gcm96`, `ML-KEM-768`, `reference`; `wrap_key_id`; constantes `WRAP_ALGORITHMS`, `DEK_PURPOSES`, `WRAPPED_PURPOSES`). `ck_crypto_keys_wrap_shape` (en `0056`) usa `length(wrapped_material) = 1173` y, por L-10, cubre también las clásicas: `A256GCMKW` empieza por `apxw1` y `transit-aes256-gcm96` por `vault:v`. El Rojo de K1 cuenta con grep las pruebas y factorías que insertan `CryptoKey` con material sin prefijo real y las migra antes de K2.

**S10-D50 · Fila `kem` (S10-C6; M-11).** Como en el blueprint (`purpose = 'kem'`, clase `key.wrap`, `init-keys --data-class key.wrap --as <admin>`, sin rotación en v1.0). Cambio: la semilla NO es una `LoadedKey`. El keyring guarda de la `kem` solo `id` y pública; `Unwrapper` abre la semilla bajo demanda (arranque, `ensure_loaded`, sellado de una DEK nueva), en `bytearray`, y la pone en ceros al terminar cada operación.

**S10-D51 · `CRYPTO_WRAP_ALG` (S10-C7; S10-D18).** Como en el blueprint: `Literal["classic", "ML-KEM-768"] = "classic"`; solo afecta a las DEK nuevas; sin `kem` activa falla cerrado con `kem_missing`; declarada en `api` y `tools`, no en `worker`; la línea fija del `rollback-<fecha>.txt`.

**S10-D52 · Un solo adaptador de envoltura (S10-C8; H-1).** Como en el blueprint (`kem.py`, `envelope.py`, `Unwrapper`, los seis sitios que lo usan), con: `kem_seal(seed, dek, key_id, kem_id)` recibe la semilla y deriva de ella la pública con la que encapsula; nunca confía en la columna `public_key`. `KemEnvelope` recibe `seed_loader`, no la pública. Una fila `apxk1` cuya etiqueta no verifica no entra al keyring y deja `alert("kem_wrap_rejected")` sin ids.

**S10-D53 · Comandos de custodia con filas ML-KEM (S10-C10).** Como en el blueprint.

**S10-D54 · `rewrap-keys` (S10-C9; S10-D3; S10-D20).** Como en el blueprint: firma, seis comprobaciones en orden (guarda de base primero, antes de cargar llaves), `snapshot="if_openbao"`, una transacción por llave con verificación antes del `UPDATE`, reanudable sin bandera, `--max-keys`, `--status`, `--dry-run`, `--to classic`. La verificación previa al `UPDATE` incluye la etiqueta de H-1.

**S10-D55 · Firma por clase, algoritmo y material (S10-C11, C12, C13; M-12; L-11; L-12).** Como en el blueprint (`sign_keys.py`, `sign_key_ref(data_class)`, ML-DSA-65 puro con contexto vacío, `--algorithm Ed25519` explícito si Transit no interopera, llave Transit `apex-sign-backup`), con:
- La llave ML-DSA local vive SIEMPRE en `sign/sign-mldsa65.key`, ruta fija bajo la raíz del volumen (no derivada de la variable); `--migrate-layout --reverse` no la mueve; `signing_key_exposed` detecta cualquier `sign-*.key`.
- Prueba de texto sobre `infra/openbao/`: `apex-api.hcl` no nombra `apex-sign-backup`; la llave se crea con `exportable=false` y `allow_plaintext_backup=false`; la guía dice que `--reissue-tokens` cambia TODOS los tokens y obliga a recrear api, worker y tools.
- `init_keys_files` comprueba que las dos semillas difieren; `init-keys --data-class backup.signature` se autoverifica contra la pública de la fila antes de confirmar.

**S10-D56 · Firma de respaldos por el bus (S10-C14 a C17; S10-D5; S10-D17; L-8).** Como en el blueprint (`crypto.backup_signatures` append-only, `core/backup_sign.py`, job `backup_sign` antes de `backup_check`, `firma_bus`, `sign-backup` y `verify-backup` con códigos 0, 1 y 3), con: el único pasa a `uq_backup_signatures_sha256_key (manifest_sha256, key_id)`; si ya hay fila para el digest, `sign_manifest` la verifica y, si no verifica, alerta `backup_bus_signature_invalid` y firma con la llave activa si es otra. La firma del respaldo N queda dentro del respaldo N+1: tras restaurar N, `verify-backup` responde 3 para N y eso es lo esperado (corrige la demo 5 de `SPRINT-10.md`).

**S10-D57 · CBOM CycloneDX (S10-C20; L-9).** Como en el blueprint. El CLI `cbom` exige `--as` de un admin con `ENV=production`.

**S10-D58 · Llenado, guarda y relleno de `wrap_algorithm` (S10-C18; S10-D6).** Como en el blueprint, con los números `0054` a `0057`. Excepción a la regla de datos 8 anotada en `CLAUDE.md` en K1.

**S10-D59 · ADR (S10-C19, renumerado).** `ADR-008-firma-de-respaldos-por-el-bus.md` (G2) y `ADR-009-envoltura-ml-kem-de-las-dek.md` (K0, con el vector). Se intercambian los números del blueprint porque la firma se escribe antes y `test_adr_docs.py` cuenta en orden. `ADR-002` cambia en K2 (sección «1 ter», ML-DSA-65 en uso, `oqs` sigue prohibido). Las menciones a «ADR-008» en la revisión de seguridad (H-1) se leen como ADR-009.

**S10-D60 · Deuda S10-D10 y front de cripto (S10-C21, S10-C22).** Como en el blueprint: `prod-smoke.sh --provider openbao` deja el api en OpenBao y corre `openbao-api-smoke.sh`; menú del CBOM, columna «Envoltura», etiquetas.

**S10-D61 · Los doce LOW, con destino. Ninguno queda sin número.**
- L-1 → A3, se corrige (S10-D28). L-2 → D2, se corrige (S10-D36). L-3 → D5, D6 y W0-4, se corrige (S10-D38, D41, D45). L-4 → W0-4, se corrige (S10-D45). L-5 → D7, se corrige (S10-D39). L-6 → B4 y guía, se corrige (S10-D31).
- L-7 → C2, se corrige en lo que el modelo permite y el residual se acepta con este número (S10-D32).
- L-8 → G2, se corrige (S10-D56). L-9 → Q1, se corrige (S10-D57). L-10 → K1 y K2, se corrige (S10-D49). L-11 → G1, se corrige (S10-D55). L-12 → G1, se corrige (S10-D55).
- Residual del riesgo 2 del blueprint del portal («`pywebpush` sigue redirecciones»): ya no se acepta; lo cierra S10-D38.

**S10-D62 · Preguntas E de los blueprints: dónde se resuelven.** Portal: E1 → B4 y D1 (Rojo); E2 → B4; E3 y E4 → B1 y B2; E5 → W0-4; E6 → D1; E7 → A1 (P-MIG 8) y W0-2 (conteos); E8 → D8. Cripto: E1, E2 y E3 → W0-5; E4 y E10 → K1; E5 → K1; E6 → X1; E7 → resuelta por la revisión (`--reissue-tokens` reaplica políticas); E8 → G2 (`grep` de claves de candado); E9 → Q1; E11 → R1; E12 → F8. Cada respuesta va al cuaderno; si contradice este plan, se para ese slice y se corrige el plan antes del Verde.

**S10-D63 · Proceso.** Gates con los nombres reales (convención 3); paradas 1 a 9; modelos por agente; el push de la rama, de `main` y de la etiqueta lo hace el orquestador al cierre (S9-D41, ya en `CLAUDE.md`); `apex-ensayo` sin tocar; los `dian-*` se dejan como estén (el usuario los volvió a arrancar el 2026-11-19 y pidió no tocarlos).

## 2. Waves y slices

Orden: W0-1 a W0-5 · A1 a A4, B1 a B4 · C1 a C3 · D1 a D8 · Q1, G1 a G3 · K0 a K4, R1, R2 · X1, X2 · F1 a F4 · F5 a F8 · V1 a V9. Los slices de backend van en serie en el árbol principal. El front va en su worktree y cada F puede empezar cuando sus dependencias tienen checkpoint; se integra con `--ff-only` sin un slice de backend a medias. Las rutas `tests/...` son relativas a `api/`.

«Rojo esperado» dice por qué falla cada grupo antes del Verde; el conteo exacto y el motivo de cada prueba van al cuaderno.

### Wave 0 (5 slices)

#### S10-W0-1 · Documentos y decisiones (C1; S10-D47)
1. Archivos: `DECISIONES.md` (S10-D23 a D63); `SPRINT-10.md` (migraciones `0045` a `0057`, rutas reales, sin `liboqs` en Wave 0, demo 5 según S10-D56, waves de este plan); BREAKDOWN de EP-25 y EP-26; T-DOC de US-185 a US-199 (lista de S10-P25 y S10-C23, más: US-185 con el correo cifrado; US-188 con el anulado sin recibo; US-190 con el descarte de lista cerrada; US-192 con el 204 y el documento enmascarado; US-194 con la privada VAPID fuera del api; US-198 con 1.173 bytes y la etiqueta); `ROUTES.md`; `BRECHAS.md` (17.4 con dueño «posterior a v1.0», S10-D7; los DESIGN-GAP de S10-D46); `03_context_map.md`; `05_service_design.md`; `CLAUDE.md` (stack sin `liboqs-python`; lo que no depende de código); cuaderno `docs/scratch/sprint-10.md`.
2. Rojo y Verde: no aplica. `security-reviewer` sobre las decisiones y las T-DOC.
3. Gate: `bash scripts/workflow/slice-gate.sh architecture`.
4. Depende de: nada. Agentes: Haiku escribe, Fable revisa.

#### S10-W0-2 · Cubetas, `VAPID_*`, catálogos y línea base (C7; S10-D43, S10-D38; M-7, M-9, M-10)
1. Archivos: `core/config.py`, `core/config_portal.py` (nuevo), `core/ratelimit.py`, `core/logging.py` (los cuatro loggers de terceros en WARNING), `.env.example`, `infra/compose.yml` (pública en `api`; las tres en `worker` y `tools`), `.github/workflows/ci.yml`.
2. Rojo:
   - `tests/architecture/test_user_limits_catalog.py`: 36 cubetas, 35 variables, las ocho en `CLAVES_SIN_RUTA_TODAVIA`. Rojo esperado: afirmación de conjunto.
   - `tests/core/test_config_portal.py`: el api arranca con la pública sola; el worker con push encendido y sin alguna de las tres falla nombrando la variable y nunca el valor; `VAPID_SUBJECT` con forma. Rojo esperado: `ImportError` de `config_portal`.
   - `tests/core/test_env_example.py`, `tests/core/test_ratelimit.py`, `tests/core/test_config.py`, `tests/architecture/test_worker_notify_env.py`, `tests/architecture/test_settings_no_secrets.py`; `tests/core/test_logging_third_party.py` (con `LOG_LEVEL=DEBUG`, `urllib3` sigue en WARNING). Antes: `grep -rn "== 28\|== 27\|28 cubetas\|27 variables" api/tests`.
   - `bash scripts/ci/test_compose_config.sh`: `VAPID_PRIVATE_KEY` no está en `api`.
3. Línea base al cuaderno antes del Verde: `tests/architecture`, suite completa del api, `mypy`, vitest (referencia de v0.6.0: 12.312 y 103 omitidas; 5.034 en 278 archivos; 72 de `stack`; 219 de `preview`).
4. Gate: `slice-gate.sh core/config tests/core/test_config.py tests/core/test_config_portal.py` (no sellante); sello `slice-gate.sh core/ratelimit tests/core/test_ratelimit.py tests/core/test_env_example.py tests/core/test_logging_third_party.py`.
5. Depende de: W0-1. P-REBUILD 1. Agentes: por defecto.

#### S10-W0-3 · `require_member` y prueba de arquitectura de `/me` (C6; S10-D27)
1. Archivos: `core/security.py` (`MemberSession`, `require_member`, `OwnerDep`, `route_has_member_owner`); `tests/architecture/_routes.py` (nuevo).
2. Rojo:
   - `tests/architecture/test_me_routes_owner_only.py` (nueva): app sintética (ruta `/me/x` sin `require_member`, con parámetro o campo `member_id`, o cuerpo sin `extra="forbid"`: falla); app real (toda ruta bajo `/api/v1/me` con la marca y roles `{member}`); el conjunto de rutas que admiten `member`; `ME_ROUTES` vacía. Rojo esperado: `AttributeError` de `route_has_member_owner`.
   - `tests/core/test_require_member.py`: 401 sin `member_id`, 403 a admin y coach, 403 `password_change_required`, marcas, y que `member_id` sale del `Principal` y no del claim (token con claim alterado y firma válida de prueba).
3. Gate: `slice-gate.sh core/security tests/core/test_require_member.py`.
4. Depende de: W0-2.

#### S10-W0-4 · `sw.js`, manifiesto y Nginx (US-194, parte de infraestructura; S10-D45; L-3, L-4, M-10)
1. Archivos: `web/public/sw.js`, `web/public/manifest.webmanifest`, `web/index.html`, `infra/nginx/default.conf`, `scripts/ci/test_nginx_conf.sh`, `web/tests/unit/sw.test.ts`, `web/tests/e2e/preview/csp.spec.ts`.
2. Rojo:
   - `bash scripts/ci/test_nginx_conf.sh`: los dos `location` con sus cabeceras, la CSP propia de `sw.js`, `worker-src` y `manifest-src`, y `location = /api/v1/me/password` con `auth-zone`. Rojo esperado: aserciones nuevas sin bloque.
   - `web/tests/unit/sw.test.ts`: maneja `push` y `notificationclick`; no registra `fetch` ni usa `importScripts`; rechaza `//x`, `https://x` y `javascript:`. Rojo esperado: el archivo no existe.
3. Gate: `bash scripts/ci/test_nginx_conf.sh` y sello `slice-gate.sh web/app tests/unit/sw.test.ts`. P-REBUILD 3.
4. Depende de: nada (va tras W0-3 por la regla de una carpeta). Agentes: DevOps y front (Sonnet).

#### S10-W0-5 · Sondas del cripto (C9; S10-D48, S10-D55, S10-D58)
Rojo y Verde en uno: son pruebas que fijan supuestos; no cambian código de producto.
1. `tests/crypto/test_pq_primitives.py`: HPKE con ML-KEM-768 ida y vuelta (1.136 bytes de `enc || ct`), `info` distinto no abre; HKDF y HMAC de la etiqueta; ML-DSA-65 firma y verifica (3.309 y 1.952 bytes). Corre también dentro de la imagen (`docker run --network none`) en V1.
2. `tests/migrations/test_deferred_guard_alter.py`: sobre `apex_test` con filas `local`, `openbao` y `sign`: un `UPDATE` seguido de `ALTER TABLE` falla con eventos diferidos pendientes y pasa con `SET CONSTRAINTS ... IMMEDIATE`.
3. Sonda de Transit: en un OpenBao desechable del perfil `openbao` de desarrollo (nunca el del stack `apex`), crear `type=mldsa-65`, firmar y verificar EN PROCESO con `MLDSA65PublicKey.verify`; anotar en `DECISIONES.md` la grafía del tipo y la forma de `public_key` y de `signature`. En rojo: parada 9.
4. Gate: `slice-gate.sh crypto tests/crypto/test_pq_primitives.py tests/migrations/test_deferred_guard_alter.py`.
5. Depende de: W0-1. Agentes: QA (Sonnet); `security-reviewer`.

**Cierre de Wave 0:** P-GATES; P-REBUILD 1 a 3; `wave0-gate.sh`; smoke 8181; `drop_caches`.

### Wave 3a (8 slices): cuenta, autorización y lecturas (Bloques A y B)

#### S10-A1 · Puerto `MemberPort` e índice único por socio (US-185, primera parte; `0045`; S10-D25)
1. Paso 0. Volcado `sprint-10-antes-0045.dump`.
2. Archivos: crear `migrations/versions/0045_auth_users_member_unique.py` y `auth/member_port.py`; modificar `auth/{service,sessions}.py` (`revoke_sessions_for_member`), `members/{contact,service}.py`, `tests/architecture/_imports.py`.
3. Rojo:
   - `tests/migrations/test_0045_auth_users_member_unique.py`: dos cuentas `member` vivas del mismo socio chocan; una borrada no cuenta. Rojo esperado: el índice no existe. Además P-MIG 8 (pruebas que fijen `0044` como cabeza).
   - `tests/members/test_account_port.py`: `login_email` devuelve el correo con una fila `reveal` de propósito `auth_link`; socio de baja: `exists = False`; `is_alive`. Rojo esperado: `NotImplementedError`.
   - `tests/auth/test_member_port.py`: sin puerto falla cerrado; el `repr` no muestra el correo.
   - `tests/auth/test_revoke_for_member.py`: revoca los refresh y fija `tokens_valid_after`.
   - Arquitectura: `test_service_import_graph.py` (arista `(members, auth)`, en subproceso limpio), `test_gates_registered.py`, `test_contact_callers.py` (prueba gemela).
4. Gate: `slice-gate.sh members tests/members/test_account_port.py` (no sellante); sello `slice-gate.sh auth tests/auth/test_member_port.py tests/auth/test_revoke_for_member.py tests/migrations/test_0045_auth_users_member_unique.py`.
5. Depende de: W0-3. Revisión: `security-reviewer` y `database-reviewer`.

#### S10-A2 · Correo de acceso cifrado (S10-D22, S10-D26; H-2; `0046`)
1. Paso 0.
2. Archivos: crear `0046_auth_users_login_cipher.py` y `auth/login_email.py`; modificar `core/crypto/registry.py`, `auth/{models,sessions,links,users,schemas,service,rules}.py`, `infra/db/grants.sql`, `audit/diff.py`, `tests/conftest.py`, `tests/factories` (usuario `member` con blob real), `_imports.py`, `web/src/features/system` (lista de usuarios tolera `email` nulo), `docs/openapi.json`.
3. Rojo:
   - `tests/migrations/test_0046_auth_users_login_cipher.py`: forma de `ck_users_login_shape`; único por índice; `upgrade` aborta con una fila `member` previa; `downgrade` aborta con una cuenta `member`. Rojo esperado: columnas ausentes.
   - `tests/migrations/test_db_grants.py` y `test_api_role_paths.py`: `apex_api` actualiza `email_cipher` y `email_idx`.
   - `tests/auth/test_login_email.py`: `seal` y `find_member_user`; `aad` de otro usuario no abre; la puerta solo admite los dos propósitos. Rojo esperado: `NotImplementedError`.
   - `tests/auth/test_login_member.py`: un socio entra por índice; el personal sigue entrando por `email`; con el keyring sin cargar, el personal entra y un correo de socio responde como credenciales inválidas, sin el correo en el log.
   - `tests/auth/test_forgot_member.py`: 204 siempre; el correo sale descifrado con `auth_link` en segundo plano.
   - `tests/auth/test_users_list_members.py`: la lista excluye `member` por defecto; con `role=member` no hay correos; `q` parcial no encuentra; un correo completo sí; cero filas `decrypt`.
   - `tests/auth/test_me_member_email.py`: `GET /auth/me` de un socio trae su correo y deja una fila `decrypt`.
   - `tests/crypto/test_boot_data_classes.py` (la clase nueva nace al arrancar); arquitectura: `test_reveal_single_door.py` (cuatro puertas), `test_crypto_bus_importers.py`, `test_no_plaintext_at_rest.py`, `test_events_without_pii.py`, `test_no_sensitive_in_logs.py`.
4. Gate: `slice-gate.sh crypto tests/crypto/test_boot_data_classes.py` (no sellante); sello `slice-gate.sh auth tests/auth/test_login_email.py tests/auth/test_login_member.py tests/auth/test_forgot_member.py tests/auth/test_users_list_members.py tests/auth/test_me_member_email.py tests/migrations/test_0046_auth_users_login_cipher.py tests/migrations/test_db_grants.py`.
5. Depende de: A1. Revisión: `security-reviewer` y `database-reviewer`.

#### S10-A3 · Cuenta de portal (US-185; S10-D28; L-1)
1. Archivos: crear `auth/portal_accounts.py`; modificar `auth/{service,router,schemas,exceptions}.py`, `_imports.py`, `web/src/core/api/errorCodes.ts`.
2. Rojo:
   - `tests/auth/test_portal_account_service.py`: crea la cuenta `member` sin hash, con el correo cifrado y token `activate`; una fila `reveal` con `auth_link` y solo el correo; 404 de baja; 422 sin correo; 409 con `existing_id`; 409 `email_taken` contra un correo del personal y contra otro socio; carrera de dos altas resuelta por el índice; `email_sent` falso con el canal apagado; `activation_url` nulo cuando el correo salió; el enlace no aparece en logs; `auth.users.email` queda nulo. Rojo esperado: `NotImplementedError`.
   - `tests/auth/test_router_portal_account.py` (solo admin, cubetas, `no-store`), `tests/auth/test_portal_account_status.py` (cuatro estados); arquitectura: `test_auth_routes.py`, `test_error_codes_per_route.py`.
3. Gate: `slice-gate.sh auth tests/auth/test_portal_account_service.py tests/auth/test_router_portal_account.py tests/auth/test_portal_account_status.py`.
4. Depende de: A2.

#### S10-A4 · Sesión del socio y alias de contraseña (US-186; US-192 CA7; S10-D27; M-1, M-10)
1. Archivos: `auth/{sessions,router,users,links}.py`, `members/service.py` (la baja llama a `revoke_sessions_for_member`).
2. Rojo:
   - `tests/auth/test_member_principal.py`: socio de baja: 401 en `/auth/me` y en `/me/password`; `login` como credenciales inválidas sin contar fallo; baja con sesión abierta: `refresh` 401 y cookie borrada; reactivar no revive la sesión vieja; `reset` y `activate` con el socio de baja consumen el token sin sesión; sin puerto falla cerrado. Rojo esperado: el socio de baja sigue entrando.
   - `tests/auth/test_router_me_password.py`: mismo efecto que `/auth/me/password`; admin y coach 403; sexto intento en 15 minutos 429 desde otra IP.
   - `tests/architecture/test_member_forbidden_in_panel.py` (nueva, viva), `test_me_routes_owner_only.py` (`ME_ROUTES` con una ruta), `test_kiosk_routes.py` (12), `test_user_limits_catalog.py` (`password-change` sale de las claves sin ruta).
3. Gate: `slice-gate.sh members` (no sellante, sin lista); sello `slice-gate.sh auth tests/auth/test_member_principal.py tests/auth/test_router_me_password.py`.
4. Depende de: A3.

#### S10-B1 · Inicio y WOD de hoy (US-187; S10-D29, S10-D30)
1. Archivos: crear `modules/portal/{__init__,router,schemas,service,summary}.py` y `tests/portal/{conftest,test_idor}.py`; modificar `main.MODULES`, `memberships/{queries,service,schemas}.py`, `results/{reads,service}.py`.
2. Rojo: `tests/portal/test_summary_pure.py`, `tests/portal/test_summary_service.py` (a lo sumo ocho consultas), `tests/portal/test_router_summary.py`, `tests/memberships/test_current_and_future.py`, `tests/results/test_member_result_for_wod.py`, `tests/portal/test_idor.py` (dos socios; parametrizada sobre `ME_ROUTES`); arquitectura: aristas de `portal`, `test_read_modules.py`, `test_no_store_routes.py`, `tests/architecture/test_portal_schemas_clean.py` (nueva). Rojo esperado: `ImportError` del módulo y 404 de las rutas.
3. Gate: `slice-gate.sh memberships tests/memberships/test_current_and_future.py` y `slice-gate.sh results tests/results/test_member_result_for_wod.py` (no sellantes); sello `slice-gate.sh portal tests/portal/test_summary_pure.py tests/portal/test_summary_service.py tests/portal/test_router_summary.py tests/portal/test_idor.py`.
4. Depende de: A4.

#### S10-B2 · Pagos y recibo (US-188; S10-D30; M-4, M-9)
1. Archivos: `payments/{service,queries,schemas}.py`, `portal/{router,schemas,service}.py`.
2. Rojo: `tests/payments/test_receipt_for_member.py` (propio: PDF y una fila `download`; ajeno: `PaymentNotFound` y cero filas; anulado propio: 404 y cero filas), `tests/payments/test_list_year.py`, `tests/portal/test_router_payments.py` (sin `void_reason` ni `registered_by*`; cubetas por minuto y por día), `test_idor.py`. Rojo esperado: función inexistente.
3. Gate: `slice-gate.sh payments tests/payments/test_receipt_for_member.py tests/payments/test_list_year.py` (no sellante); sello `slice-gate.sh portal tests/portal/test_router_payments.py tests/portal/test_idor.py`.
4. Depende de: B1.

#### S10-B3 · Progreso: récords, RMs y benchmarks (US-191 CA1)
1. Archivos: `portal/{router,schemas,service}.py`.
2. Rojo: `tests/portal/test_router_progress.py` (cuatro rutas; sin `recorded_by*`; 404 de benchmark; cero filas en `crypto_ops`), `test_idor.py`. Rojo esperado: 404 de ruta.
3. Gate: `slice-gate.sh portal tests/portal/test_router_progress.py tests/portal/test_idor.py`.
4. Depende de: B1.

#### S10-B4 · Medidas en claro (US-191 CA2 a CA4; S10-D31; M-9, L-6)
1. Archivos: `athletes/{metrics,schemas,service,exceptions}.py`, `audit/diff.py`, `portal/{router,schemas,service}.py`, `docs/operacion/portal.md` (nueva).
2. Rojo: `tests/athletes/test_metrics_revealed.py` (UNA fila `decrypt` con `count` y UNA `reveal` por petición, sin valores; página vacía audita con 0; tope 50; 503 sellado), `tests/athletes/test_own_metric_per_day.py` (segunda medida propia del día 409; la del coach no cuenta), `tests/portal/test_router_metrics.py` (alta solo con peso y notas; `height_cm` 422; 409 `consent_required`; `recorded_by_me`; cubetas), arquitectura: `test_reveal_single_door.py` (sin puerta nueva en `athletes`), `test_crypto_bus_importers.py`, `test_list_rows_without_sensitive_fields.py`. Rojo esperado: `NotImplementedError`.
3. Gate: `slice-gate.sh portal tests/portal/test_router_metrics.py` (no sellante); sello `slice-gate.sh athletes tests/athletes/test_metrics_revealed.py tests/athletes/test_own_metric_per_day.py`.
4. Depende de: B1.

**Cierre de Wave 3a:** P-GATES; P-REBUILD 4; smoke con un GET con rol de cada ruta nueva; `drop_caches`.

### Wave 3b (3 slices): resultados del socio (Bloque C)

#### S10-C1 · Envío del socio (US-189; `0047`; S10-D32)
1. Paso 0.
2. Archivos: crear `0047_results_source_portal.py` y `results/submit.py`; modificar `results/{models,schemas,rules,service}.py`, `portal/{router,schemas,service}.py`, `web/src` (enumeración `source` si Zod la valida, mismo checkpoint).
3. Rojo: `tests/migrations/test_0047_results_source_portal.py` (CHECK; la guarda sigue impidiendo cambiar `source`), `tests/results/test_can_submit_pure.py`, `tests/results/test_submit_service.py` (nace `pending`, origen `portal`; 409 con vigente; 422 fuera de ventana; emite solo `WodResultRecorded`; no deriva récords; no aparece en leaderboard, TV ni `member_marks`), `tests/portal/test_router_results.py`, `test_idor.py`. Rojo esperado: CHECK rechaza `portal`; `NotImplementedError`.
4. Gate: `slice-gate.sh portal tests/portal/test_router_results.py` (no sellante); sello `slice-gate.sh results tests/results/test_can_submit_pure.py tests/results/test_submit_service.py tests/migrations/test_0047_results_source_portal.py`.
5. Depende de: A4.

#### S10-C2 · Validar y descartar (US-190; `0048`; S10-D32, S10-D34; M-5, L-7)
1. Paso 0.
2. Archivos: crear `0048_results_reject.py` y `results/validate.py`; modificar `results/{models,rules,reads,router,schemas,service,exceptions}.py`, `wods/{probe,programming,schemas}.py`, `infra/db/grants.sql`, `portal/{schemas,service}.py` (`status = "rejected"` y `reject_reason`).
3. Rojo:
   - `tests/migrations/test_0048_results_reject.py`: los tres CHECK; el descarte solo de un `pending` vigente de origen `portal`; no se reescribe; una fila descartada no exige sucesor; una apagada sin descarte sí; `downgrade` aborta con descartes. Rojo esperado: `require_successor` rechaza el descarte.
   - `tests/migrations/test_db_grants.py` y `test_api_role_paths.py`: las cinco columnas para `apex_api`; `source` no.
   - `tests/results/test_can_validate_pure.py`, `tests/results/test_validate_service.py` (corre como `apex_api`; `WodResultValidated` una vez; deriva el RM con el validador como actor; un fallo forzado en `athletes` no revierte; 409 al repetir; coach con el mismo `member_id` 403).
   - `tests/results/test_reject_service.py`: cada motivo de la lista; texto libre 422; el socio puede reenviar; 409 si no es `pending` del portal; el motivo no está en eventos ni logs.
   - `tests/results/test_router_validate.py`, `tests/results/test_pending_list.py`, `tests/wods/test_pending_count.py`, `tests/portal/test_router_results.py` (descartado visible sin quién), `test_kiosk_routes.py`.
4. Gate: `slice-gate.sh wods tests/wods/test_pending_count.py` (no sellante); sello `slice-gate.sh results tests/results/test_can_validate_pure.py tests/results/test_validate_service.py tests/results/test_reject_service.py tests/results/test_router_validate.py tests/results/test_pending_list.py tests/migrations/test_0048_results_reject.py tests/migrations/test_db_grants.py tests/portal/test_router_results.py`. `restart worker`.
5. Depende de: C1.

#### S10-C3 · Tablet y quiosco frente a un `pending` (S10-D33)
1. Archivos: `results/record.py`.
2. Rojo: `tests/results/test_replace_pending.py` (escritorio y quiosco reemplazan un `pending` del portal; orden `Superseded`, `Recorded`, `Validated`; un `pending` no del portal conserva las reglas); `tests/results/test_correct_service.py` intacta. Rojo esperado: 409 o 403 de las reglas de hoy.
3. Gate: `slice-gate.sh results tests/results/test_replace_pending.py tests/results/test_correct_service.py`.
4. Depende de: C2.

**Cierre de Wave 3b:** P-GATES; P-REBUILD 4; smoke; `drop_caches`.

### Wave 3c (8 slices): datos, canales y push (Bloque D)

#### S10-D1 · Mis datos (US-192; S10-D35; M-2, M-3, M-9)
1. Archivos: crear `members/own.py`; modificar `members/{rules,schemas,service,changes}.py`, `audit/diff.py`, `portal/{router,schemas,service}.py`.
2. Rojo: `tests/members/test_own_fields_pure.py` (la lista es exactamente tres campos; `data_consent`, `document`, `document_type`, `birth_date`, nombres y `sex` no están), `tests/members/test_own_service.py` (`update_own` con cada campo prohibido forzado: rechazo sin `UPDATE`; recifra y reindexa; sin cambio no escribe), `tests/portal/test_router_me.py` (campos prohibidos 422; `PATCH` 204; el cuerpo de `GET /me` no trae el documento completo y no hay `decrypt` de `member.document`; cubetas), `test_reveal_single_door.py`, `test_idor.py`. Rojo esperado: `NotImplementedError`.
3. Gate: `slice-gate.sh portal tests/portal/test_router_me.py` (no sellante); sello `slice-gate.sh members tests/members/test_own_fields_pure.py tests/members/test_own_service.py`.
4. Depende de: A4.

#### S10-D2 · Suscripciones push (US-194, primera parte; `0049`; S10-D36; M-6, L-2)
1. Paso 0. Volcado `sprint-10-antes-0049.dump`.
2. Archivos: crear `0049_members_push_subscriptions.py` y `members/push.py`; modificar `members/{models,rules,schemas,service}.py`, `infra/db/grants.sql`, `tests/conftest.py`, `tests/factories`, `audit/queries.py`, `portal/{router,schemas,service}.py`, `notifications/service.py` (`vapid_public_key`).
3. Rojo: `tests/members/test_push_endpoint_pure.py` (los siete casos de M-6 y los anfitriones buenos), `tests/members/test_push_service.py` (idempotencia; reemplazo solo con las mismas llaves; otro socio con llaves distintas 409; tope de 10; baja lógica; 409 sin autorización; auditoría sin `endpoint` ni llaves), `tests/portal/test_router_push.py`, `tests/migrations/test_0049_members_push_subscriptions.py`, `test_db_grants.py` (33 clasificadas), `test_worker_role_paths.py`; arquitectura: `test_audited_tables.py`, `test_no_sensitive_in_logs.py`, `test_no_physical_delete.py`, `test_idor.py`. Rojo esperado: tabla ausente; `NotImplementedError`.
4. Gate: `slice-gate.sh portal tests/portal/test_router_push.py` (no sellante); sello `slice-gate.sh members tests/members/test_push_endpoint_pure.py tests/members/test_push_service.py tests/migrations/test_0049_members_push_subscriptions.py tests/migrations/test_db_grants.py`.
5. Depende de: A4.

#### S10-D3 · Canales y avisos del socio (US-193; `0050`; S10-D37)
1. Paso 0.
2. Archivos: crear `0050_channel_prefs_push.py`; modificar `members/{models,rules,channels,schemas}.py`, `notifications/{queries,service}.py`, `portal/{router,schemas,service}.py`.
3. Rojo: `tests/members/test_effective_channels_pure.py`, `tests/members/test_channels_push.py`, `tests/portal/test_router_channels.py`, `tests/portal/test_router_notifications.py` (solo `sent`), `tests/notifications/test_email_off_next_run.py`, `tests/migrations/test_0050_channel_prefs_push.py`. Rojo esperado: CHECK rechaza `push`.
4. Gate: `slice-gate.sh notifications tests/notifications/test_email_off_next_run.py` y `slice-gate.sh portal tests/portal/test_router_channels.py tests/portal/test_router_notifications.py` (no sellantes); sello `slice-gate.sh members tests/members/test_effective_channels_pure.py tests/members/test_channels_push.py tests/migrations/test_0050_channel_prefs_push.py`.
5. Depende de: D2.

#### S10-D4 · Partición del envío (refactor sin cambio de comportamiento; S10-D38, S10-D44)
1. Archivos: crear `notifications/sending_email.py`; modificar `notifications/{sending,sending_queries,service}.py`, `_imports.py`.
2. Rojo: `tests/notifications/test_delivery_port.py` (un `Delivery` doble recorre el motor). Rojo esperado: `ImportError`. Toda la carpeta `tests/notifications` y `tests/worker` sigue en verde sin editar afirmaciones.
3. Gate: `slice-gate.sh worker` (sin lista, no sellante) y sello `slice-gate.sh notifications` (sin lista: corre la carpeta entera).
4. Depende de: nada del portal. `restart worker`.

#### S10-D5 · Reglas, plantillas y canal `push` en la configuración (US-195 CA1; US-194 CA4; `0051`; S10-D41; L-3)
1. Paso 0.
2. Archivos: crear `0051_notif_rules_push_record.py`; modificar `notifications/{models,rules,rules_crud,templates,generate,schemas}.py`, `settings/{schemas,service}.py`.
3. Rojo: `tests/notifications/test_rules_pure.py` (tercera rama; variables por disparador; ninguna variable es un campo cifrado ni una medida), `tests/notifications/test_rule_template_match.py`, `tests/notifications/test_generate_triggers.py`, `tests/settings/test_channels_push.py` (filas viejas validan; el `PATCH` no cambia `send_interval_s`), `tests/migrations/test_0051_notif_rules_push_record.py`. Rojo esperado: CHECK y rama ausentes.
4. Gate: `slice-gate.sh settings tests/settings/test_channels_push.py` (no sellante); sello `slice-gate.sh notifications tests/notifications/test_rules_pure.py tests/notifications/test_rule_template_match.py tests/notifications/test_generate_triggers.py tests/migrations/test_0051_notif_rules_push_record.py`.
5. Depende de: D4.

#### S10-D6 · Canal web push (US-194, segunda parte; `0052`; S10-D1, S10-D38; M-6, M-7, M-8, L-3)
1. Paso 0. Volcado `sprint-10-antes-0052.dump`.
2. Archivos: crear `0052_notifications_record_target.py`, `notifications/channels/webpush.py`, `notifications/sending_push.py`, `core/crypto/vapid.py`, `cli_ops/vapid_keys.py`; modificar `notifications/{models,schemas,queries,service,channels/base}.py`, `worker/jobs/notify.py`, `cli_ops/{__init__,notify}.py`, `api/pyproject.toml`, `api/uv.lock`, `scripts/ci/licenses-exceptions.txt`, `NOTICE`, `CLAUDE.md`, `docs/operacion/push.md` (nueva).
3. Rojo:
   - `tests/notifications/test_map_push_status_pure.py`.
   - `tests/notifications/test_webpush_channel.py` (emisor sustituido): arma el JSON con la `url` de la lista fija; tope de 3.000 bytes; anfitrión no permitido no sale; un 302 hacia `http://169.254.169.254/` no se sigue y sale `refused`; `trust_env` falso; con `LOG_LEVEL=DEBUG` y un fallo de conexión ningún registro contiene la ruta del `endpoint`, las llaves ni el cuerpo; nada en el `repr`.
   - `tests/notifications/test_sending_push.py`: una 410 de dos; todas muertas; 5xx reintenta; `skipped` con su motivo; corre como `apex_worker`; con el keyring sin cargar; dos pasadas no duplican.
   - `tests/worker/test_notify_push.py`, `tests/cli/test_vapid_keys.py` (archivo 600 con `O_EXCL`; la privada no sale por la salida estándar), `tests/migrations/test_0052_notifications_record_target.py` (índices parciales, CHECK `target`, nombre conservado, `downgrade` falla con avisos de récord).
   - Arquitectura: `test_third_party_confinement.py` (`pywebpush` y `requests` solo en `webpush.py`; `aiohttp` sin importadores), `test_banned_imports.py`; `bash scripts/ci/test_licenses.sh`.
   Rojo esperado: `ImportError` de `pywebpush` y de los módulos nuevos.
4. Gate: `slice-gate.sh cli tests/cli/test_vapid_keys.py` y `slice-gate.sh worker tests/worker/test_notify_push.py` (no sellantes); sello `slice-gate.sh notifications tests/notifications/test_map_push_status_pure.py tests/notifications/test_webpush_channel.py tests/notifications/test_sending_push.py tests/migrations/test_0052_notifications_record_target.py`. P-REBUILD 4 (dependencia nueva).
5. Depende de: D2, D3 y D5.

#### S10-D7 · Intervalo por consola y tic del worker (S10-D4, S10-D39, S10-D40; L-5)
1. Archivos: crear `cli_ops/push_interval.py` y `worker/push.py`; modificar `settings/service.py`, `cli_ops/__init__.py`, `worker/{runtime,schedule}.py`.
2. Rojo: `tests/settings/test_push_interval.py` (cotas; sube `version`; auditado; la puerta cachea 30 s; valor fuera de cota en la fila: 300 y una alerta), `tests/cli/test_push_interval.py`, `tests/worker/test_should_send_push_pure.py`, `tests/worker/test_push_tick.py` (apagado no envía; respeta el intervalo; un cambio rige sin reiniciar; no escribe en `worker.job_runs`; candado tomado: sale; tres fallos, una alerta; la parada espera), `tests/architecture/test_worker_boundaries.py`. Rojo esperado: `NotImplementedError`.
3. Gate: `slice-gate.sh settings tests/settings/test_push_interval.py` y `slice-gate.sh cli tests/cli/test_push_interval.py` (no sellantes); sello `slice-gate.sh worker tests/worker/test_should_send_push_pure.py tests/worker/test_push_tick.py`. `restart worker`.
4. Depende de: D6.

#### S10-D8 · Aviso de récord (US-195; S10-D42)
1. Archivos: crear `notifications/records.py`; modificar `athletes/{derive,events,records,reads,service}.py`, `notifications/{service,rules,generate}.py`, `cli_ops/seed_notifications.py`.
2. Rojo: `tests/athletes/test_emit_outside_savepoint.py` (un suscriptor que lanza no borra el récord; `restored=True` solo en la reposición; `PersonalRecordInvalidated`), `tests/notifications/test_record_notice.py` (un aviso `pending` con `record_id` en la misma transacción; el evento dos veces no duplica; sin regla no crea; `skipped` con su motivo; reposición no crea; invalidar cierra el aviso; fallo forzado deja el récord y alerta; base ocupada 503), `tests/notifications/test_record_mark_text_pure.py`, `tests/athletes/test_record_notice_read.py`, `tests/cli/test_seed_notifications.py`, `tests/integration/test_record_push_flow.py` (envío, validación, tic, emisor sustituido: sale un push); arquitectura: arista `(notifications, athletes)`, `test_events_without_pii.py`, `test_handlers_no_new_locks.py`, `test_athletes_handlers_no_locks.py`. Antes: la pregunta E8 (si alguna prueba de `tests/athletes` fija la emisión dentro del savepoint). Rojo esperado: el evento se emite dentro del savepoint y el handler no existe.
3. Gate: `slice-gate.sh athletes` (sin lista, no sellante) y `slice-gate.sh cli tests/cli/test_seed_notifications.py` (no sellante); sello `slice-gate.sh notifications tests/notifications/test_record_notice.py tests/notifications/test_record_mark_text_pure.py tests/integration/test_record_push_flow.py`. `restart worker`.
4. Depende de: D6 y C2.

**Cierre de Wave 3c:** P-GATES; P-REBUILD 2 y 4; smoke; `seed-notifications` dos veces en `apex-db-1`; `drop_caches`.

### Wave 3d (4 slices): CBOM y firma de respaldos

#### S10-Q1 · CBOM CycloneDX (US-197; S10-D57; L-9)
1. Archivos: `core/crypto/cbom_cyclonedx.py`, `core/crypto/router.py`, `cli_ops/cbom.py`, `cli_ops/__init__.py`, `api/pyproject.toml` y `uv.lock` (`jsonschema` en el grupo de desarrollo), `api/tests/fixtures/cyclonedx/`, `NOTICE`, `docs/openapi.json`.
2. Rojo: `tests/crypto/test_cbom_cyclonedx_pure.py` (valida contra el esquema sin red, determinista, mapeo de estado, `bom-ref` UUID), `tests/crypto/test_router_cbom.py` (formato, cabeceras, 422, auditoría), `tests/cli/test_cbom_cli.py` (en producción exige `--as` de un admin), `tests/architecture/test_cbom_no_key_material.py` (dos formatos), `test_third_party_confinement.py` (`jsonschema` sin importadores en `src`). `tests/crypto/test_cbom_pure.py` sigue verde sin editarse. Rojo esperado: `ImportError` y 422 del parámetro.
3. Gate: `slice-gate.sh cli tests/cli/test_cbom_cli.py` (no sellante); sello `slice-gate.sh crypto tests/crypto/test_cbom_cyclonedx_pure.py tests/crypto/test_router_cbom.py tests/crypto/test_cbom_pure.py`.
4. Depende de: nada.

#### S10-G1 · Puerto de firma por clase y ML-DSA-65 (US-196, primera parte; S10-D55; M-12, L-11, L-12)
1. Archivos: `core/crypto/{sign_keys,signature,bus,provider,local_provider,openbao_provider,openbao_wire,sign_rotation,registry,exposure}.py`, `cli_ops/{keys,keys_layout,keys_data_class}.py`, `tests/factories/fake_transit.py`, `infra/openbao/bootstrap.sh` y `policies/`, `scripts/ci/check-key-files.sh`.
2. Rojo: `tests/crypto/test_sign_keys.py`, `tests/crypto/test_sign_algorithm.py` (firma y verificación ML-DSA-65; algoritmo cruzado rechazado), `tests/crypto/test_provider_contract.py`, `tests/crypto/test_local_provider.py` (segunda semilla en `sign/`; archivo ausente da `key_missing`), `tests/crypto/test_openbao_provider.py`, `tests/crypto/test_exposure.py` (`sign-mldsa65.key` en `custody/` hace fallar el arranque del api), `tests/cli/test_init_keys_data_class.py` (autoverificación; rechazo con mensaje fijo si Transit no interopera), `tests/cli/test_keys_layout_sign.py` (`--reverse` la deja en `sign/`; las dos semillas difieren), `tests/architecture/test_openbao_policies.py` (nueva, de texto: L-11), `test_api_never_loads_signing_key.py`. En el gate, las pruebas existentes de la firma de la auditoría: `test_sign.py`, `test_rotate_sign_provider.py`. Rojo esperado: firma del puerto con un argumento de más; `ImportError` de `sign_keys`.
3. Gate: `slice-gate.sh cli tests/cli/test_init_keys_data_class.py tests/cli/test_keys_layout_sign.py` (no sellante); sello `slice-gate.sh crypto tests/crypto/test_sign_keys.py tests/crypto/test_sign_algorithm.py tests/crypto/test_sign.py tests/crypto/test_provider_contract.py tests/crypto/test_local_provider.py tests/crypto/test_openbao_provider.py tests/crypto/test_rotate_sign_provider.py tests/crypto/test_exposure.py`.
4. Depende de: W0-5.

#### S10-G2 · Tabla, firma y job (US-196, segunda parte; `0053`; S10-D56, S10-D59; L-8)
1. Paso 0. Volcado `sprint-10-antes-0053.dump`.
2. Archivos: crear `0053_crypto_backup_signatures.py`, `core/backup_sign.py`, `worker/jobs/backup_sign.py`, `docs/adr/ADR-008-firma-de-respaldos-por-el-bus.md`; modificar `infra/db/grants.sql`, `worker/jobs/__init__.py`, `tests/conftest.py`, `docs/adr/README.md`.
3. Rojo: `tests/migrations/test_0053_crypto_backup_signatures.py` (forma, append-only, `tgenabled = 'A'`, único `(manifest_sha256, key_id)`, `downgrade`), `test_db_grants.py` (34 clasificadas; api sin acceso), `test_worker_role_paths.py`, `tests/core/test_backup_sign.py` (bytes de `apex-backup-sig-v1`; idempotencia; fila inválida previa: alerta y firma con otra llave), `tests/worker/test_backup_sign_job.py` (firma; sin manifiesto; minisign inválida; sellado y reintentos; alertas sin firmas ni digests), `tests/architecture/test_audit_sign_callers.py`, `test_worker_boundaries.py`, `test_adr_docs.py` (ocho), `test_triggers_siempre_activos.py`. Rojo esperado: tabla ausente; `NotImplementedError`.
4. Gate: `slice-gate.sh core/backup_sign tests/core/test_backup_sign.py` (no sellante); sello `slice-gate.sh worker tests/worker/test_backup_sign_job.py tests/migrations/test_0053_crypto_backup_signatures.py tests/migrations/test_db_grants.py`. `restart worker`.
5. Depende de: G1. Punto de parada 2: el ADR-008 se escribe aquí.

#### S10-G3 · Verificación en `backup_check`, `sign-backup` y `verify-backup` (US-196, tercera parte; S10-D17, S10-D56)
1. Archivos: `worker/jobs/backup_check.py`, `cli_ops/backup_signature.py`, `cli_ops/__init__.py`, `core/crypto/service.py`, `docs/operacion/respaldo-y-restauracion.md`.
2. Rojo: `tests/worker/test_backup_check.py` y `test_backup_check_evaluate.py` (`firma_bus`; inválida da `corrupt`; ausente con llave alerta sin cambiar el estado; ausente sin llave solo el detalle), `tests/cli/test_backup_signature_cli.py` (códigos 0, 1, 2 y 3), `tests/crypto/test_retire_key.py` (llave con firmas de respaldo no se retira). Rojo esperado: detalle ausente y comandos inexistentes.
3. Gate: `slice-gate.sh cli tests/cli/test_backup_signature_cli.py` y `slice-gate.sh crypto tests/crypto/test_retire_key.py` (no sellantes); sello `slice-gate.sh worker tests/worker/test_backup_check.py tests/worker/test_backup_check_evaluate.py`. `restart worker`.
4. Depende de: G2.

**Cierre de Wave 3d:** P-GATES; P-REBUILD 2 y 4; smoke; `drop_caches`.

### Wave 3e (7 slices): envoltura y re-envoltura

Invariante del orden: en ningún checkpoint se puede crear una DEK `apxk1` (K3) sin que todos los lectores decidan ya por `wrap_algorithm` (K1 y K2) y sin que los filtros incluyan la `kem` (K2).

#### S10-K0 · Congelación del formato `apxk1` (S10-D48, S10-D59; H-1). PUNTO DE PARADA 3
1. Archivos: `core/crypto/kem.py` (puro; único importador de `mlkem` y `hpke`), `api/tests/fixtures/crypto/kem_wrap_v1.json`, `docs/adr/ADR-009-envoltura-ml-kem-de-las-dek.md`, `docs/adr/README.md`.
2. El vector: lo genera el Rojo en memoria (sin base, sin red) con entradas públicas fijas: semilla `bytes(range(64))`, DEK `bytes(range(32, 64))`, `key_id` `11111111-2222-4333-8444-555555555555`, `kem_id` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`. Es de respuesta conocida para ABRIR (la encapsulación es aleatoria). Va al archivo de pruebas y al ADR con su SHA-256.
3. Rojo: `tests/crypto/test_kem.py`: la semilla fija abre el `wrapped` fijo y da la DEK fija; 1.173 bytes; una envoltura hecha solo con la pública (sin etiqueta válida) da `unwrap_failed`; etiqueta de otra fila o de otra `kem` no abre; prefijo o largo distintos dan el mismo mensaje; la etiqueta se comprueba antes de desencapsular (con un doble que cuenta llamadas). `tests/architecture/test_banned_imports.py` (confinamiento de `mlkem` y `hpke`), `test_adr_docs.py` (nueve). Rojo esperado: `NotImplementedError` de `kem_seal` y `kem_open`.
4. Revisión obligatoria antes del checkpoint: `security-reviewer` (Fable) sobre el formato, el `info`, la derivación de la etiqueta y el texto del ADR. Con un hallazgo de formato se corrige y se regenera el vector ANTES de confirmar. Después del checkpoint el formato no se toca.
5. Gate: `slice-gate.sh crypto tests/crypto/test_kem.py tests/crypto/test_pq_primitives.py`.
6. Depende de: W0-5.

#### S10-K1 · `wrap_algorithm`: columna, llenado, guarda y lectores (US-198; `0054`, `0055`; S10-D49, S10-D52, S10-D58; L-10)
Refactor sin envoltura nueva: los lectores deciden por `wrap_algorithm` con los valores clásicos; la rama `ML-KEM-768` lanza `unsupported` hasta K2.
1. Paso 0. Volcado `sprint-10-antes-0054.dump`.
2. Archivos: las dos migraciones, `core/crypto/{models,envelope,keyring,bootstrap,service,migration,rotation,kek_backup,inventory,schemas}.py`, `cli_keyring.py`, `cli_ops/keys_data_class.py`, `web/src/features/system/schemas.ts`, `docs/openapi.json`, `CLAUDE.md` (excepción a la regla de datos 8).
3. Rojo: `tests/migrations/test_0054_crypto_keys_wrap_alg.py` (`upgrade` desde `0044` con filas `local`, `openbao` y `sign`; `wrap_algorithm` sin material falla; `apex_api` no la cambia; `downgrade` restaura el cuerpo de `0025` y aborta con filas `ML-KEM-768`), `tests/migrations/test_0055_crypto_keys_wrap_alg_nn.py` (relleno al insertar; aborto con nulos), `test_db_grants.py`, `tests/crypto/test_envelope_classic.py`, `tests/crypto/test_inventory.py`; arquitectura nueva: `tests/architecture/test_wrap_single_door.py` y `test_wrapped_purposes_single_source.py`. En el gate, sin cambiar resultados: `test_kek_backup.py`, `test_rotate_kek.py`, `test_migrate_provider.py`, `test_bootstrap.py`, `tests/cli/test_cli_manifest.py`. Antes: los nombres reales de los CHECK de `0003` (`pg_constraint`), el conteo de factorías con material sin prefijo real (L-10) y si el ORM omite la columna sin asignar. Rojo esperado: columna ausente; `ImportError` de `envelope`.
4. Gate: `slice-gate.sh cli tests/cli/test_cli_manifest.py` (no sellante); sello `slice-gate.sh crypto tests/migrations/test_0054_crypto_keys_wrap_alg.py tests/migrations/test_0055_crypto_keys_wrap_alg_nn.py tests/migrations/test_db_grants.py tests/crypto/test_envelope_classic.py tests/crypto/test_inventory.py tests/crypto/test_kek_backup.py tests/crypto/test_rotate_kek.py tests/crypto/test_migrate_provider.py tests/crypto/test_bootstrap.py`.
5. Depende de: K0.

#### S10-K2 · Fila `kem` y envoltura `apxk1` (US-198; `0056`; S10-D49, S10-D50, S10-D52; H-1, M-11, L-10)
1. Paso 0.
2. Archivos: la migración, `core/crypto/{envelope,keyring,kek_backup,migration,service,registry,models,schemas,inventory}.py`, `cli_ops/keys_data_class.py`, `web/src/features/system/{schemas,cryptoLabels}.ts`, `docs/adr/ADR-002-criptografia.md`, `docs/openapi.json`.
3. Rojo: `tests/crypto/test_envelope_kem.py` (pública de la fila alterada: el sellado usa la derivada de la semilla), `tests/migrations/test_0056_crypto_keys_purpose_kem.py` (CHECK de forma con 1.173 y los prefijos clásicos; FK; trigger de referencia; `kem` con dependientes no pasa a `retired`; `downgrade` aborta con `kem`), `tests/cli/test_init_keys_kem.py`, `tests/crypto/test_keyring_kem.py` (orden de carga; filtro `classes`; una fila insertada como `apex_api` con una DEK conocida no entra al keyring y deja alerta; el keyring cargado no contiene material de 64 bytes ni propósito `kem`), `tests/crypto/test_kek_backup.py`, `tests/cli/test_retire_local_kek_cli.py`, `tests/crypto/test_retire_key.py` (`wraps_reference_key`), `tests/architecture/test_crypto_inventory_no_material.py`. Rojo esperado: `unsupported` de la rama ML-KEM; CHECK ausente.
4. Gate: `slice-gate.sh cli tests/cli/test_init_keys_kem.py tests/cli/test_retire_local_kek_cli.py` (no sellante); sello `slice-gate.sh crypto tests/crypto/test_kem.py tests/crypto/test_envelope_kem.py tests/crypto/test_keyring_kem.py tests/crypto/test_kek_backup.py tests/crypto/test_retire_key.py tests/migrations/test_0056_crypto_keys_purpose_kem.py`.
5. Depende de: K1. Punto de parada 2: el cambio de `ADR-002` se escribe aquí. Las pruebas usan solo `apex_test` (parada 1).

#### S10-K3 · `CRYPTO_WRAP_ALG` y llaves nuevas (US-198; S10-D51)
1. Archivos: `core/config.py` (o `core/config_crypto.py`, S10-D44), `core/crypto/{bootstrap,service,envelope}.py`, `cli_ops/keys_data_class.py`, `.env.example`, `infra/compose.yml`, `infra/deploy.sh`, `.github/workflows/ci.yml`.
2. Rojo: `tests/core/test_config.py`, `tests/core/test_env_example.py`, `tests/crypto/test_bootstrap.py` (con `ML-KEM-768` y sin `kem`: `kem_missing` y cero `INSERT`; con `kem`: las DEK nuevas nacen `apxk1`), `tests/crypto/test_rotate.py` (CLI y pantalla como `apex_api`), `tests/crypto/test_wrap_roundtrip_restart.py` (cifrar, proceso nuevo, descifrar), `bash scripts/ci/test_deploy_script.sh` (línea fija del rollback) y `test_compose_config.sh` (variable en `api` y `tools`, no en `worker`). Rojo esperado: variable desconocida (`extra="forbid"`).
3. Gate: `slice-gate.sh core/config tests/core/test_config.py tests/core/test_env_example.py` (no sellante); sello `slice-gate.sh crypto tests/crypto/test_bootstrap.py tests/crypto/test_rotate.py tests/crypto/test_wrap_roundtrip_restart.py`.
4. Depende de: K2. La variable no se activa en ningún `.env` del stack `apex` (parada 1).

#### S10-K4 · Comandos de custodia con filas ML-KEM (S10-D53)
1. Archivos: `core/crypto/{migration,rotation,service}.py`.
2. Rojo: `tests/crypto/test_migrate_provider.py` y `tests/cli/test_migrate_provider_cli.py` (`kem` primero; DEK `apxk1` reencapsuladas; fallo a mitad y reanudación con envolturas mezcladas legibles), `tests/crypto/test_rotate_kek.py` y `tests/cli/test_rotate_kek_cli.py` (rota y recorta con DEK `apxk1`), `tests/crypto/test_ops_jobs.py` (rotación desde la pantalla con `rewrap_dek` abierto: 409). Rojo esperado: `parse_version` sobre bytes `apxk1`.
3. Gate: `slice-gate.sh cli tests/cli/test_migrate_provider_cli.py tests/cli/test_rotate_kek_cli.py tests/cli/test_retire_local_kek_cli.py` (no sellante); sello `slice-gate.sh crypto tests/crypto/test_migrate_provider.py tests/crypto/test_rotate_kek.py tests/crypto/test_ops_jobs.py`.
4. Depende de: K2.

#### S10-R1 · `rewrap-keys` (US-199; `0057`; S10-D54)
1. Paso 0.
2. Archivos: la migración, `core/crypto/{rewrap,models,schemas,service,migration}.py`, `cli_manifest.py`, `cli_ops/rewrap_keys.py`, `cli_ops/__init__.py`, `web/src/features/system/{schemas,cryptoLabels}.ts`, `docs/openapi.json`, `docs/operacion/re-envoltura.md` (nueva; dice «no lo ejecuta ningún agente»).
3. Rojo: `tests/migrations/test_0057_crypto_jobs_kind_rewrap_dek.py`; `tests/crypto/test_rewrap_plan.py` (pura); `tests/crypto/test_rewrap_keys.py` (hash de TODAS las columnas cifradas y de los blobs de `audit_log` idéntico antes y después; fallo tras N y reanudación; segunda corrida sin cambios; verificación fallida deja la fila intacta, incluida la etiqueta; ida y vuelta; `--max-keys`; `rotate-kek` a la vez da código 2); `tests/cli/test_rewrap_keys_cli.py` (guarda de base: nombre que no es de ensayo sin la bandera, código 2 y cero cargas de llaves; sin `--as` o con un coach; confirmación mala; sin `kem`; cada prueba de custodia ausente; `--status`; `--dry-run`); `tests/cli/test_cli_manifest.py` (`snapshot="if_openbao"`; los cuatro comandos actuales siguen exigiendo la instantánea); `tests/architecture/test_rewrap_guard.py` (nueva: la guarda corre antes de `crypto_runtime`; `--i-know-real-database` no aparece en `scripts/`, `infra/`, `.github/` ni `docs/operacion/` salvo en `re-envoltura.md`). Rojo esperado: comando inexistente; CHECK rechaza `rewrap_dek`.
4. Gate: `slice-gate.sh cli tests/cli/test_rewrap_keys_cli.py tests/cli/test_cli_manifest.py` (no sellante); sello `slice-gate.sh crypto tests/migrations/test_0057_crypto_jobs_kind_rewrap_dek.py tests/crypto/test_rewrap_plan.py tests/crypto/test_rewrap_keys.py tests/crypto/test_ops_jobs.py`.
5. Depende de: K4 y G3. Solo `apex_test` (parada 1).

#### S10-R2 · Ensayo con muerte real del proceso (definición de hecho; solo `apex_test`)
1. Archivos: `tests/crypto/test_rewrap_process_death.py` y `tests/crypto/_rewrap_child.py`. No cambia código de producto salvo que destape un fallo (entonces vuelve a R1 con su rojo).
2. Rojo y Verde: un subproceso corre la re-envoltura con un destino que hace `os._exit(1)` después de N llaves (el job queda `running`). Un proceso NUEVO carga el keyring con envolturas mezcladas, descifra un campo de un socio y una medida, y carga el keyring del worker con las clases de `notify`. Otro proceso repite la re-envoltura: reanuda y termina. Un caso más: el corte entre la respuesta del destino y el `COMMIT` deja fila y contador como estaban.
3. Gate: `slice-gate.sh crypto tests/crypto/test_rewrap_process_death.py tests/crypto/test_rewrap_keys.py`.
4. Depende de: R1.

**Cierre de Wave 3e:** P-GATES; P-REBUILD 4; smoke; en `apex-db-1` se comprueba con `$PSQL` (solo lectura) cero filas `kem` y cero `ML-KEM-768`; `drop_caches`.

### Wave 3f (2 slices): humo de producción

#### S10-X1 · Deuda S10-D10: el api en OpenBao (S10-D60)
1. Archivos: `scripts/ci/prod-smoke.sh`, `scripts/ci/openbao-api-smoke.sh` (nuevo), la prueba de forma de `prod-smoke.sh`, `CHANGELOG.md`.
2. Rojo: la prueba de forma exige el overlay `compose.openbao.yml` para `api`, `worker` y `tools` y la llamada al guion nuevo, con `bash -n`. El guion: el api no tiene `kek.bin`; alta de un socio con autorización, alta de una medida y `reveal` (solo «coincide»); la fila `athlete.metric` activa con `provider = 'openbao'` y `wrap_algorithm = 'transit-aes256-gcm96'`; con la sonda en verde, `init-keys --data-class backup.signature`, `--run-once backup_sign` y `backup_check` con `firma_bus = 1`. Además las comprobaciones del portal: `apex_api` valida y descarta un `pending` y no puede cambiar `source`; `apex_worker` lee suscripciones, solo actualiza `disabled_*` y no ve `athletes`; un `member` recibe 403 en el panel; `/sw.js` y `/manifest.webmanifest` con sus cabeceras; `auth.users.email` nulo en la cuenta del socio.
3. Gate: `bash -n` de los guiones y sello `slice-gate.sh architecture`. La corrida real es de V3.
4. Depende de: G3 y D8. Agente: DevOps (Sonnet).

#### S10-X2 · Ensayo de re-envoltura en el smoke (solo la base del proyecto `apex-smoke`)
1. Archivos: `scripts/ci/rewrap-smoke.sh` (nuevo; comprueba primero que el nombre de la base termina en `_smoke`).
2. Contenido, en las dos variantes de proveedor: respaldo firmado, `verify-kek-backup --as`, `backup_sign`, `init-keys --data-class key.wrap`, hash de columnas con una consulta fija, `rewrap-keys --to ML-KEM-768 --max-keys 3`, `restart api worker`, `reveal` de un socio y de una medida y `--run-once notify`, repetir hasta terminar, `verify-kek-backup`, `rotate-kek` y `--trim` (OpenBao), `retire-key` sobre la `kem` (se niega), `retire-local-kek` (se niega con `kem` local), CBOM en los dos formatos, `rewrap-keys --to classic`, hash idéntico. En OpenBao: sellar a mitad (job `failed` con código, sin texto del servidor), desellar y reanudar.
3. Muerte real en el smoke: una ronda más lanza `rewrap-keys` en segundo plano y hace `docker kill -s KILL` del contenedor `tools` al ver la primera fila `wrap` del lote; después reinicia api y worker, lee y reanuda. Hasta tres intentos; si el comando termina siempre antes del corte, se anota «no logrado en el smoke; cubierto por R2» con esas palabras.
4. Gate: `bash -n` y sello `slice-gate.sh architecture` (corre `test_rewrap_guard.py`).
5. Depende de: R2 y X1.

### Wave 5a (4 slices) y Wave 5b (4 slices): front

Reglas comunes: `DESIGN.md`, `ROUTES.md`, las seis `Portal_*.html` y sus `.dark.html`, `WOD_Detalle.html` y `Socio_Ficha.html`; solo `tokens.css`; RHF + Zod; TanStack Query; `// DESIGN-GAP:` (S10-D46); `features/portal` no importa de otra feature. Tamaño de referencia 390 × 844; controles de 44 px. Cada F empieza con `git rebase feat/sprint-10-portal-socio` y `gen:api` al día. Antes del checkpoint: `cd web && npm run lint && npx tsc --noEmit && npx vitest run --maxWorkers=2 && npm run build`. Luego P-REBUILD 3 desde el worktree, axe, el E2E de la ruta con P-E2E y el checkpoint DENTRO del worktree. Agentes: `frontend-qa-automation` (Rojo y E2E) y `frontend-ux-engineer` (Verde), Sonnet; `typescript-reviewer` y `security-reviewer`, Fable.

Compartido nuevo, antes de usarlo: `shared/ui/LoadMore.tsx` y `shared/ui/Switch.tsx` (en `index.ts`, `dev/Catalog.tsx` y `DESIGN.md`); `ScoreForm` y `ScaledChips` suben a `shared/results/`; `shared/data/portal.ts` (`invalidatePortalViews`).

#### S10-F1 · Habilitar el portal, Inicio y Pagos (US-187, US-188; S10-D13)
1. Archivos: `config/features.ts`, `routeTable.ts`, `routes.reference.ts`, `features/portal/{api.ts,schemas.ts,portalErrors.ts,pages/PortalHome.tsx,pages/PortalPayments.tsx,components/{PlanCard,WodCard,PaymentRow}.tsx}`, `shared/ui/LoadMore.tsx`.
2. Rojo: `PortalHome.test.tsx`, `PortalPayments.test.tsx` (chips de año; anulado con la etiqueta «Anulado», sin motivo y sin botón «Recibo»), `LoadMore.test.tsx`, `features.test.ts`, `routes.test.ts`, `routeAccess.test.ts`, `nav.test.ts`. E2E `web/tests/e2e/stack/portal-home.spec.ts`: activa la cuenta con el enlace, entra, cae en `/mi`, ve su plan y descarga un recibo; un coach que abre `/mi` es redirigido.
3. Gate: `slice-gate.sh web/shared src/shared/ui/LoadMore.test.tsx` y `slice-gate.sh web/app` (no sellantes); sello `slice-gate.sh web/portal src/features/portal/pages/PortalHome.test.tsx src/features/portal/pages/PortalPayments.test.tsx`.
4. Depende de: B2.

#### S10-F2 · WODs y envío (US-189; S10-D34)
1. Archivos: `pages/PortalWods.tsx`, `components/ResultForm.tsx`, `shared/results/`.
2. Rojo: `PortalWods.test.tsx` (campos por `score_type`; «No terminé» solo con tope; estados «Por validar», «Validado» y «Descartado» con el texto del motivo; tras un descarte se puede enviar otro), `ResultForm.test.tsx`; las pruebas de `features/results` en verde tras mover los componentes. E2E `portal-results.spec.ts`: envía, ve «Por validar» y no aparece en el leaderboard.
3. Gate: `slice-gate.sh web/shared` y `slice-gate.sh web/results` (no sellantes); sello `slice-gate.sh web/portal src/features/portal/pages/PortalWods.test.tsx src/features/portal/components/ResultForm.test.tsx`.
4. Depende de: C2 y F1.

#### S10-F3 · Progreso (US-191)
1. Archivos: `pages/PortalProgress.tsx`, `components/{ProgressTabs,WeightForm}.tsx`.
2. Rojo: `ProgressTabs.test.tsx` (`?tab=`; Medidas pide `/me/metrics` solo al abrirse, `gcTime` 0, sin refresco al enfocar; «Registrado por ti»), `WeightForm.test.tsx` (kg con un decimal en gramos; 409 `consent_required` y 409 de la segunda medida del día explicados). E2E dentro de `portal-home.spec.ts`: registra su peso y lo ve.
3. Gate: sello `slice-gate.sh web/portal src/features/portal/components/ProgressTabs.test.tsx src/features/portal/components/WeightForm.test.tsx`.
4. Depende de: B4 y F1.

#### S10-F4 · Mis datos y contraseña (US-192; S10-D35)
1. Archivos: `pages/PortalData.tsx`, `components/{ProfileForm,PasswordForm,InstallGuide}.tsx`.
2. Rojo: `ProfileForm.test.tsx` (tres editables; fijos con «Para corregirlos, acércate a recepción»; documento enmascarado; tras el 204 invalida y vuelve a pedir; aviso de que el correo de acceso no cambia), `PasswordForm.test.tsx` (429 explicado), fila de autorización en solo lectura. E2E `portal-data.spec.ts`: cambia el teléfono y la contraseña.
3. Gate: sello `slice-gate.sh web/portal src/features/portal/components/ProfileForm.test.tsx src/features/portal/components/PasswordForm.test.tsx`.
4. Depende de: D1 y F1.

**Cierre de Wave 5a:** P-GATES; P-REBUILD 3; preview en 8180 (claro y oscuro); `drop_caches`.

#### S10-F5 · Avisos y push (US-193, US-194)
1. Archivos: `pages/PortalNotices.tsx`, `components/{ChannelSwitches,PushToggle}.tsx`, `lib/push.ts`, `shared/ui/Switch.tsx`.
2. Rojo: `PushToggle.test.tsx` (navegador simulado: «Activas», «Bloqueadas por el navegador», «No compatibles»; registra `/sw.js` solo tras el gesto), `ChannelSwitches.test.tsx`, `Switch.test.tsx`, `push.test.ts`. E2E `portal-push.spec.ts`: permiso concedido por contexto, suscripción sustituida, alta guardada, y el `push` entregado al service worker por CDP muestra la notificación (y decide si el icono carga con la CSP de `sw.js`).
3. Gate: `slice-gate.sh web/shared src/shared/ui/Switch.test.tsx` (no sellante); sello `slice-gate.sh web/portal src/features/portal/components/PushToggle.test.tsx src/features/portal/components/ChannelSwitches.test.tsx src/features/portal/lib/push.test.ts`.
4. Depende de: D6 y F1.

#### S10-F6 · Panel: acceso al portal y bandeja (US-185, US-190; S10-D28, S10-D34)
1. Archivos: `features/members/components/PortalAccess.tsx`, `features/results/components/PendingInbox.tsx`, `AttendeeResults`, la lista de WODs.
2. Rojo: `PortalAccess.test.tsx` (cuatro estados; el enlace solo se ofrece para copiar cuando `email_sent` es falso), `PendingInbox.test.tsx` («Validar», «Corregir», «Descartar» con `ConfirmModal` y el motivo de la lista; en quiosco solo «Reemplazar»; vacío). E2E `results-validate.spec.ts`: el socio envía, el coach valida y aparece en el leaderboard; otro envío se descarta y el socio lo ve descartado.
3. Gate: `slice-gate.sh web/members src/features/members/components/PortalAccess.test.tsx` (no sellante); sello `slice-gate.sh web/results src/features/results/components/PendingInbox.test.tsx`.
4. Depende de: C3 y A3.

#### S10-F7 · Panel: avisos y configuración (US-194, US-195)
1. Archivos: `RuleForm`, `TemplateEditor`, la lista de avisos, `ConfigPage`, etiquetas de auditoría.
2. Rojo: `RuleForm.test.tsx` (disparador «Récord personal» fija push y desfase 0), `TemplateEditor.test.tsx` (variables por disparador), lista con `membership_id` nulo, `ConfigPage.test.tsx` (interruptor «Push»; intervalo en solo lectura con «se cambia por consola»).
3. Gate: sello `slice-gate.sh web/notifications <los archivos de prueba anteriores>` (se ubican con `ls` antes del gate) y `slice-gate.sh web/system` no sellante si `ConfigPage` vive ahí.
4. Depende de: D8.

#### S10-F8 · Sistema: CBOM, llaves y trabajos (US-197; S10-D60)
1. Archivos: `features/system/{ExportCbomButton.tsx,cryptoLabels.ts}`, tabla de `Llaves`, `CryptoJobs`.
2. Rojo: `ExportCbomButton.test.tsx` (dos opciones, tipo permitido, nombre de archivo), `CryptoJobs.test.tsx` (`rewrap_dek`), prueba de la tabla (`kem` y columna «Envoltura»). E2E `system-cbom.spec.ts`: descarga del CBOM en los dos formatos. `// DESIGN-GAP:` si el diseño no dibuja el menú.
3. Gate: sello `slice-gate.sh web/system src/features/system/ExportCbomButton.test.tsx src/features/system/CryptoJobs.test.tsx`.
4. Depende de: Q1 y R1.

**Cierre de Wave 5b:** P-GATES; P-REBUILD 3 y 4; capturas en 390 × 844 de las seis pantallas del portal, claro y oscuro, y de la bandeja en 1024; `drop_caches`.

## 3. Validación (wave V, 9 pasos)

1. **V1 · Gates completos.** P-GATES sobre el último commit; Alembic `0001 → 0057` arriba y abajo contra `db_test` (el `downgrade` de `0056` con y sin filas `kem`; el de `0052` sin avisos de récord; el de `0048` sin descartes; el de `0046` sin cuentas `member`); `export-openapi` y `gen:api` sin diff; licencias (`pywebpush` y `py-vapid` en sus excepciones; `jsonschema` solo en desarrollo; `oqs` rechazado); `test_pq_primitives.py` dentro de la imagen con `--network none`; `pre-commit run --all-files`; `pip-audit`; `npm audit --omit=dev`; gitleaks. Cobertura del api de 80 % o más y la del front sin bajar de la línea base. Agente: QA (Sonnet).
2. **V2 · Datos de `apex-db-1`.** Agente: DevOps (Sonnet).
   - Volcado; `alembic current` = `0057_crypto_jobs_kind_rewrap_dek (head)`; `dbsetup` una vez con `--no-deps` (34 tablas clasificadas); `\d` de las tablas nuevas; triggers con `tgenabled = 'A'`.
   - Cripto: todas las filas de `crypto_keys` con `wrap_algorithm` clásico o `reference`; cero filas `kem`; cero `ML-KEM-768`; hash de columnas cifradas idéntico al de antes de `0054`. **NO se corre `rewrap-keys`, `init-keys --data-class key.wrap` ni se activa `CRYPTO_WRAP_ALG` (parada 1).** Sí `init-keys --data-class backup.signature`, `--run-once backup_sign` y `backup_check` con `firma_bus = 1`.
   - Portal: fila `encrypt` e `index` activas de `auth.login_email`; `seed-notifications` dos veces (la segunda crea 0); `push-interval` mostrar, cambiar y volver; `has_table_privilege` de los grants nuevos.
3. **V3 · `prod-smoke` en Linux, dos variantes, ensayo, restauración y rollback** (contenedor auxiliar, `git clone`, `SMOKE_WEB_PORT=8380`).
   - Variante local y variante `--provider openbao` con el api en OpenBao (X1; cierra S10-D10).
   - `rewrap-smoke.sh` en las dos variantes (X2), con la muerte real del contenedor a mitad o su declaración «no logrado en el smoke; cubierto por R2».
   - **Respaldo firmado verificado en una restauración limpia:** respaldo N, `backup_sign`, respaldo N+1; restauración de N+1 en una base vacía con `restore.sh` (minisign); `verify-backup` da 0 para N y 3 para N+1, como documenta S10-D56. Si da otra cosa, es un hallazgo y vuelve a G3.
   - `bootstrap.sh --reissue-tokens` solo aquí (S10-D19), con la recreación de api, worker y tools.
   - **Rollback a v0.6.0**, solo en `apex-smoke`: `downgrade` hasta `0044` con la imagen v1.0 sobre una base sin datos de v1.0, imagen `apex-api:v060` desde la etiqueta `v0.6.0`, `/health` 200 con `crypto: ok` y `migrations: ok`, login y un `reveal`. Las filas de llave de `auth.login_email` y de `backup.signature` (ML-DSA-65) siguen en `crypto_keys`: si v0.6.0 no arranca con ellas, el rollback documentado pasa a ser solo «restaurar el respaldo pre-deploy». Si el paso no se puede completar, la sección 6 y la guía dicen «no probado».
   - Tras cada corrida: P-REBUILD 4 y 3 y health en 8181 con el SHA.
4. **V4 · Demos 1 a 6 de `SPRINT-10.md`**, por la interfaz de 8180 con conteos en `$PSQL`: (1) cuenta creada desde la ficha, `reveal` con `auth_link` y `auth.users.email` nulo; (2) cinco pestañas y recibo ajeno 404; (3) envío `pending`, validación, RM y aviso de récord `pending`; un descarte; (4) teléfono recifrado y reindexado, documento 422, contraseña que revoca sesiones; (5) firma del bus y `backup_check` (V2 y V3); (6) re-envoltura: solo la evidencia de V3 (nunca en `apex-db-1`) y el CBOM en los dos formatos. Contraseñas con `read -rs`; ningún valor revelado al cuaderno.
5. **V5 · E2E.** P-E2E del proyecto `stack` completo dos veces seguidas (con `portal-home`, `portal-results`, `portal-data`, `portal-push`, `results-validate` y `system-cbom`); `preview` con capturas; axe en las seis pantallas. El push de récord de extremo a extremo se prueba con el emisor sustituido y el service worker por CDP. La entrega real (HTTPS del perfil `tls`, salida a internet y un Chrome con servicio de push) se intenta una vez; si el entorno no lo permite, se dice tal cual: «probado hasta el emisor sustituido y el service worker por CDP, sin entrega real».
6. **V6 · Rendimiento (`perf`, no gate).** `EXPLAIN (ANALYZE, BUFFERS)` de la búsqueda por `email_idx`, la bandeja `status=pending`, `pending_counts`, `push_targets_for`, la elegibilidad del envío por canal y `uq_notifications_rule_record`: por índice, sin `Seq Scan`. `/me/summary` con a lo sumo ocho consultas y bajo 300 ms. Una pasada del tic sin elegibles: una consulta y sin escrituras. `PUT /results` con el handler de récord activo: la mediana no sube más de 20 ms frente a v0.6.
7. **V7 · Revisión de Fase 4, deuda cero.** En paralelo, Fable y solo lectura: `security-reviewer` (IDOR, lista blanca, SSRF del `endpoint`, llaves y correo fuera de logs y auditoría, proyecciones, cupos de `reveal`, formato `apxk1` y su etiqueta, semillas en memoria, guarda de base de `rewrap-keys`, custodia, VAPID fuera del api), `code-reviewer`, `python-reviewer`, `typescript-reviewer` y `database-reviewer` (las trece migraciones, grants, guardas, candados). Todo CRITICAL, HIGH y MEDIUM vuelve a gate con su rojo; los LOW se corrigen o se aceptan con decisión numerada.
8. **V8 · `verify-delivery` sobre el stack con TLS.**
   - Entorno: el perfil `tls` con la CA interna de Caddy y `apex.localhost` (`bash scripts/ci/tls-smoke.sh` como preparación), para que el service worker y la Push API corran en contexto seguro.
   - Pilar 1: US-185 a US-199, demos 1 a 6, C1 a C9, H-1, H-2, M-1 a M-12, L-1 a L-12, S10-D1 a D22, con evidencia y el N/M real. Desviaciones dichas tal cual.
   - Pilar 2, por la interfaz real: artefactos actuales (`docker image inspect` con el SHA en api, worker y web); activar una cuenta con el enlace; las cinco pestañas; enviar, validar y descartar; el aviso de récord saliendo en un tic con el emisor sustituido; cambiar el intervalo por consola y ver que el tic lo respeta sin reiniciar (dos tics seguidos, conteo en log); los conteos de `audit_log` y `crypto_ops` de una lectura de medidas; una baja de socio con sesión abierta (401 inmediato); `verify-backup` y `verify-audit` en verde al final. La validación repetida dos veces (la segunda, 409) para probar idempotencia.
   - Si algo no se pudo probar en vivo, se dice; «las pruebas pasan» no lo reemplaza.
9. **V9 · Release `1.0.0`, push y limpieza.** Versión en `api/pyproject.toml`, `api/uv.lock`, `web/package.json`, `web/package-lock.json`, `docs/openapi.json` y `CHANGELOG.md` (`## [1.0.0]`, con la deuda S10-D10 cerrada, el resultado del rollback de V3 y lo que no se probó en vivo); `bash scripts/ci/check-release-version.sh --check v1.0.0`; `CLAUDE.md` con los conteos finales; `DECISIONES.md` (cierre y desviaciones); commit `chore(release): cierre del Sprint 10, v1.0.0`; `git tag -a v1.0.0 -m "v1.0.0: portal del socio y cierre criptográfico"`; buildx de las dos imágenes y `$DC up -d --no-build --force-recreate api worker web` (health con `version 1.0.0`). Push, solo el orquestador (S9-D41): la rama, `main` con `--ff-only` y la etiqueta; si lo bloquean, parada 7. Limpieza: volcados, tokens temporales, archivos de VAPID de prueba, banderas, worktrees `sprint-10-front` y `gates`, auxiliares y OpenBao desechable parados, `drop_caches`.

## 4. Despliegue de v1.0.0 en un servidor (para `docs/operacion/actualizar.md`)

1. Respaldo previo y copia de la KEK como siempre.
2. `.env`: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` y `VAPID_SUBJECT` (generadas por el operador con `tools vapid-keys --out <archivo>`; la privada solo la reciben `worker` y `tools`); las ocho `USER_*` nuevas son opcionales; `CRYPTO_WRAP_ALG` no se toca (queda en `classic`).
3. `bash infra/deploy.sh --ref v1.0.0 --expect-sha <sha> --kek-file <copia> --i-know-unsigned-ref`: `migrate` aplica `0045` a `0057`, `dbsetup` clasifica 34 tablas y arrancan api, worker y web.
4. El primer arranque del api crea las llaves de `auth.login_email`. Comprobar `/health` con `migrations: ok` y `crypto: ok`.
5. `tools init-keys` (crea `sign/sign-mldsa65.key` si falta) y `tools init-keys --data-class backup.signature --as <admin>`. Con OpenBao, antes: `bootstrap.sh --reissue-tokens` con los custodios de las llaves de desello (S10-D19); cambia TODOS los tokens y obliga a recrear api, worker y tools.
6. `tools seed-notifications --as <admin>` (plantilla y regla de récord; idempotente).
7. Encender el canal push en Configuración; `tools push-interval` para ver o cambiar el intervalo.
8. Crear las cuentas de portal desde la ficha de cada socio. Sin autorización de datos el socio entra pero no activa canales ni registra peso.
9. `rewrap-keys`, `init-keys --data-class key.wrap` y `CRYPTO_WRAP_ALG=ML-KEM-768` NO son pasos del despliegue: los decide y ejecuta el usuario con `docs/operacion/re-envoltura.md`.

## 5. Riesgos y mitigación

1. [ALTA] IDOR en `/me/*`. Mitigación: `OwnerDep` como única fuente del socio, `test_me_routes_owner_only`, `test_idor.py` por ruta, recibo que compara antes de auditar, esquemas propios.
2. [ALTA] Formato `apxk1` fijado con un error. Mitigación: K0 con vector y revisión antes del checkpoint, HPKE estándar, etiqueta de H-1, `CRYPTO_WRAP_ALG` apagado: en v1.0 ninguna base real tiene filas `apxk1`.
3. [ALTA] Una DEK inutilizable tras re-envolver, o una ejecución fuera de una base de prueba. Mitigación: verificación antes del `UPDATE`, una transacción por llave, sentido inverso, respaldo firmado, R2, X2, la guarda de base antes de cargar llaves y `test_rewrap_guard.py`.
4. [ALTA] El correo de acceso cifrado rompe el login del personal o deja a los socios fuera con el custodio sellado. Mitigación: búsqueda en claro primero, pruebas con el keyring sin cargar, la pregunta 1 de la sección 8.
5. [ALTA] La migración de llenado de `wrap_algorithm` falla en producción. Mitigación: W0-5 y `test_0054_*` desde `0044` con los tres tipos de fila; `lock_timeout`.
6. [ALTA] SSRF por el `endpoint`. Mitigación: S10-D36 y S10-D38 (cadena exacta, sin redirecciones ni proxies del entorno).
7. [ALTA] Un aviso de récord que tumbe el registro en clase o borre el récord. Mitigación: emisión fuera del savepoint y handler blando (D8).
8. [ALTA] Grant faltante invisible en desarrollo (`validated_*`, descarte, `email_cipher`). Mitigación: P-ROL en el slice, pruebas como `apex_api`, `dbsetup` en V2 y `prod-smoke` en V3.
9. [MEDIA] El cambio del puerto de firma rompe la firma de la auditoría (cerrada en v0.3). Mitigación: sus pruebas en el gate de G1.
10. [MEDIA] ML-DSA de Transit no interopera. Mitigación: sonda de W0-5, autoverificación, `--algorithm Ed25519` explícito.
11. [MEDIA] Refactor de `sending.py` (747 líneas). Mitigación: D4 aislado y sin cambiar afirmaciones.
12. [MEDIA] Avisos duplicados por el envío frecuente. Mitigación: tres capas de exclusión y la prueba de dos pasadas.
13. [MEDIA] Crecimiento de `crypto_ops` y de la auditoría por lecturas y escrituras propias. Mitigación: lote con una fila, cubetas diarias, una medida por día.
14. [MEDIA] `0052`, `0051`, `0048`, `0047` y `0046` no bajan con datos. Mitigación: volcados, `downgrade` que falla cerrado, sección 6.
15. [MEDIA] Entrega real de push y push en iPhone no demostrables en CI. Mitigación: V5 lo dice sin maquillar; manifiesto y guía.
16. [MEDIA] El front falla con un valor de enumeración nuevo. Mitigación: mismo checkpoint (P-API).
17. [MEDIA] Archivos al borde de 800 líneas. Mitigación: S10-D44.
18. [MEDIA] Una migración a medio escribir aplicada por el api que recarga; dos agentes en una carpeta; gate muerto por memoria; smoke que pisa imágenes. Mitigación: las de S9 (paso 0, banderas, alias 12, 14 y 6).
19. [BAJA] Trece paquetes de ejecución nuevos. Mitigación: confinamiento por prueba, `pip-audit`, licencias.
20. [BAJA] Push rechazado o sin permiso. Mitigación: parada 7.

## 6. Rollback

1. **Por migración, en desarrollo y antes de V9.** Qué baja y con qué condición:
   - `0057`: baja si no hay jobs `rewrap_dek`.
   - `0056`: aborta con filas `kem`. Antes: `rewrap-keys --to classic` y la `kem` sin dependientes (solo existen en bases de prueba).
   - `0055` y `0054`: bajan; `0054` aborta con filas `ML-KEM-768`.
   - `0053`: borra `crypto.backup_signatures` (se pierden las firmas del bus; minisign sigue). Con firmas reales se para y se pregunta.
   - `0052`: falla con avisos de récord. `0051`: falla con reglas `push` o `personal_record_set` (las crea `seed-notifications`). `0050`: falla con preferencias `push`.
   - `0049`: borra las suscripciones.
   - `0048`: aborta con descartes. `0047`: falla con resultados de origen `portal`.
   - `0046`: aborta con cuentas `member`. `0045`: baja siempre.
2. **En producción (v1.0.0 → v0.6.0).** Una imagen v0.6 no corre sobre el esquema nuevo (`migrations: mismatch`). Camino seguro, siempre válido: restaurar el respaldo pre-deploy (decisión irreversible si ya hay datos del portal: se para y se pregunta). Camino alterno por `downgrade`: solo sin cuentas de portal, sin envíos, sin suscripciones, sin avisos de récord y sin `seed-notifications`; su resultado es el que mida V3, y si no se midió se declara «no probado».
3. **Lo que no se deshace:** una DEK `apxk1` sin la semilla de su `kem`; las filas de llave creadas (nunca se borran); las firmas escritas; los correos de activación enviados; las suscripciones registradas en los servicios de push; los tokens cambiados por `--reissue-tokens`; el formato `apxk1` y el vocabulario de `wrap_algorithm` una vez haya filas; los ADR.
4. **Apagar sin rollback:** `portal` fuera de `ENABLED_FEATURES` y reconstruir `web`; `push.enabled` apagado en Configuración (el tic deja de enviar); `CRYPTO_WRAP_ALG=classic` (ya es el valor); regla de récord desactivada.
5. **Imágenes:** `apex-api:local` y `apex-web:local` desde la etiqueta `v0.6.0` con buildx y su `GIT_SHA`.

## 7. Conteo

1. Slices: Wave 0, 5 · Wave 3a, 8 · Wave 3b, 3 · Wave 3c, 8 · Wave 3d, 4 · Wave 3e, 7 · Wave 3f, 2 · Wave 5a, 4 · Wave 5b, 4. Total: 45 slices en 9 waves de construcción, más la wave V de 9 pasos.
2. Decisiones: S10-D1 a S10-D63 (22 previas y 41 de este plan).
3. Migraciones: 13 (`0045` a `0057`). Tablas nuevas: 2. Tablas clasificadas: 34.
4. Rutas nuevas del api: 25 (21 `/me/*` y 4 del panel). Rutas de quiosco: 12, sin cambio. Rutas públicas: 8, sin cambio.
5. Cubetas: 36 (35 variables `USER_*`). Variables de `Settings` nuevas además de esas: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, `CRYPTO_WRAP_ALG`.
6. Clases de dato nuevas: `auth.login_email`, `backup.signature`, `key.wrap`. Puertas de `reveal`: 4.
7. Puertos: `MemberPort` (nuevo), `ResultsProbe` (ampliado). Aristas nuevas: 9. Eventos: `PersonalRecordInvalidated` (nuevo), `PersonalRecordSet.restored`.
8. Comandos de CLI nuevos: `push-interval`, `vapid-keys`, `cbom`, `sign-backup`, `verify-backup`, `rewrap-keys`. Ampliados: `init-keys` (dos clases y `--algorithm`), `--migrate-layout`, `seed-notifications`. Jobs del worker: `backup_sign` y el tic `push_tick`.
9. ADR: 2 nuevos (008 y 009) y 1 modificado (002). Guías nuevas: `portal.md`, `push.md`, `re-envoltura.md`.
10. Dependencias: `pywebpush` y `py-vapid` (MPL-2.0 sin modificar) más 13 transitivas de ejecución; `jsonschema` solo en desarrollo.

## 8. Mapa: dónde quedó cada decisión, hallazgo y condición

### Condiciones del impacto
1. C1 → S10-D24 y W0-1. C2 → D6 (licencias). C3 → paradas 1 y 2. C4 → W0-5 y K1. C5 → P-ROL en cada slice con migración. C6 → W0-3 y A4 antes de B1. C7 → W0-2, D7. C8 → S10-D44. C9 → W0-5 y V1.

### Revisión de seguridad
1. H-1 → S10-D48, D50 y D52: K0 (formato y vector), K2 (keyring y sellado), R1 (verificación previa al `UPDATE`).
2. H-2 → S10-D22 y D26: A2 y A3; X1 y V4.
3. M-1 → A1 y A4. M-2 → D1. M-3 → D1 y F4. M-4 → B2 y F1. M-5 → C2 (`0048`), F2 y F6. M-6 → D2 y D6. M-7 → W0-2 y D6. M-8 → W0-2 y D6. M-9 → W0-2, B2, B4 y D1. M-10 → W0-2, W0-4 y A4. M-11 → K2. M-12 → G1.
4. L-1 a L-12 → S10-D61.

### Propuestas de los blueprints
1. Portal: P1 → D23. P2 → D24. P3 → D25. P4 → D27. P5 → D28. P6 → D29. P7 → D33. P8 → D34 (corregida). P9 y P10 → D30. P11 → D31. P12 → D32. P13 → D36. P14 → D37. P15 → D38. P16 → D39. P17 → D40. P18 → D42. P19 → D41. P20 → D35. P21 → D43. P22 → D44. P23 → D45. P24 → D46. P25 → D47.
2. Cripto: C1 → D24. C2 → D23. C3 y C4 → D48. C5 → D49. C6 → D50. C7 → D51. C8 → D52. C9 → D54. C10 → D53. C11, C12 y C13 → D55. C14 a C17 → D56. C18 → D58. C19 → D59. C20 → D57. C21 y C22 → D60. C23 → D47.

### Decisiones previas
1. S10-D1 → D6. D2 → W0-5, K0 y K2. D3 → parada 1, R1, R2, X2, V2. D4 → D7. D5 → G2 y G3. D6 → K1. D7 → W0-1. D8 → S10-D24. D9 y D12 → A1. D10 → X1 y V3. D11 → V9 (push). D13 → B2 y F1. D14 → C2. D15 → D3 y F4. D16 → W0-4. D17 → G3. D18 → K0, K3. D19 → G1, V3 y la guía. D20 → R1. D21 → esta sección. D22 → A2.

### Historias y demos
1. US-185 → A1, A2, A3, F6. US-186 → W0-3, A4, `test_idor.py`. US-187 → B1, F1. US-188 → B2, F1. US-189 → C1, F2. US-190 → C2, C3, F6. US-191 → B3, B4, F3. US-192 → A4, D1, F4. US-193 → D3, F5. US-194 → W0-4, D2, D4, D5, D6, D7, F5, F7. US-195 → D5, D8, F7. US-196 → G1, G2, G3, X1. US-197 → Q1, F8. US-198 → K0 a K4. US-199 → R1, R2, X2.
2. Demos 1 a 4 → V4 y V8. Demo 5 → V2 y V3. Demo 6 → V3.
3. Definición de hecho: E2E de activación, cinco pestañas, envío y validación (F1 a F6, V5); push de récord (D8, F5, V5); ensayo con muerte del proceso (R2, V3); respaldo firmado en restauración limpia (V3); seguridad (cada slice y V7); `verify-delivery` con TLS (V8); etiqueta `v1.0.0` (V9).

### Contradicciones entre las entradas y cómo quedaron
1. S10-P8 («descartar no migra») contra `require_successor` de `0040` y contra S10-D14 y M-5: resuelta con `0048` (S10-D34).
2. Gates de los blueprints con módulos que el guion no acepta (`core/crypto`, `docs`, `scripts`, carpetas como argumento): resuelta (convención 3).
3. Nombres de slice repetidos entre los dos blueprints (A1, B1 a B3, F1): resuelta (S10-D23).
4. Número de los ADR contra el orden de escritura: resuelta (S10-D59).
5. 35 cubetas de la revisión contra las 36 reales: resuelta (S10-D43).
6. `PATCH /me` con `MeOut` (S10-P20) contra el 204 de M-9: manda la revisión (S10-D35).
7. Grant de `validated_*` en C1 (blueprint) contra la prueba como `apex_api` en C2: se mueve a C2 (S10-D32).
8. Demo 5 de `SPRINT-10.md` («la restauración verifica la firma») contra S10-C17: la firma de N vive en N+1; se corrige el documento (S10-D56).
9. Residual aceptado del blueprint («`pywebpush` sigue redirecciones») contra M-6: ya no se acepta (S10-D38).

### Sin resolver: necesitan al usuario o una sonda
1. **Login de un socio con el custodio sellado (S10-D26).** El índice ciego no se puede calcular. Por defecto: se responde como credenciales inválidas y el personal sigue entrando. La alternativa es 503 `crypto_unavailable` para todo correo que no sea del personal, que delata durante el sellado qué correos son del personal.
2. **`GET /users` sin correo para las cuentas `member` (S10-D26).** S10-D22 dice «buscan por el índice»; este plan lo lee como «no se descifra en la lista y solo se busca por correo completo». Si el admin necesita ver el correo de acceso de un socio, hace falta una ruta de `reveal` más, que no está en el plan.
3. **L-7** solo se cumple cuando la cuenta del coach lleva `member_id`, y hoy el sistema lo impide: queda como residual aceptado.
4. **`mldsa-65` en Transit:** depende de la sonda de W0-5.
5. **Entrega real de push** y el **rollback por `downgrade` a v0.6.0:** se intentan en V5 y V3 y, si no se logran, se declaran «no probado» con esas palabras.

### Lo que no se resuelve en v1.0 (con dueño «posterior a v1.0»)
1. `members.hide_on_tv` (S10-D7). Rotación de la fila `kem`. Autorización de datos otorgada desde el portal (S10-D15). Modo sin conexión. Cambio del correo de acceso por el propio socio.
2. Los DESIGN-GAP de S10-D46: contador de avisos, racha, próxima clase, búsqueda y filtros de WODs, «Pedir corrección», unidad en libras, foto, Telegram, push del WOD del día.

## 9. Cambios tras la crítica 1 (`sprint-10-critica-1.md`, RECHAZADO enmendable): mapa hallazgo → enmienda

Estas enmiendas mandan sobre las secciones 0 a 8 donde las contradigan. Las decisiones nuevas se copian en `DECISIONES.md` en W0-1, a continuación de S10-D63.

**S10-D64 · Nombre de actor de una cuenta `member` (hallazgo 1, HIGH).**
- `UserRef.email` pasa a `str | None`.
- Para una cuenta `member`, `user_refs_for` y `names_for` resuelven el nombre del socio por el puerto `MemberPort` (S10-D12), por lote y sin descifrar nada: nombre y apellido van en claro. Si el puerto no está registrado o el socio no existe, el nombre es el literal «Socio». Nunca se descifra el correo.
- `_display_name` deja de suponer un correo.
- En el mismo A2, `auth/users.py` se parte antes de crecer. `names_for`, `user_refs_for`, `search_user_ids` e `ids_by_email` salen a `auth/user_reads.py`, que `users.py` reexporta; `PRIVATE_HELPERS["auth"]` suma `user_reads`.
- Pruebas en A2:
  - `tests/auth/test_user_refs_member.py`;
  - una por consumidor con un actor `member`: `tests/dashboard/`, `tests/audit/` (lista y detalle), `tests/results/` (resultados del WOD) y `tests/athletes/` (medidas y récords), todas sin 500 y con el nombre del socio.
- El front ya tolera `user_email` nulo.

**S10-D65 · `core/crypto/service.py` se parte antes de G3 (hallazgo 2, HIGH).**
- Slice nuevo `G0` (refactor sin cambio de comportamiento, Verde directo con la suite de `tests/crypto` como red), antes de G1. `retire_key`, `_signatures_reference`, `count_rows_by_key`, `count_audit_blobs`, `next_key_state` y `validate_reason` salen a `core/crypto/service_retire.py`, que `service.py` reexporta.
- `test_file_and_function_size.py` suma `service_retire.py` a `ARCHIVOS_DE_ROTACION` y su tope propio. `MAX_LINEAS_SERVICE_S6_B1` no se sube.
- `cli_ops/retire_key.py` (196 de 200) no se toca en este sprint. Si un slice lo necesitara, se para y se parte antes.
- Gate: `slice-gate.sh crypto tests/crypto tests/architecture/test_file_and_function_size.py`.

**S10-D66 · `_imports.py` y `test_no_cross_models.py` en cada slice que crea un privado (hallazgo 3).**
- B1, C1, C2, D1, D2, D6 y D8 suman los dos archivos a su lista y al gate.
- B1 añade `portal` y `athletes` a la parametrización de la igualdad en disco (`test_no_cross_models.py:402`).

**S10-D67 · Gates completos (hallazgos 4, 5, 8 y 12).**
- `test_api_role_paths.py` entra en el gate sellante de A2 y C2.
- `test_worker_role_paths.py` entra en el de D2 y G2.
- `test_triggers_siempre_activos.py` entra en el de G2.
- A2, A3, C1, K1, K2 y R1 corren antes del sello un `slice-gate.sh web/system <prueba>` (o `web/core`), no sellante, sobre lo que tocan del front.
- G1, X1 y X2 sellan con `bash scripts/workflow/wave0-gate.sh <slice>`.
- Al cierre de la Wave 3f corre `prod-smoke --provider openbao` una vez, en el contenedor auxiliar Linux, y no se espera a V3.
- K1 corre a mano `uv run ruff check src/app/cli_keyring.py` y `uv run mypy src`.

**S10-D68 · Operaciones de cuenta sobre un socio (hallazgo 6).**
- Para una cuenta `member`, la clave de la cubeta `ACCOUNT_BUCKET` es `idx:<email_idx en hex>`. El login ya lo calcula; nunca se usa el correo tecleado.
- `unlock` olvida esa clave.
- `ids_by_email` busca primero por el correo del personal y, si no lo encuentra, por el índice ciego de `auth.login_email`. El CLI tiene `crypto_runtime`, así que `issue-reset-link` y `unlock-user` encuentran también a un socio.
- Con el custodio sellado, el CLI sale con código 2, como los demás comandos.
- Pruebas en A2: `tests/auth/test_member_unlock.py` y `tests/cli/test_accounts_member.py`.

**S10-D69 · Dependencias reales (hallazgo 7).** C1, D1 y D2 dependen de B1; K0 depende de G2.

**S10-D70 · LOW 9 a 14 de la crítica 1 (corregidos).**
- 9: W0-2 y K3 usan `$DC up -d --no-build --force-recreate api worker` en lugar de `restart`.
- 10: la parada 4 suma, como escritura permitida en `apex-db-1`, las llaves `encrypt` e `index` de `auth.login_email` que crea el arranque del api tras A2.
- 11: la prueba del vector de K0 recomputa `info`, `K_auth` y la etiqueta con primitivas sueltas de `cryptography`, sin importar `kem.py`, y compara byte a byte.
- 12: cubierto en S10-D67.
- 13: si la sonda de primitivas de W0-5 falla (HPKE con ML-KEM-768 o ML-DSA-65), es parada dura: el Bloque K no empieza y el orquestador consulta al usuario.
- 14: el Rojo de W0-2 comprueba los sufijos que exigen `test_user_limits_catalog.py` y `test_env_example.py`. Si no admiten `_PER_15MIN`, la variable se llama `USER_PASSWORD_CHANGE_LIMIT_PER_HOUR`, con el tope equivalente (20 por hora), y la decisión se anota.

Conteo tras la crítica 1: 46 slices (suma `G0`). La cadena de migraciones no cambia.

## 10. Enmiendas de la crítica 2 (`sprint-10-critica-2.md`, RECHAZADO enmendable)

Mandan sobre las secciones 0 a 9 donde las contradigan. Se copian en `DECISIONES.md` en W0-1 a continuación de S10-D70.

**S10-D71 · S10-D65 reescrita: `G0` saca solo lo puro (hallazgo 1, opción A).**
- `G0` crea `core/crypto/service_rules.py` con `next_key_state`, `InvalidTransition`, `KeyEvent`, `validate_reason` y sus expresiones regulares, `_SIGNATURES`, `_signatures_reference` y `recent_kek_verify`.
- `service_rules.py` no importa `service.py`; `service.py` lo importa y reexporta.
- `count_rows_by_key`, `_lock_key`, `count_audit_blobs`, `AUDIT_BLOBS_BY_KEY_SQL`, `_run` y `retire_key` se quedan en `service.py`. Ninguna prueba de arquitectura cambia salvo `test_file_and_function_size.py`, que suma el tope de `service_rules.py`.
- `G0` mide y anota en el cuaderno el margen que queda en `service.py` para G3, K1 a K4 y R1. Si el margen no alcanza, para y se parte antes de ese slice.
- Gates:
  - no sellantes: `slice-gate.sh cli tests/cli/test_retire_key_cli.py tests/cli/test_rotate_key_cli.py`, `slice-gate.sh attachments tests/attachments/test_reencrypt.py` y `slice-gate.sh athletes tests/athletes/test_metric_rotation.py`;
  - sello: `slice-gate.sh crypto`, sin lista.

**S10-D72 · S10-D68 reescrita: cuentas de socio en el CLI sin tocar `resolve_actor` (hallazgo 2).**
- `ids_by_email` queda como está: solo personal, en claro, sin cripto. `resolve_actor` no cambia.
- Función nueva `auth.service.account_id_by_login_email(session, correo)`: busca primero en el personal y, si no hay, delega en `login_email.find_member_user`. Solo la llama `_admin_actor_and_target` de `cli_ops/accounts.py`.
- `accounts.py` sigue en `cli_runtime`. Si el personal no aparece, carga el keyring bajo demanda con una ayuda nueva de `cli_base`, con `persist=False` y sin firma. Con un `CryptoError` sale con 2 y un texto fijo.
- A2 lista `cli_ops/accounts.py` y `cli_base.py`, con un gate no sellante `slice-gate.sh cli tests/cli/test_accounts_member.py`.
- Prueba: con el custodio sellado, `unlock-user` de un admin sale con 0 y el de un socio con 2.

**S10-D73 · Actor de la fila `index` antes de autenticar (hallazgo 3).**
- `find_member_user` corre dentro de `actor_scope(SYSTEM_USER_ID)`, y la fila `index` de `crypto_ops` queda atribuida al usuario técnico. Igual en `forgot_deliver` y en `account_id_by_login_email`.
- Un correo inexistente no deja fila: no hay commit y `after_soft_rollback` descarta las filas `index`.
- Pruebas en A2:
  - un login correcto de socio deja exactamente una fila `index` de `auth.login_email` con el usuario técnico;
  - un correo inexistente deja cero;
  - `forgot_deliver` de un socio no falla por actor.

**S10-D74 · `MemberPort.names` y slice `A2-0` (observaciones 4 y 6).**
- A1 crea el puerto con `names(session, member_ids) -> dict[UUID, str]`, sobre `members.service.names_for`.
- Slice nuevo `A2-0`, antes de A2, es un refactor sin cambio de comportamiento. Parte `auth/users.py` y lleva a `auth/user_reads.py` estas piezas: `names_for`, `user_names_for`, `user_refs_for`, `_display_name`, `search_user_ids`, `ids_by_email`, `SYSTEM_DISPLAY_NAME` y `USER_SEARCH_LIMIT`.
- `users.py` reexporta lo que importan otros archivos. `PRIVATE_HELPERS["auth"]` suma `user_reads`, y `_imports.py` y `test_no_cross_models.py` entran en `A2-0`.
- Gate de `A2-0`: `slice-gate.sh auth`. S10-D64 se aplica en A2 sobre `user_reads.py`.

**S10-D75 · Gates de las pruebas de D64 y D72 (observación 5).**
- Corren gates no sellantes en A2:
  - `slice-gate.sh dashboard <prueba>`;
  - `slice-gate.sh audit <prueba>`;
  - `slice-gate.sh results <prueba>`;
  - `slice-gate.sh athletes <prueba>`;
  - `slice-gate.sh cli tests/cli/test_accounts_member.py`.
- `tests/auth/test_user_refs_member.py` y `tests/auth/test_member_unlock.py` entran en el sello de A2.

**S10-D76 · Claves de las cubetas de cuenta de un socio (observación 7).**
- Para una cuenta `member` las claves son `idx:<hex>|<red>` (`ACCOUNT_BUCKET`) e `idx:<hex>` (`ACCOUNT_GLOBAL_BUCKET`). `unlock` olvida las dos con `usuario.email_idx`, sin cripto.
- En `login` el orden pasa a ser búsqueda, claves y luego reserva.
- Residual aceptado: con el custodio sellado la clave del login de un socio cae al correo tecleado, solo en memoria, y `FORGOT_ACCOUNT_BUCKET` sigue usando el correo tecleado (no consulta la base).

**S10-D77 · LOW de la crítica 2.**
- 8: `UserSummary.email` pasa a `str | None`, nulo para una cuenta `member`, y el front toma el correo de `/auth/me`.
- 9: se borra la alternativa del punto 14 de S10-D70. La variable es `USER_PASSWORD_CHANGE_LIMIT_PER_15MIN`, con ventana 900 en `USER_LIMITS`. Convive con `CHANGE_PASSWORD_BUCKET`: esa cuenta los fallos de la contraseña actual y la nueva cuenta todos los intentos.
- 10: en G1, `slice-gate.sh crypto` corre primero, no sellante, y después sella `wave0-gate.sh G1`.
- 11: residual aceptado. La búsqueda por actor de la auditoría (`audit/queries.py:230, 285`) no encuentra a un socio por su nombre, y la lectura `members.history -> audit -> auth -> puerto -> members` llega a profundidad 3: por el puerto, por lote y sin escribir. Se acepta como excepción a G-04 en este caso.
- 12: la Wave 3d tiene 5 slices (con `G0`); S10-D66 incluye también A2 y `A2-0`.

Conteo tras la crítica 2: 47 slices. La cadena de migraciones no cambia (`0045` a `0057`).
