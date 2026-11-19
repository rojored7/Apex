# Sprint 10 (v1.0) · Análisis de impacto previo (Fase 0)

Anclado a HEAD `9cafa2b` (= main = v0.6.0, árbol limpio, rama `feat/sprint-10-portal-socio`). Solo lectura. Cabeza de Alembic: `0044_body_metrics_time_checks`.

Veredicto: AMARILLO

Razón: la línea base está verde y el terreno del portal (EP-25) está mapeado, pero el plan escrito no coincide con el código en doce puntos (sección 0) y EP-26 tiene decisiones que solo el usuario puede tomar (sección 8). Los bloques A a C pueden planificarse ya; el push (US-194, US-195) y el bloque E no, hasta cerrar los bloqueantes.

Marcas: `[V]` verificado en el archivo y línea citados; `[NV]` no verificado, con el motivo.

## 0. Hallazgos: dónde el plan no coincide con el código

1. [V] El módulo `portal` no existe (`api/src/app/modules/` no lo tiene), aunque `CLAUDE.md` lo lista. En el front sí hay cascarón: `web/src/layouts/PortalLayout.tsx`, `portalTabs.ts` y las seis rutas `/mi*` sin `load` (`web/src/config/routeTable.ts:197-202`); `portal` no está en `ENABLED_FEATURES` (`web/src/config/features.ts:36-53`) y no hay `web/src/features/portal/`.
2. [V] `auth` NO importa `members` hoy: `ALLOWED_EDGES` solo tiene `("auth", "settings")` (`api/tests/architecture/test_service_import_graph.py:55-124`) y ningún archivo de `modules/auth/` importa `app.modules.members`. El desglose afirma que «`auth.service` ya llama a `members.service`»: es falso. US-185 crea una arista nueva `auth -> members` (sin ciclo: `members` tampoco importa `auth`).
3. [V] `contact_for_notification` solo lo puede llamar `modules/notifications/service.py` (`api/tests/architecture/test_contact_callers.py:192-212`). US-185 lo llama desde `auth` con `auth_link`: la prueba debe admitir un segundo llamador con propósito fijo.
4. [V] `POST /auth/me/password` ya existe y ya revoca las demás sesiones (`modules/auth/router.py:231-240`, `users.py:360`; BRECHAS línea 175). `POST /me/password` es un alias sobre la misma función, no lógica nueva. `require_role("admin", "coach", "member", ...)` ya admite `member` ahí (`router.py:93`).
5. [V] `CreateUserIn.role` solo admite `admin` y `coach` (`modules/auth/schemas.py:155`, `StaffRole`) y `create_user` fija `member_id=None` (`users.py:503`). La base ya exige `member_id` con rol `member` (`models.py:36`). Falta el índice único por socio (no está en `0004_auth`).
6. [V] `results` ya tiene `pending` en el CHECK (`modules/results/models.py:55`), el leaderboard ya filtra `status == "validated"` (`reads.py:113-114, 143-144, 334-335, 364, 382-383`) y la guarda de `0040` ya permite pasar de `pending` a `validated`. Pero faltan dos cosas que el plan no nombra: (a) `source` solo admite `desk` y `kiosk` (`models.py:56`): el envío del socio necesita un valor nuevo y su migración; (b) el rol `apex_api` NO puede escribir `validated_by` ni `validated_at` (`infra/db/grants.sql:170-174`, con el comentario «que el api no puede escribir»): sin ese permiso `POST /results/{id}/validate` falla con 42501.
7. [V] `WodResultValidated` hoy se emite solo al registrar (`modules/results/record.py:218`) y `athletes` ya está suscrito (`modules/athletes/derive.py:474-476`): validar un `pending` debe emitirlo una sola vez y el registro en `pending` no debe emitirlo.
8. [V] `notifications.notifications.channel` tiene su propio CHECK con `email` y `whatsapp_link` (`modules/notifications/models.py:95`), igual que las reglas (`:62`) y las preferencias (`modules/members/models.py:119`). El plan solo amplía reglas y preferencias: la fila del aviso `push` no entraría. `membership_id` es `NOT NULL` (`models.py:116`) y la llave única `(rule_id, membership_id, target_date)` (`:104`) la usa `generate.py:276` por nombre de restricción (`NOTIFICATION_KEY`): pasarla a índice parcial cambia ese manejo. El envío está cableado a `email` (`sending_queries.py:21`, `sending.py:261, 309`).
9. [V] El job `notify` corre una vez al día a las 07:00 (`worker/schedule.py:27-28`) y `claim_run` reclama una fila por `(job_name, run_date)` (`core/jobs.py:3-6`): el push de récord saldría al día siguiente. Cambiar la frecuencia toca el reclamo diario, no solo el cron.
10. [V] Los backups YA salen firmados: `infra/backup/run.sh:238` firma el manifiesto con minisign y `worker/jobs/backup_check.py:40-41` lo verifica (`verified_manifest_bytes`, `digest_file`). La frase «los backups anteriores a v1.0 no tienen firma» (N-48) no describe el sistema real. US-196 añade una segunda firma por el bus; hay que decidir si convive con minisign o la sustituye. Además `bus.sign` rechaza todo lo que no sea Ed25519 (`core/crypto/bus.py:180-181`), el worker monta `backups` en solo lectura (`infra/compose.yml:227`, con aserción en `scripts/ci/test_compose_config.sh:235`) y no existe la clase `backup.signature` en `core/crypto/registry.py:33-54`.
11. [V] El `kind` `rewrap` de `crypto_jobs` ya lo usa `rotate-kek` (`core/crypto/rotation.py:4, 92`) y `trim_ready` decide con «el último job `rewrap` en `done`» (`rotation.py:97-127`). Reusar `rewrap` para US-199 rompe esa lectura: hace falta un `kind` nuevo (migración del CHECK de `0003` y de `JOB_KINDS`, `core/crypto/models.py:66`). El índice de «un job en curso» ya existe (`uq_crypto_jobs_in_progress`, `models.py:162-167`): la `0098` del plan sobra. `crypto_keys.public_key` ya existe (`models.py:113`): `public_material` sobra, pero el CHECK `sign_iff_public_key` (`:88-90`) impide una fila `kem` con clave pública.
12. [V] `cryptography` 50.0.2 (la versión de `api/uv.lock:344-345`) trae `mlkem.py`, `mldsa.py` y `hpke.py`; en el entorno local `MLKEM768PrivateKey` encapsula y desencapsula y `MLDSA65PrivateKey` firma y verifica (OpenSSL 4.0.3). `liboqs` puede no hacer falta. [NV] en la imagen Linux del api: misma versión de la rueda, sin ejecutar dentro del contenedor.

## 1. Blast radius por módulo

- auth: `router.py` (dos rutas `/members/{id}/portal-account`, en este router), `service.py` y `users.py` (`create_portal_account`, `portal_account_status`; `users.py` mide 725 líneas, tope 800: partir antes de sumar), `links.py:316` (`resend_link`), `mail_texts.py`, `schemas.py`. `core/security.py` (664 líneas): dependencia `current_member_id` y su marca; `Principal.member_id` ya viaja en el token (`security.py:93, 200-212, 435`). La lista blanca del quiosco no cambia (`security.py:568-585`). Dependientes: `audit` (eventos), `payments`, `results`, `classes`, `athletes`, `dashboard` (nombres de usuario).
- portal (alta nueva): `router.py`, `schemas.py`, `service.py`, sin `models.py`. `main.MODULES` (`main.py:66`) lo suma al final. Aristas nuevas: `portal -> members, memberships, payments, wods, results, athletes, notifications, auth`.
- members: `changes.py:252` (`update`, ya recifra e indexa: `update_own` es una lista blanca encima), `detail.py:135` (`reveal`: `get_own` es una puerta más de `reveal`, hoy tres), `channels.py:113` (`set_channels`), `models.py` (tabla `push_subscriptions`, CHECK de canal), `service.py` (739 líneas: fachada al límite), `contact.py`. `GET` y `PUT /members/{id}/channels` ya existen (`router.py:357, 370`).
- results: `record.py`, `rules.py` (`can_submit`, `can_validate`), `reads.py` (`list_for_wod` con `status`), `router.py` (ruta `validate`), `schemas.py`, `models.py` (`source`). Lo consumen `tv`, `classes`, `wods`, `dashboard`, `athletes`. Efecto lateral: un `pending` del socio ocupa el índice único `(wod_id, member_id) WHERE is_current` y bloquea el `PUT /results` de la tablet (409).
- athletes: sin cambio de contrato; `/me/*` reutiliza `metrics.py:74, 109, 149`, `reads.py:107-389` y `records.py`. Hoy `list_metrics` no descifra y el `reveal` es por campo (`metrics.py:126-149`): «medidas en claro» para el socio es lectura nueva con su auditoría. `PersonalRecordSet` (`events.py:19-26`) no lleva valor ni nombre: el texto del push sale de una lectura.
- notifications: `models.py` (tres CHECK, `membership_id`, `record_id`), `rules.py:101-103, 146` (`CHANNELS`, `TRIGGERS`), `generate.py` (9 usos de `membership_id`), `sending.py` (747 líneas: partir), `sending_queries.py`, `channels/` (`webpush.py` nuevo), `service.py` (handler de `PersonalRecordSet`: arista nueva `notifications -> athletes`), `schemas.py`. `worker/jobs/notify.py:35-103`.
- payments: `service.py:329-347` (`receipt_pdf` sin filtro de socio): variante con `member_id` obligatorio. `exports.py` no cambia.
- core/crypto: `provider.py:35-60` (`KeyProvider.wrap` y `unwrap` sin algoritmo), `local_provider.py:133-143`, `openbao_provider.py:171-235`, `openbao_wire.py:94-110` (solo traduce `ed25519`), `models.py:48-66` (`KEY_PURPOSES`, `ALGORITHMS`, `JOB_KINDS`) y sus CHECK (`:78-90`), `registry.py`, `bus.py:175-230`, `signature.py`, `keyring.py`, `bootstrap.py`, `cbom.py:54-64` y `router.py:137-171` (formato), `inventory.py`, `schemas.py:20`, `service.py` (589 líneas), `rotation.py`, `migration.py`, `kek_backup.py`. `cli_ops/` (comandos nuevos, un archivo cada uno), `cli_ops/keys_data_class.py:71-110`.
- worker: `jobs/backup_check.py` y, si se aprueba, `jobs/backup_sign.py`; `registry.py`, `runtime.py` (clases de cifrado por job), `schedule.py`.
- core/config (753 líneas, tope 800): `VAPID_*`, `CRYPTO_WRAP_ALG`, cubetas `USER_*` nuevas (`core/ratelimit.py:325`), con `.env.example`, `infra/compose.yml`, `ci.yml` y los catálogos de pruebas.
- infra: `compose.yml` (montaje de `backups` del worker, variables), `nginx/default.conf` (no hay `location = /sw.js`; la CSP de `:144` no declara `worker-src`), `openbao/bootstrap.sh:172-177` y `policies/` (llave Transit nueva), `backup/` (`run.sh`, `restore.sh`, `manifest.schema.json`), `db/grants.sql`, `api/Dockerfile` (solo si entra `liboqs`).
- web: `features/portal/` (seis páginas, `api.ts`, `schemas.ts`), `public/sw.js` (no existe; `web/public` solo tiene `brand` y `fonts`), `features/members/components/PortalAccess.tsx`, `features/results/` (bandeja), `features/system/` (menú del CBOM), `features/notifications/` (regla de récord), `config/features.ts`, `config/routeTable.ts`, `core/auth/` (redirección de `member` a `/mi`), `core/api/types.ts` y `docs/openapi.json` (se regeneran), `core/api/errorCodes.ts`.

## 2. Capa de datos y migraciones

La numeración 0090 a 0098 del plan no existe: la cadena es lineal hasta `0044`. Propuesta real, con ids de 32 caracteres o menos, a registrar en DECISIONES y corregir en `SPRINT-10.md` antes de crear nada:

1. `0045_auth_users_member_unique` (US-185): índice único parcial de `auth.users(member_id)` para las cuentas vivas con rol `member`. Sin permisos nuevos (`apex_api` ya inserta en `auth.users`; `member_id` no entra en el UPDATE por columna, `grants.sql:194`).
2. `0046_results_source_portal` (US-189, no está en el plan): CHECK `source` con el valor del portal. En el mismo slice, `grants.sql`: `UPDATE (validated_by, validated_at)` para `apex_api` en `results.wod_results` y `COLUMNAS_API_WOD_RESULTS_UPDATE` en `test_db_grants.py:146`.
3. `0047_members_push_subscriptions` (US-194): tabla nueva. Debe clasificarse o `dbsetup` falla cerrado: cabecera y línea `-- clasificada:` de `grants.sql`, la lista de `:258`, `PRIVILEGIOS` y `PROHIBIDAS_API` de `test_db_grants.py:248, 870`. Propuesta: `apex_api` SELECT, INSERT y UPDATE por columna (sin DELETE: la baja es `disabled_at`); `apex_worker` SELECT y UPDATE de `disabled_at`, `channel_enabled`, `updated_at` (respuestas 404 y 410); `apex_backup` SELECT. Triggers de auditoría de `0014` y `__audit_exclude__` de `endpoint`, `p256dh`, `auth` (`core/audit.py:456-472`). `test_audited_tables.py:86-87, 179` ya la espera con el nombre viejo `0090_...`: corregir el comentario.
4. `0048_channel_prefs_push` (US-193): CHECK de `members.member_channel_preferences.channel` con `push`. Sin permisos nuevos.
5. `0049_notif_rules_push_record` (US-195): CHECK de `trigger`, `channel` y `offset_days` de las reglas. Sin permisos nuevos.
6. `0050_notifications_record_target` (US-195): `membership_id` nulo, `record_id`, índices únicos parciales, CHECK de «al menos uno» y `push` en el CHECK de `channel` de los avisos (el plan lo olvida). Sin permisos nuevos de tabla; revisar el UPDATE por columna del worker (`grants.sql:246`).
7. `0051_crypto_keys_wrap_alg` (US-198, paso 1): columna nula con CHECK y nueva versión de `crypto.guard_keys_update()` (última en `0024`): `wrap_algorithm` solo cambia junto con `wrapped_material`.
8. `0052_crypto_keys_wrap_alg_nn` (paso 3).
9. `0053_crypto_keys_purpose_kem`: solo si la llave ML-KEM se guarda como fila; CHECK de `purpose`, `algorithm`, `purpose_algorithm` y `sign_iff_public_key`.
10. `0054_crypto_jobs_kind_rewrap_dek`: `kind` nuevo para la re-envoltura de DEK (hallazgo 11).

Permisos de EP-26: `apex_api` solo actualiza `state`, `rotated_at`, `rotated_by`, `updated_at` de `crypto_keys` (`grants.sql:204`); la re-envoltura corre por `tools` (propietario), sin permisos nuevos para el api.

Problema de orden: `deploy.sh` corre `alembic upgrade head` de una sola vez (servicio `migrate`). El plan pone el paso 2 (llenar `wrap_algorithm`) como comando del CLI entre la `0051` y la `0052`: en un despliegue real la `0052` fallaría. O el llenado va dentro de una migración (excepción a la regla de datos 8, como N-15; es determinista por `provider`), o los pasos 1 y 3 salen en versiones distintas. Decisión previa obligatoria.

Cambios irreversibles (CLAUDE.md: detenerse y preguntar):
- Ejecutar `rewrap-keys`: sobrescribe `wrapped_material`; no hay vuelta atrás sin respaldo. Entregar el comando es reversible; ejecutarlo en cualquier base que no sea desechable, no.
- El formato de la envoltura ML-KEM dentro de `wrapped_material` y el vocabulario de `wrap_algorithm`: una vez hay DEK envueltas así, no se cambian. El blob de datos `apx1.` no cambia (confirmarlo con hash de columnas antes y después).
- Activar `CRYPTO_WRAP_ALG=ML-KEM-768`: toda DEK nueva nace con una envoltura que la versión anterior del código no abre: el rollback de `deploy.sh` deja de servir.
- Cambiar `ADR-002-criptografia.md` o crear el ADR de ML-KEM (S4B-D47).
- `membership_id` nulo: reversible solo mientras no existan avisos de récord.

## 3. Dependencias y licencias

- `pywebpush` 2.5.0: MPL-2.0, está en la lista de CLAUDE.md. Exige `cryptography>=47` (hay 50.0.2).
- `py-vapid` 1.9.6 (transitiva obligatoria): MPL-2.0 y NO está en la lista de CLAUDE.md (que nombra OpenBao, pywebpush, certifi y axe-core). BLOQUEANTE hasta que el usuario la acepte por nombre. Además `PERMITIDAS` de `scripts/ci/check-licenses-api.sh:24` no incluye MPL: `pywebpush` y `py-vapid` necesitan su línea en `scripts/ci/licenses-exceptions.txt` y en `NOTICE`.
- Resto de transitivas, todas dentro de la lista: `http-ece` 1.2.1 MIT; `aiohttp` 3.14.5 Apache-2.0 AND MIT; `requests` 2.34.2 Apache-2.0; `aiohappyeyeballs` PSF-2.0; `aiosignal`, `frozenlist`, `multidict`, `propcache`, `yarl` Apache-2.0; `attrs`, `charset-normalizer`, `urllib3` MIT; `idna` BSD-3; `certifi` ya aceptada. Son 13 paquetes de ejecución nuevos y dos clientes HTTP más (`requests`, `aiohttp`) frente a la regla de `httpx` confinado (`test_third_party_confinement.py:202-228`). Fuente: metadatos de PyPI consultados el 2026-11-19.
- `liboqs-python` 0.16.0.2: MIT; `liboqs` nativa MIT. Hoy la CI las rechaza por nombre (`check-licenses-api.sh:25`, `scripts/ci/test_licenses.sh:60-62`). [NV] las licencias de los componentes de terceros que `liboqs` incluye: no se revisó el árbol de fuentes. Ver hallazgo 12: `cryptography` ya cubre ML-KEM-768 y ML-DSA-65 sin dependencia nueva.

## 4. OpenBao

Imagen fijada `openbao/openbao:2.7.2` (`infra/compose.yml:378, 417`). Documentación de Transit en la etiqueta `v2.7.2` (`website/content/docs/secrets/transit/index.mdx`, tipos de llave): `mldsa-44`, `mldsa-65` y `mldsa-87` para firmar y verificar; ningún tipo ML-KEM. El CHANGELOG de esa etiqueta lo confirma («ML-DSA Support in Transit», GH-3909).

Consecuencia: ML-DSA-65 para `backup.signature` es posible por Transit (hay que ampliar `openbao_wire.py`, `bus.sign` y `signature.py`, y con proveedor `local` hace falta una segunda llave en `sign/`). ML-KEM por Transit no existe: US-198 va por adaptador o el bloque E se parte en Sprint 10b, como prevé el plan. Nota para la decisión: la envoltura actual es AES-256-GCM simétrica en los dos proveedores; el adaptador deja la privada ML-KEM bajo esa misma llave simétrica (debilidad ya escrita en N-48).

## 5. Servicios Docker y línea base

- `docker ps` hoy: `apex-web-1`, `apex-api-1`, `apex-worker-1`, `apex-db-1`, `apex-backup-1` y `apex-db_test-1` arriba y healthy. No hay OpenBao en marcha en este proyecto.
- api, worker y tools (misma imagen `apex-api:local`, `COPY` de `src` y `migrations`, `api/Dockerfile:16-22`): reconstruir. Con dependencias nuevas la reconstrucción es obligatoria también en desarrollo (el entorno virtual vive en la imagen). El worker no recarga: reiniciarlo siempre.
- web: reconstruir (`default.conf` y los snippets van con `COPY`, `web/Dockerfile:22-23`; `sw.js` entra en `dist`).
- backup: reconstruir solo si cambian `run.sh`, `restore.sh` o el esquema del manifiesto.
- migrate y dbsetup: correr tras cada migración y cada cambio de `grants.sql`.
- openbao: sin cambio de imagen; llave Transit nueva por `bootstrap.sh` y política del worker.
- caddy: sin cambios. El push necesita HTTPS real (perfil `tls`) fuera de `localhost`. El worker tiene salida a internet por la red `default` (redes del worker en `compose.yml`: `default` y `custody`).
- `git status`: limpio (0 líneas) antes de escribir este informe.
- `uv run mypy src`: 0 errores en 295 archivos.
- `pytest -q tests/architecture -x`: 924 pasan en 182 s.
- Cierre del Sprint 9 (CHANGELOG 0.6.0, V9): api 12.312 pasan, 103 omitidas, cobertura 95,83 %; web 5.034 pruebas en 278 archivos; E2E `stack` 72 y `preview` 219. [NV] no se corrió la suite completa (poca memoria; regla de la Fase 0).

## 6. Pruebas de arquitectura que cambian

- Nueva: `test_me_routes_owner_only.py` (toda ruta `/me/*` declara `current_member_id`; ningún esquema de entrada lleva `member_id`; `extra = "forbid"`).
- `test_service_import_graph.py` (aristas de `portal`, `auth -> members`, `notifications -> athletes`), `_imports.py` (`PRIVATE_HELPERS`), `test_read_modules.py` (`MODULOS_DE_LECTURA` suma `portal`, línea 23), `test_no_cross_models.py`, `test_no_cross_schema_sql.py`.
- `test_contact_callers.py` (segundo llamador con `auth_link`), `test_reveal_single_door.py` (puerta de `get_own` y de las medidas propias), `test_crypto_bus_importers.py`, `test_members_encrypted_at_rest.py`, `test_no_plaintext_at_rest.py`.
- `test_every_route_has_role.py` (rutas `/me`; `member` recibe 403 en el panel), `test_auth_routes.py`, `test_kiosk_routes.py` (las rutas nuevas quedan fuera del quiosco), `test_route_guard_unit.py`, `test_no_store_routes.py`, `test_error_codes_per_route.py`, `test_error_responses_in_openapi.py`, `test_list_routes_use_page_params.py`, `test_list_rows_without_sensitive_fields.py`.
- `test_user_limits_catalog.py` y `test_writes_have_user_limit.py` (cubetas del portal).
- `test_audited_tables.py` (`members.push_subscriptions`, nombre de migración), `test_audit_tables_front.py`, `test_audit_subject.py`, `test_no_sensitive_in_logs.py` (`endpoint` y llaves), `test_events_without_pii.py`, `test_handlers_no_new_locks.py` (`SUSCRIPTORES_ESPERADOS` suma el handler de récord), `test_athletes_handlers_no_locks.py`.
- `test_third_party_confinement.py` (`pywebpush` solo en `notifications/channels/webpush.py`; `requests` y `aiohttp` sin importadores), `test_worker_notify_env.py` (`VAPID_*`), `test_settings_no_secrets.py`.
- `test_banned_imports.py` y `test_ruff_banned_api.py` (`oqs` solo en `core/crypto`, si entra), `test_cbom_no_key_material.py` y `test_crypto_inventory_no_material.py` (CycloneDX, `wrap_algorithm`, fila `kem`), `test_api_never_loads_signing_key.py` y `test_audit_sign_callers.py` (segunda clase de firma), `test_archive_importers.py`, `test_worker_boundaries.py`, `test_backup_status_imports.py`, `test_rotation_batches.py`, `test_kek_path_single_door.py`, `test_no_trigger_tampering.py` (guarda de `crypto_keys`), `test_adr_docs.py` (ADR nuevo).
- `test_file_and_function_size.py`: en riesgo por `core/config.py` (753), `notifications/sending.py` (747), `members/service.py` (739), `auth/users.py` (725) y `core/security.py` (664).
- Fuera de `architecture`: `tests/migrations/test_db_grants.py`, las `test_0014*`, `scripts/ci/test_compose_config.sh`, `test_licenses.sh`, `test_images_pinned.sh`.

## 7. Riesgos por severidad

1. [ALTA] IDOR en `/me/*`: `receipt_pdf` y las lecturas de `athletes` reciben el socio por parámetro; un `member_id` tomado del cliente expone a otro socio.
2. [ALTA] Re-envoltura irreversible y formato de envoltura (sección 2).
3. [ALTA] Orden de migraciones de `wrap_algorithm` contra `deploy.sh`.
4. [ALTA] Permiso de `validated_*` y `source` del portal: sin ellos US-189 y US-190 fallan en producción aunque pasen con el propietario en pruebas.
5. [ALTA] `py-vapid` fuera de la lista de licencias.
6. [MEDIA] `kind` `rewrap` compartido con `rotate-kek`.
7. [MEDIA] Firma de backups duplicada con minisign y montaje de escritura del worker sobre `backups` (rompe el endurecimiento S4A-D49).
8. [MEDIA] Push con un día de retraso; avisos `push` en un envío cableado a `email`.
9. [MEDIA] Rol `member` nuevo en producción: toda ruta de panel debe dar 403; el front redirige a `/mi`.
10. [MEDIA] Service worker y CSP: `sw.js` sin `location` propio hereda las cabeceras de `location /`.
11. [MEDIA] Archivos al borde de 800 líneas.
12. [BAJA] `members.hide_on_tv` está «movida a EP-25» (BRECHAS 17.4) y no aparece en ninguna historia ni en el código: alcance sin dueño.
13. [BAJA] Deuda de 0.6.0 con dueño Sprint 10: el smoke con `--provider openbao` deja el api con proveedor local (CHANGELOG, «Deuda aceptada con dueño»).
14. [BAJA] `openapi.json` y `types.ts` se regeneran; el E2E de push necesita navegador con HTTPS.

## 8. Preguntas que solo el usuario puede responder

- P1: ¿se acepta `py-vapid` (MPL-2.0 sin modificar) y las 13 transitivas de `pywebpush`, o el push se hace sin esa dependencia?
- P2: ML-KEM y ML-DSA: ¿`cryptography` (ya instalada) en lugar de `liboqs`? Cambia el stack fijo de CLAUDE.md.
- P3: ¿El bloque E entra en v1.0 o se parte en Sprint 10b? Transit no ofrece ML-KEM.
- P4: ¿Se autoriza ejecutar `rewrap-keys` y activar `CRYPTO_WRAP_ALG`, y en qué bases? Sin respuesta, se entrega el código y solo se ensaya en bases desechables.
- P5: ¿La firma por el bus convive con minisign o la sustituye? ¿El worker puede escribir en `backups`?
- P6: ¿El llenado de `wrap_algorithm` va dentro de una migración (excepción a la regla 8)?
- P7: ¿El job `notify` corre más de una vez al día para el push de récord?
- P8: ¿`hide_on_tv` entra en este sprint?

## Condiciones para VERDE

- C1: registrar en DECISIONES y corregir `SPRINT-10.md` y los dos BREAKDOWN: migraciones `0045` a `0054`, la arista `auth -> members`, `source` del portal, permisos de `validated_*`, CHECK de canal de los avisos, `kind` nuevo y la `0098` descartada.
- C2: respuesta escrita a P1 antes de US-194; si es sí, `licenses-exceptions.txt`, `NOTICE` y CLAUDE.md en el mismo slice.
- C3: respuestas a P2, P3 y P4 antes de planificar el bloque E; el plan debe llevar un punto de parada explícito antes de cualquier ejecución de `rewrap-keys` fuera de bases desechables y antes de tocar un ADR.
- C4: decidir P6 y probar `alembic upgrade head` de `0044` a la cabeza nueva sobre una base con llaves `local` y `openbao`.
- C5: `grants.sql`, `test_db_grants.py`, triggers de `0014` y `__audit_exclude__` en el mismo slice que cada migración.
- C6: `test_me_routes_owner_only.py` y la prueba anti IDOR por ruta antes de la primera ruta `/me` (US-186 antes de US-187).
- C7: decidir P5 y P7 por escrito; cubetas `USER_*` del portal y `VAPID_*` con sus catálogos antes de las rutas.
- C8: partir `auth/users.py`, `notifications/sending.py`, `members/service.py` y `core/config.py` en el slice que los haga crecer.
- C9: comprobar ML-KEM-768 y ML-DSA-65 dentro de la imagen Linux del api antes de fijar P2.
