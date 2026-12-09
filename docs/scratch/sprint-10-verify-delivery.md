# Sprint 10 (v1.0) · verify-delivery

- Rama `feat/sprint-10-portal-socio`, cabeza `6f6ad49`. Fecha: 2026-12-09.
- Pilar 1 hecho solo leyendo código, documentos y git. No se corrió Docker ni pruebas: cada prueba citada se comprobó con `grep` de su nombre, y lo que cada una dice haber probado se toma del cuaderno (`docs/scratch/sprint-10.md`, `sprint-10-front.md`) y de `docs/ddd/DECISIONES.md`.
- Marcas: «entregada» (hay código, prueba y/o corrida viva, con puntero), «parcial» (falta una parte del criterio) y «no entregada». Una salvedad no cambia la marca cuando el propio plan la aceptaba; se anota en «Desviaciones».
- Abreviaturas de rutas: `api/tests/...` son pruebas del api; `web/...` son del front; `V2` a `V7` son secciones al final de `docs/scratch/sprint-10.md`; `F1` a `F8` son secciones de `docs/scratch/sprint-10-front.md`.

## Pilar 1 · plan contra entrega

### 1. Historias US-185 a US-199 (15)

- US-185 · Crear la cuenta de portal: entregada.
  - Código: `api/src/app/modules/auth/portal_accounts.py`, `member_port.py`, `login_email.py`; migraciones `0045` y `0046` (commits `424c590`, `67f060b`, `bb14d97`, `39281ba`).
  - Pruebas: `api/tests/auth/test_portal_account_service.py` (`test_deja_una_fila_reveal_auth_link_solo_con_el_correo`, `test_un_socio_sin_correo_da_422_con_field_email`, `test_el_correo_de_otro_socio_da_email_taken`, `test_si_el_correo_salio_activation_url_es_nulo_y_va_al_correo_del_socio`), `test_router_portal_account.py::test_coach_y_socio_reciben_403`, `test_login_email.py`, `test_member_port.py`.
  - Vivo: V4 demo 1 (`POST /members/{id}/portal-account` 201, `email` nulo, `email_cipher` con `apx1.`, `reveal` con `auth_link`, activación y login).
- US-186 · Autorización propia en `/me`: entregada.
  - Pruebas: `api/tests/architecture/test_me_routes_owner_only.py::test_toda_ruta_me_de_la_app_real_cumple_las_reglas` y `test_las_rutas_me_son_exactamente_me_routes`; `api/tests/portal/test_idor.py` (11 pruebas, entre ellas `test_un_id_de_b_pedido_por_a_da_404` y `test_el_token_de_un_socio_con_otro_member_id_en_el_claim_no_cambia_de_socio`); `api/tests/architecture/test_member_forbidden_in_panel.py::test_el_socio_recibe_403_forbidden_en_toda_ruta_del_panel`.
  - Commits `34fe18f`, `a5e9236`, `0ecc519`.
- US-187 · Inicio del portal: entregada.
  - `api/tests/portal/test_router_summary.py` (`test_el_socio_ve_su_resumen_con_la_forma_exacta`, `test_get_wods_today_sigue_cerrado_al_socio`, `test_sin_wod_hoy_responde_200_con_null`), `test_summary_pure.py`, `test_summary_service.py`; front `web/src/features/portal/pages/PortalHome.test.tsx`; commits `4521afa`, `85616aa`; E2E `web/tests/e2e/stack/portal-home.spec.ts` (V5, 78 pasan).
- US-188 · Mis pagos y recibos: entregada.
  - `api/tests/portal/test_router_payments.py` (`test_el_anulado_propio_sale_marcado_sin_motivo_ni_registrador`, `test_el_recibo_ajeno_anulado_o_inexistente_da_404_payment_not_found`, `test_el_recibo_consume_las_cubetas_por_minuto_y_por_dia`, `test_el_recibo_limitado_no_deja_fila_download`); front `PortalPayments.test.tsx`; commit `ac1bb0e`.
  - Vivo: V4 demo 2 (propio 200 PDF, ajeno 404, anulado 404 y sin `void_reason`).
- US-189 · Mis WODs y enviar resultado: entregada.
  - `api/tests/portal/test_router_results.py` (`test_el_socio_envia_su_tiempo_y_nace_pending`, `test_fuera_de_la_ventana_da_422_con_field_wod_id`, `test_un_segundo_envio_da_409_result_exists_sin_id`, `test_el_cuerpo_rechaza_campos_ajenos`); `api/tests/results/test_submit_service.py::test_un_pending_no_aparece_en_leaderboard_tv_ni_marcas`; migración `0047`; front `PortalWods.test.tsx`; commits `adc295e`, `26afd57`.
  - Vivo: V4 demo 3 (201, `pending`, `source = portal`, leaderboard vacío).
- US-190 · Validar y descartar resultados enviados: entregada.
  - `api/tests/results/test_validate_service.py::test_emite_validated_una_sola_vez_y_nada_mas`, `test_reject_service.py::test_cada_motivo_de_la_lista_descarta_el_envio` y `test_el_texto_libre_se_rechaza_en_el_esquema`, `test_router_validate.py` (roles, 409, no entra al quiosco), `test_replace_pending.py` (tablet y quiosco); migración `0048`; front `web/src/shared/results/PendingInbox.test.tsx`, `web/tests/e2e/stack/results-validate.spec.ts`; commits `19237f8`, `cc74f94`, `40a19c2`.
  - Vivo: V4 demo 3 (validar 200 y entra al leaderboard; descartar con motivo, el portal lo muestra «Descartado»). La bandeja se usó como admin; el rol coach lo cubren `tests/results` y V5.
- US-191 · Mi progreso: entregada.
  - `api/tests/portal/test_router_progress.py` (`test_ninguna_lectura_de_progreso_deja_filas_en_crypto_ops`, `test_rms_un_item_por_movimiento_con_la_forma_exacta`, `test_un_benchmark_inexistente_da_404_benchmark_not_found`), `test_router_metrics.py` (`test_la_lectura_audita_una_vez_incluso_vacia`, `test_sin_autorizacion_de_datos_409_consent_required`, `test_la_segunda_propia_del_dia_409_y_la_del_coach_no_cuenta`, `test_el_tope_de_la_pagina_es_50_y_valida_la_paginacion`); `api/tests/architecture/test_reveal_single_door.py::test_las_cuatro_puertas_de_reveal_y_solo_una_vez_cada_una` y `test_athletes_solo_descifra_en_la_puerta_de_metrics_y_no_llama_a_bus_decrypt`; front `ProgressTabs.test.tsx`, `WeightForm.test.tsx`, `BenchmarksPanel.test.tsx`; commits `9a2adcb`, `72ede85`, `c1dd318`.
- US-192 · Mis datos y contraseña: entregada.
  - `api/tests/portal/test_router_me.py` (`test_get_trae_la_forma_exacta_con_el_documento_enmascarado`, `test_patch_204_recifra_reindexa_y_no_relee`, `test_patch_con_un_campo_prohibido_da_422_con_su_field_y_no_cambia_nada`), `api/tests/auth/test_router_me_password.py` (10), `test_change_password_limits.py`; Nginx `location = /api/v1/me/password` (`infra/nginx/default.conf:74`, probado por `scripts/ci/test_nginx_conf.sh`); front `ProfileForm.test.tsx`, `PasswordForm.test.tsx`, `PortalData.test.tsx`; commits `7bd7c8a`, `56e4b26`, `b393481` (S10-D121).
  - Vivo: V4 demo 4 y `web/tests/e2e/stack/portal-data.spec.ts` (V5, pasó en las dos corridas).
- US-193 · Mis avisos y canales: entregada.
  - `api/tests/portal/test_router_channels.py` (`test_patch_activar_sin_autorizacion_da_409_consent_required_y_no_escribe`, `test_get_lista_push_solo_con_una_suscripcion_viva`), `test_router_notifications.py` (`test_lista_solo_los_sent_propios_ordenados_por_fecha_descendente`, `test_un_filtro_de_estado_del_cliente_no_abre_los_internos`); migración `0050`; front `ChannelSwitches.test.tsx`, `PortalNotices.test.tsx`; commits `20ccfc1`, `232aeec`.
- US-194 · Suscripción web push: entregada, con salvedad (la entrega real no se probó en vivo; ver Desviaciones).
  - `api/tests/portal/test_router_push.py` (`test_alta_201_y_repetida_200_sin_eco_de_secretos`, `test_otro_socio_con_llaves_distintas_409_y_la_de_a_sigue_viva`, `test_baja_204_logica_y_repetida_404`), `api/tests/members/test_push_endpoint_pure.py`, `api/tests/notifications/test_webpush_channel.py`, `test_sending_push.py` (`test_una_410_de_dos_da_de_baja_solo_la_muerta_y_el_aviso_sale_sent`), `api/tests/worker/test_push_tick.py`, `api/tests/cli/test_push_interval.py`, `test_vapid_keys.py`; confinamiento `test_third_party_confinement.py::test_pywebpush_y_requests_solo_en_el_canal_webpush`; licencias en `scripts/ci/licenses-exceptions.txt` y `NOTICE`; migraciones `0049`, `0052`; commits `623620e`, `16f9c80`, `1a81046`, `e9008e3`.
  - E2E `web/tests/e2e/stack/portal-push.spec.ts`: corrió en F5 con un par VAPID desechable (S10-D102; el service worker recibe el `push` por CDP). En V5 quedó omitida por no haber VAPID en desarrollo.
- US-195 · Aviso de récord nuevo: entregada, con la misma salvedad.
  - `api/tests/notifications/test_record_notice.py` (`test_el_aviso_y_el_record_van_en_la_misma_transaccion`, `test_el_evento_dos_veces_no_duplica`, `test_sin_autorizacion_de_datos_nace_skipped`, `test_anular_el_resultado_cierra_el_aviso_pending_y_no_toca_uno_sent`), `test_record_mark_text_pure.py`, `api/tests/athletes/test_record_notice_read.py`; migraciones `0051` y `0052`; commits `2ad954d`, `926806d`, `b729b45`.
  - Vivo: V4 demo 3 (al validar nace 1 récord y su aviso `push` queda `skipped` con `canal_no_configurado`, porque el navegador headless no concede el permiso).
- US-196 · Firma de respaldos por el bus: entregada.
  - `api/tests/core/test_backup_sign.py`, `api/tests/worker/test_backup_sign_job.py` (job registrado antes de `backup_check`), `test_backup_check_bus.py` (`test_ausente_con_llave_alerta_y_no_cambia_el_estado`, `test_una_firma_invalida_vuelve_corrupt_el_juego`), `api/tests/cli/test_backup_signature_cli.py`, `api/tests/crypto/test_sign_algorithm.py::test_backup_firma_con_ml_dsa_65_y_verifica_en_proceso`; migración `0053`; ADR-008; commits `821bda7`, `6d89026`, `ced50f2`.
  - Vivo: V3, ensayo N/N+1 (respaldo N da 0 y N+1 da 3 tras restaurar, 0 fallas) y `prod-smoke` local 337 ok y OpenBao 415 ok.
- US-197 · CBOM en CycloneDX: entregada.
  - `api/tests/crypto/test_cbom_cyclonedx_pure.py` (cumple el esquema 1.6), `test_router_cbom.py::test_cyclonedx_el_cuerpo_cumple_el_esquema_y_trae_una_llave_por_fila` y `test_format_json_explicito_es_el_mismo_cbom_de_siempre`, `api/tests/cli/test_cbom_cli.py`; front `ExportCbomButton.test.tsx`, `web/tests/e2e/stack/system-cbom.spec.ts`; commits `55ce682`, `f785d12`.
  - Vivo: V4 demo 5 (`bomFormat = CycloneDX`, `specVersion = 1.6`, 40 componentes, sin material privado).
- US-198 · Envoltura de llaves con ML-KEM-768: entregada.
  - `api/tests/crypto/test_kem.py` (vector congelado por SHA-256, 1.173 bytes), `test_envelope_kem.py`, `test_keyring_kem.py`, `test_custody_kem.py`, `test_wrap_readers.py`, `test_wrap_roundtrip_restart.py`; `api/tests/architecture/test_banned_imports.py::test_mlkem_y_hpke_solo_los_importa_kem_py`; `api/tests/core/test_config.py::test_crypto_wrap_alg_por_omision_es_la_envoltura_clasica`; migraciones `0054` a `0056`; ADR-009 y ADR-002 ajustado; commits `699db84`, `3e531fc`, `937e0ce`, `033857a`, `85dd8c7`.
  - Sin `liboqs`: rechazado por nombre en `scripts/ci/check-licenses-api.sh`.
- US-199 · Re-envoltura reanudable de DEK: entregada.
  - `api/tests/crypto/test_rewrap_keys.py` (`test_la_verificacion_fallida_deja_la_fila_intacta_incluida_la_etiqueta`, `test_max_keys_corta_la_tanda_deja_el_job_interrupted_y_se_reanuda`, `test_ida_a_ml_kem_y_vuelta_a_classic_deja_todo_como_estaba`), `test_rewrap_plan.py`, `test_rewrap_process_death.py` (4 pruebas, muerte real del proceso con `os._exit(77)`), `api/tests/cli/test_rewrap_keys_cli.py`, `api/tests/architecture/test_rewrap_guard.py`; migración `0057`; `docs/operacion/re-envoltura.md`; commits `7b4b89e`, `3085ccf`, `4c34cce`.
  - Vivo: V3, `rewrap-smoke.sh` en las dos variantes con 0 fallas.

Conteo del grupo: 15 de 15 entregadas.

### 2. Demos 1 a 6 (`docs/ddd/09_sprint_plan/SPRINT-10.md`)

- Demo 1 · Cuenta del portal: entregada. Evidencia: V4 demo 1 (SQL de `auth.users` y de `crypto_ops`, activación en otro contexto, login).
- Demo 2 · Acceso propio: entregada. Evidencia: V4 demo 2 (recibo ajeno 404, propio 200 PDF, anulado 404 y sin motivo) y `test_idor.py`.
- Demo 3 · Resultados: parcial.
  - Entregado en vivo: envío `pending` fuera del leaderboard, validar, descartar con motivo de lista cerrada, récord creado (V4).
  - No mostrado: «el socio recibe un aviso de récord». El aviso nació `skipped` (`canal_no_configurado`) y el envío por el tic del worker solo se probó con emisor simulado (`test_sending_push.py`, `test_record_notice.py`, `test_push_tick.py`). El rol coach en la bandeja no se usó en vivo (lo cubren las pruebas).
- Demo 4 · Mis datos: entregada. Evidencia: V4 demo 4 (teléfono 204 con recifrado y reindexado, `document`, `first_name`, `sex` y `birth_date` dan 422, documento enmascarado). El defecto hallado (la sesión del socio que cambia la clave) se corrigió en S10-D121 con prueba (`test_router_me_password.py`) y E2E (`portal-data.spec.ts`).
- Demo 5 · Respaldos firmados: entregada. Evidencia: V3 (ensayo N/N+1: N da 0 y N+1 da 3 tras restaurar; `openbao-api-smoke` exige `firma_bus = 1`) y `test_backup_check_bus.py`. En desarrollo `firma_bus = 1` no se logró (V2: sin `BACKUP_SIGN_PUBKEY`); se logró en el humo de Linux.
- Demo 6 · Re-envoltura y CBOM: parcial.
  - Entregado: `rewrap-keys` con confirmación, rol admin, respaldo firmado y guarda de base (`test_rewrap_guard.py`, `test_rewrap_keys_cli.py`); reanudación tras muerte real del proceso en `apex_test` (`test_rewrap_process_death.py`, R2); CBOM CycloneDX (V4 demo 5 del cuaderno); `CRYPTO_WRAP_ALG` en `classic` y 0 filas `kem` en `apex-db-1` (V2).
  - No logrado: la muerte del proceso a mitad dentro del smoke (tres intentos, el comando terminó antes del corte). La cubre R2.

Conteo del grupo: 4 de 6 entregadas y 2 parciales.

### 3. Condiciones C1 a C9 del informe de impacto (`sprint-10-impacto.md`, líneas 137 a 145)

- C1 · Registrar en DECISIONES y corregir `SPRINT-10.md`: entregada. S10-D8 y S10-D24 en `DECISIONES.md`; `SPRINT-10.md` lista `0045` a `0057` y dice que las `0090` a `0098` no existen; commit `436b602`.
- C2 · Respuesta a P1 y licencias antes de US-194: entregada. S10-D1; `scripts/ci/licenses-exceptions.txt` (líneas de `pywebpush` y `py-vapid`) y `NOTICE`.
- C3 · Respuestas a P2, P3 y P4 y punto de parada antes de ejecutar `rewrap-keys` fuera de bases desechables: entregada. S10-D2, S10-D3, S10-D18; `api/tests/architecture/test_rewrap_guard.py`; V2 comprueba 0 filas `kem` y 0 jobs `rewrap_dek` en `apex-db-1`.
- C4 · Decidir P6 y probar `upgrade` de `0044` a la cabeza con filas `local`, `openbao` y `sign`: entregada. S10-D6; `api/tests/migrations/test_0054_crypto_keys_wrap_alg.py::test_upgrade_desde_el_padre_llena_las_filas_sin_tocar_material_ni_updated_at`; V3 (despliegue de v1.0 sobre v0.6.0 hasta `0059`, y `downgrade` a `0044`, salida 0).
- C5 · `grants.sql`, `test_db_grants.py`, triggers y `__audit_exclude__` con cada migración: entregada. V2 punto 6 (privilegios de `backup_signatures`, `push_subscriptions`, `auth.users`, `wod_results` comprobados con `has_table_privilege`); `api/tests/architecture/test_audited_tables.py::test_push_subscriptions_es_requerida_declara_sujeto_y_excluye_endpoint_y_llaves`; `dbsetup` «34 tablas clasificadas».
- C6 · `test_me_routes_owner_only.py` y anti IDOR antes de la primera ruta `/me`: entregada. W0-3 (`34fe18f`) y A4 (`0ecc519`) preceden a B1 (`4521afa`); `test_idor.py`.
- C7 · Decidir P5 y P7, cubetas `USER_*` y `VAPID_*` antes de las rutas: entregada. S10-D4, S10-D43; commit `f0320f1` (W0-2); `api/tests/core/test_vapid_private_exposed.py`.
- C8 · Partir `auth/users.py`, `notifications/sending.py`, `members/service.py` y `core/config.py`: entregada. S10-D44; `auth/user_reads.py` (commit `155a949`), `notifications/sending_email.py` y `sending_push.py` (`4a6d6ae`), `core/config_portal.py`, `core/crypto/service_rules.py` (`7863527`); CLAUDE.md los registra.
- C9 · Comprobar ML-KEM-768 y ML-DSA-65 dentro de la imagen Linux antes de fijar P2: entregada. W0-5, S10-D2 y S10-D78; `api/tests/crypto/test_pq_primitives.py` (9 pruebas, 938 pasan) y sonda de Transit con `mldsa-65`.

Conteo del grupo: 9 de 9 entregadas.

### 4. Hallazgos de la revisión de seguridad del diseño (`sprint-10-seguridad-diseno.md`)

- H-1 · `apxk1` no autenticada: entregada. Formato con etiqueta HMAC de 32 bytes y largo fijo 1.173 (K0, S10-D48). `api/tests/crypto/test_envelope_kem.py::test_una_dek_sellada_por_quien_solo_tiene_la_publica_no_abre`, `test_una_fila_con_la_publica_alterada_igual_se_sella_con_la_derivada`; `test_keyring_kem.py::test_una_fila_apxk1_plantada_con_una_dek_conocida_no_entra_y_deja_alerta`; `test_rewrap_keys.py::test_la_verificacion_fallida_deja_la_fila_intacta_incluida_la_etiqueta`; commits `699db84`, `937e0ce`.
- H-2 · Correo del socio en claro en `auth.users`: entregada. S10-D22 y S10-D26 (cifrado con índice ciego, clase `auth.login_email`); `0046`; `api/tests/auth/test_login_email.py`, `test_users_list_members.py`; V4 demo 1 (`email` nulo, `email_cipher` con `apx1.`); V2 punto 6.
- M-1 · Socio dado de baja con sesiones vivas: entregada. `api/tests/auth/test_member_principal.py::test_refresh_de_un_socio_de_baja_da_401_con_la_cookie_borrada` y `test_reactivar_al_socio_no_revive_la_sesion_de_antes_de_la_baja`; `test_revoke_for_member.py`; commits `424c590`, `0ecc519`.
- M-2 · Lista blanca de `PATCH /me`: entregada. `test_router_me.py::test_patch_con_un_campo_prohibido_da_422_con_su_field_y_no_cambia_nada`; V4 demo 4.
- M-3 · `GET /me` con documento completo: entregada. `test_get_trae_la_forma_exacta_con_el_documento_enmascarado`, `test_get_no_descifra_el_documento_para_reveal_y_audita_una_vez`; S10-D84.
- M-4 · Recibo de un pago anulado: entregada. `test_router_payments.py::test_el_recibo_ajeno_anulado_o_inexistente_da_404_payment_not_found`; V4 demo 2.
- M-5 · Motivo de descarte de lista cerrada: entregada. `test_reject_service.py::test_el_texto_libre_se_rechaza_en_el_esquema`, `test_el_motivo_no_esta_en_los_logs`; `0048`.
- M-6 · SSRF por el `endpoint`: entregada. `api/tests/members/test_push_endpoint_pure.py::test_formas_y_anfitriones_malos`; `test_webpush_channel.py::test_un_anfitrion_no_permitido_no_sale_y_es_refused` y `test_la_sesion_no_sigue_redirecciones_ni_lee_el_entorno`.
- M-7 · Llave privada VAPID fuera del api: entregada. `api/tests/core/test_vapid_private_exposed.py::test_con_la_privada_el_api_no_arranca_y_el_log_no_la_lleva`; S10-D111 (`test_compose_config.sh`); `main._forbid_exposed_vapid_private` (V7, SEC-L1).
- M-8 · `endpoint` en logs de terceros: entregada. `api/tests/core/test_logging_third_party.py`.
- M-9 · Un socio llenando tablas sin borrado: entregada. Cubetas `portal-write`, `portal-write-day`, `portal-reveal` y `portal-receipt` (S10-D43); `test_router_payments.py::test_el_recibo_consume_las_cubetas_por_minuto_y_por_dia`, `test_router_metrics.py::test_el_alta_consume_las_cubetas_de_escritura`, `test_router_me.py::test_patch_consume_las_cubetas_de_escritura`.
- M-10 · Adivinar la contraseña actual: entregada. Cubeta `password-change` y `location = /api/v1/me/password` en Nginx; `api/tests/auth/test_change_password_limits.py::test_tras_cinco_fallos_el_usuario_recibe_429_aunque_acierte`.
- M-11 · Semilla ML-KEM residente en el keyring: entregada. `test_keyring_kem.py::test_la_kem_no_es_una_llave_cargada_ni_deja_material_de_64_bytes`; `test_envelope_kem.py::test_la_semilla_queda_en_ceros_tras_sellar_y_tras_abrir`.
- M-12 · Segunda llave de firma visible al api: entregada. `api/tests/crypto/test_exposure.py::test_la_llave_mldsa_en_la_raiz_o_en_jwt_tambien`, `test_el_arranque_del_api_falla_con_sign_mldsa65_key_en_custody`, `test_cualquier_nombre_sign_guion_key_cuenta`; `core/crypto/exposure.py` (patrón `sign-*.key`).
- L-1 · `activation_url` solo si el correo no salió: entregada. `test_portal_account_service.py::test_si_el_correo_salio_activation_url_es_nulo_y_va_al_correo_del_socio`.
- L-2 · Suscripción con el `endpoint` de otro socio: entregada. `test_router_push.py::test_otro_socio_con_llaves_distintas_409_y_la_de_a_sigue_viva`.
- L-3 · Contenido del push y URL fija: entregada. `test_webpush_channel.py::test_la_lista_fija_de_urls_es_la_del_plan` y `test_una_url_fuera_de_la_lista_cae_a_mi`; `api/tests/notifications/test_rules_pure.py` (`VARIABLES_BY_TRIGGER`); `web/tests/unit/sw.test.ts`.
- L-4 · `sw.js` con CSP propia: entregada. `infra/nginx/default.conf` (`location = /sw.js`, línea 165); `scripts/ci/test_nginx_conf.sh`; `web/tests/unit/sw.test.ts`.
- L-5 · Intervalo leído con la misma cota: entregada. `api/tests/notifications/test_channels_tolerant_interval.py`; `test_push_interval.py::test_fuera_de_cota_sale_con_2_y_dice_el_rango_sin_escribir`.
- L-6 · Notas del coach visibles al socio: entregada. `docs/operacion/portal.md` (nota L-6) y ayuda en el panel (`82960b9`).
- L-7 · Autovalidación: entregada, con cambio. `api/tests/results/test_router_validate.py::test_un_coach_con_el_mismo_member_id_recibe_403` y `test_un_admin_con_el_mismo_member_id_tambien_recibe_403`. El plan dejaba pasar al admin; V7 (SEC-L4) lo bloqueó también (ver Desviaciones).
- L-8 · Fila inválida de firma de respaldo: entregada. `api/tests/core/test_backup_sign.py::test_con_una_fila_invalida_de_la_misma_llave_alerta_y_no_firma`; único `(manifest_sha256, key_id)` confirmado en V2.
- L-9 · CLI `cbom` exige admin en producción: entregada. `api/tests/cli/test_cbom_cli.py::test_en_produccion_sin_as_sale_con_2_sin_cuerpo_ni_auditoria`.
- L-10 · CHECK de forma de las clásicas: entregada. `0056` (`apxw1`, `vault:v`, 1.173); `api/tests/migrations/test_0056_crypto_keys_purpose_kem.py::test_forma_de_las_envolturas_clasicas_y_de_referencia`.
- L-11 · OpenBao: `apex-api.hcl` sin la llave y `exportable=false`: entregada. `api/tests/architecture/test_openbao_policies.py` (`exportable=false` y `allow_plaintext_backup=false`); `docs/operacion/openbao.md` línea 107 (`--reissue-tokens` cambia TODOS los tokens).
- L-12 · Dos semillas distintas y autoverificación: entregada. `api/tests/cli/test_keys_layout_sign.py::test_init_keys_rechaza_dos_semillas_iguales`; `test_init_keys_data_class.py::test_backup_signature_con_openbao_crea_la_fila_mldsa_y_se_autoverifica`.

Conteo del grupo (2 H, 12 M, 12 L): 26 de 26 entregadas.

### 5. Decisiones S10-D1 a S10-D22

- S10-D1 · `py-vapid` aceptada: entregada (`licenses-exceptions.txt`, `NOTICE`, `test_third_party_confinement.py`).
- S10-D2 · ML-KEM y ML-DSA con `cryptography`, sin `liboqs`: entregada (`test_pq_primitives.py`, `test_mlkem_y_hpke_solo_los_importa_kem_py`).
- S10-D3 · `rewrap-keys` solo en bases de prueba: entregada (`test_rewrap_guard.py`; V2: ninguna fila `kem` en `apex-db-1`; X2 con guardas `*_smoke`).
- S10-D4 · Intervalo del push por consola: entregada (`cli_ops/push_interval.py`, `test_push_interval.py`, V2: 300 a 120 y de vuelta).
- S10-D5 · Firma del bus convive con minisign: entregada (`test_backup_sign_job.py::test_con_minisign_invalida_no_firma_y_deja_la_alarma_a_backup_check`).
- S10-D6 · Llenado de `wrap_algorithm` dentro de la migración: entregada (`0054`, `test_0054...::test_upgrade_desde_el_padre_llena_las_filas_sin_tocar_material_ni_updated_at`).
- S10-D7 · `hide_on_tv` fuera de v1.0: entregada como exclusión decidida (`docs/BRECHAS.md` filas 17.4 y 18.9 con dueño «posterior a v1.0»).
- S10-D8 · Numeración real de migraciones: entregada (`SPRINT-10.md`).
- S10-D9 · Hallazgos del código: entregada; corregida por S10-D12.
- S10-D10 · Deuda del `prod-smoke` con el api en OpenBao: entregada (X1, commit `1dec647`; V3 variante OpenBao 415 ok).
- S10-D11 · CI con la etiqueta fija: entregada (commit `b7f20d9`, fuera de plan).
- S10-D12 · Puerto `MemberPort`: entregada (`auth/member_port.py`, `test_member_port.py`).
- S10-D13 · El socio ve sus pagos anulados sin motivo ni recibo: entregada (V4 demo 2).
- S10-D14 · El coach descarta un envío: entregada (`test_router_validate.py::test_descartar_responde_200_y_el_socio_deja_de_tenerlo_vigente`).
- S10-D15 · La autorización de datos sigue siendo del admin: entregada (409 `consent_required` en `test_router_channels.py`; BRECHAS 18.9).
- S10-D16 · Manifiesto web mínimo: entregada (`web/public/manifest.webmanifest`, `sw.js`, `location` de Nginx).
- S10-D17 · Respaldo sin firma del bus solo alerta: entregada (`test_backup_check_bus.py::test_ausente_con_llave_alerta_y_no_cambia_el_estado`).
- S10-D18 · ML-KEM apagado por defecto: entregada (`test_config.py::test_crypto_wrap_alg_por_omision_es_la_envoltura_clasica`; V2: 0 filas `ML-KEM-768`).
- S10-D19 · `bootstrap.sh --reissue-tokens` como paso documentado de v1.0 con OpenBao: parcial. Documentado y con su advertencia en `docs/operacion/openbao.md` (líneas 91 a 107), pero NO aparece en `docs/operacion/actualizar.md` (0 menciones; la decisión pedía la guía de actualización) y no se ejecutó en `apex-smoke` (V3: «no probado en vivo»).
- S10-D20 · `rewrap-keys --to classic` y `--max-keys`: entregada (`test_rewrap_keys.py::test_ida_a_ml_kem_y_vuelta_a_classic_deja_todo_como_estaba` y `test_max_keys_corta_la_tanda_deja_el_job_interrupted_y_se_reanuda`).
- S10-D21 · Correcciones del diseño de seguridad: entregada (sección 4 de este documento).
- S10-D22 · Correo de acceso cifrado con índice ciego: entregada (`0046`, `login_email.py`; V4 demo 1).

Conteo del grupo: 21 de 22 entregadas y 1 parcial (S10-D19).

### Estado de las waves (para el contexto de los conteos)

- Los 47 slices de construcción (5 + 9 + 3 + 8 + 5 + 7 + 2 + 4 + 4) tienen commit propio en la rama (se comprobó con `git log` slice por slice, de `3c79cf8` a `f785d12`).
- Wave V: V2, V3, V4, V5, V6 y V7 tienen sección en el cuaderno. V1 está casi completa (api, web y siete de ocho scripts de infra; `test_infra_scripts` figura como `<pendiente>`). V8 (`verify-delivery` con TLS) es este mismo ejercicio y su pilar 2 es del orquestador. V9 (release `1.0.0`, push y limpieza) no se ha hecho.

## Desviaciones

Fuera de alcance, no logrado o diferido:
- La entrega real de web push no se probó en vivo. Chromium headless deja el permiso en «Bloqueadas por el navegador» y no se crea ninguna suscripción (V5; 0 filas en `members.push_subscriptions`). La cubren `test_webpush_channel.py`, `test_sending_push.py` y el E2E `portal-push.spec.ts` con suscripción ficticia y `push` entregado por CDP (S10-D102, corrido solo en F5; en V5 omitido por no haber VAPID). Que la notificación aparezca en pantalla no se probó de forma automática. El plan lo aceptaba como «no probado» (riesgo 9).
- `bootstrap.sh --reissue-tokens` no se ejecutó en vivo (necesita TTY y las llaves de desello; V3). Además falta su paso en `docs/operacion/actualizar.md` (ver S10-D19).
- La muerte del proceso a mitad de `rewrap-keys` no se reprodujo en el smoke (tres intentos; V3). Además, el sellado a mitad de `rewrap-smoke` se omite en Git Bash de Windows porque el descriptor 7 no se hereda (S10-D95). Queda cubierta por R2 sobre `apex_test`.
- ML-KEM-768 apagado por defecto por decisión del usuario (S10-D18, S10-D51): `CRYPTO_WRAP_ALG = classic`, ninguna base real tiene filas `kem` o `ML-KEM-768` (V2 y cierre de la Wave 3e).
- `rewrap-keys` solo corre sobre bases de prueba (S10-D3); nadie lo ejecutó sobre `apex-db-1`, ni se pasó la bandera de base real.
- `hide_on_tv`, rotación de la fila `kem`, autorización de datos desde el portal y modo sin conexión quedan fuera de v1.0 (S10-D7, S10-D15, S10-D16; BRECHAS 17.4 y 18.9).
- V2: no existe un hash de las columnas cifradas anterior a `0054`; solo el volcado `sprint-10-antes-0054.dump`. No se puede afirmar «idéntico» (se anotó un hash actual como referencia).
- V2: en desarrollo `firma_bus = 1` no se logró (sin `BACKUP_SIGN_PUBKEY` ni manifiesto avalado); se logró en el humo de Linux (V3).
- En el rollback, el `downgrade` no es posible sobre `apex_smoke` por las filas `kem` (`0054`, `0056` y `0057` se niegan por diseño); se probó en una base aparte `apex_rb_smoke` (V3; `actualizar.md`, «Volver de v1.0 a v0.6»).
- V1: `test_infra_scripts` sin resultado anotado (`<pendiente>`; en la Wave 3e tardó más de 30 minutos y pasó). V9 sin hacer.
- Demo 3 sin el aviso de récord recibido, y Demo 6 sin la muerte en el humo (ver demos).
- Las 117 pruebas omitidas del api son de entorno (OpenBao real, `cmd.exe`, modo POSIX en NTFS, `age`, `mkfifo`); ninguna oculta una prueba de producto (cierre de la Wave 3e).

Añadido sobre el plan:
- Migraciones `0058` (índice parcial de «mis resultados» con descartados) y `0059` (trigger `push_subscriptions_no_revive`): el plan decía 13 migraciones hasta `0057`; ahora son 15 (S10-D106, V7).
- Correcciones de la revisión de Fase 4 (S10-D106 y S10-D107): bloqueo del socio que caduca (`LOGIN_MEMBER_LOCK_MINUTES`), intervalo del tic de push, `CONNECTION LIMIT 8` del worker, `lock_timeout` de Alembic, `scaled_movement_ids` en las filas del WOD, comprobación `vapid_private_key_exposed`.
- S10-D11: arreglo de CI con la etiqueta fija (`b7f20d9`), fuera de plan.
- Defectos hallados y corregidos durante V: `rewrap-keys` sin actor en la firma del bus (S10-D113); guiones de humo (S10-D112, D114 a D118); `POST /me/password` cortaba la sesión del propio socio (S10-D121); Seq Scan en «mis resultados» (S10-D119); pruebas inestables o desactualizadas (S10-D108, D110, D120, D122); `react-router` 7.18.7 por avisos de `npm audit` (S10-D109).
- Dos revisiones extra (cinco revisores de solo lectura en V7 y las revisiones por slice) con 0 CRITICAL y 0 HIGH.

Cambiado respecto del plan:
- L-7: el plan dejaba pasar al admin; V7 (SEC-L4) bloquea la autovalidación también al admin (`test_un_admin_con_el_mismo_member_id_tambien_recibe_403`).
- S10-D34: descartar sí necesitó una migración (`0048`); el blueprint decía que no.
- S10-D82: `wod_not_scored` responde 422 y no 409 también en el portal.
- S10-D83: el quiosco puede reemplazar un `pending` del portal (efecto buscado).
- S10-D12: puerto `MemberPort` en lugar de la arista `auth -> members`.
- El plan conjunto se aprobó con 45 slices (`a35a8f7`); el cierre es de 47 (se sumaron A2-0 y G0 por S10-D71 y S10-D74).
- Las pruebas de rendimiento (`-m perf`) no son gate; V6 corrió las 48 y sumó `test_portal_reads_perf.py`.
- Número de rutas nuevas del api (25 según `SPRINT-10.md`): no se contó en este pilar; queda para la comprobación de `docs/openapi.json`.

## Conteo

- Historias US-185 a US-199: 15 de 15 entregadas (US-194 y US-195 con la salvedad de la entrega real de push).
- Demos 1 a 6: 4 de 6 entregadas, 2 parciales (demo 3 y demo 6).
- Condiciones C1 a C9: 9 de 9 entregadas.
- Hallazgos de seguridad (H-1, H-2, M-1 a M-12, L-1 a L-12): 26 de 26 entregados.
- Decisiones S10-D1 a S10-D22: 21 de 22 entregadas, 1 parcial (S10-D19).
- Total: 75 de 78 entregados (15 + 4 + 9 + 26 + 21), 3 parciales (demo 3, demo 6 y S10-D19) y 0 no entregados.
- Sin puntero verificado: ninguno de los 78 ítems quedó sin evidencia. Lo que no se pudo comprobar leyendo (fuera de este pilar): el número exacto de rutas nuevas, el resultado de `test_infra_scripts` y todo lo que pertenece al sistema vivo.

## Pilar 2 · sistema real

Corrida del 2026-12-09 sobre `6f6ad49c93fc`, en el stack de desarrollo con Caddy (perfil `tls`, CA interna, `https://apex.localhost:8443`). El `.env` tuvo cambios temporales y se restauró: `cmp` en silencio. La evidencia está en `scratchpad/v8/`.

1. **Artefactos actuales: PASS.** `org.opencontainers.image.revision` vale `6f6ad49c93fc` en api, worker y web; `APP_VERSION` en api y worker; `/health.version` igual.
2. **TLS: PASS.**
   - `tls-smoke.sh` con el pin `openssl=3.5.10-r0` dio exit 0 y «todo en verde»: X25519MLKEM768, TLS 1.1 rechazado, 308, HSTS, CSP y limitador por IP real. El pin viejo, 3.5.9-r0, ya no existía: S10-D124.
   - La cookie `apex_refresh` sale `HttpOnly`, `Secure` y `SameSite=Strict`, vista en la interfaz.
   - `isSecureContext = true`.
3. **Cuenta del portal: PASS.** Tres socios ficticios «Prueba S10 V8 …», cada uno con su acceso creado desde la ficha, activado con el enlace en otro contexto y con login.
4. **Las cinco pestañas: PASS.** Inicio, Pagos, WODs, Progreso y Yo, con 0 errores de consola.
5. **Enviar, validar y descartar: PASS.**
   - El socio envió 60 kg desde `/mi/wods` y vio «Por validar».
   - El admin validó por la pestaña «Por validar» y el resultado quedó `validated`. La segunda validación por API dio 409, lo que prueba la idempotencia.
   - Otro socio fue descartado con «Marca incorrecta» y vio «Descartado».
6. **Aviso de récord: PASS, con límite.** Hay 1 récord y 1 aviso `push` en `skipped` con `canal_no_configurado`: no hay suscripción. En el stack de desarrollo no existe un emisor sustituido. Lo cubren `tests/worker/test_notify_push.py` (canal falso), `tests/notifications/test_sending_push.py` y `test_webpush_channel.py`.
7. **Intervalo por consola: PASS la consola, NO PROBADO el efecto en vivo.**
   - `push-interval` mostró «300 s (push apagado)». `--set 60 --as <admin>` y la vuelta con `--set 300` salieron con 0.
   - El worker no se reinició, y el tic corrió cada 30 s (08:18:04, 08:18:34, 08:19:04, 08:19:34).
   - Con el canal apagado, el tic no deja línea en el log: LOW aceptado en S10-D124.
8. **Medidas: PASS.** Una lectura de `GET /me/metrics` dejó exactamente 1 `reveal` en `audit_log` y 1 `decrypt` de `athlete.metric` (`purpose reveal`) en `crypto_ops`.
9. **Baja con sesión abierta: PASS.** `GET /me` daba 200. Tras la baja, `/me` y `/me/summary` dan 401 de inmediato, `POST /auth/refresh` da 401 y al recargar el socio cae en `/login`.
10. **Al final:**
    - `verify-audit`: PASS. Cadena íntegra hasta el seq 15.985 y 21 de 21 firmas.
    - `verify-backup`: NO PROBADO en desarrollo. El respaldo de desarrollo no tiene `BACKUP_AGE_RECIPIENT` ni `BACKUP_SIGN_PUBKEY`, y `backup_check` sale `stale` con el manifiesto de hace 631 h. La cadena completa (respaldo, `backup_sign`, `backup_check` y `verify-backup` con 0) la probó V3 en `apex-smoke`, con 337 y 415 comprobaciones ok.

Restauración: Caddy retirado, api, worker y web sin perfil, `/health` ok con la misma versión y `localhost:8180` sirviendo.

Datos: seis socios «Prueba S10 V8 …» dados de baja, dos resultados en el WOD del 2026-12-09 (uno validado y otro descartado), 1 récord, 1 medida y 1 aviso push `skipped`. `push-interval` queda en 300 explícito.

## Veredicto

- Pilar 1: 75 de 78 entregados, 3 parciales y 0 no entregados.
  - Demo 3: la entrega push real no se probó en vivo.
  - Demo 6: la muerte del proceso a mitad no se logró en el smoke; la cubre R2.
  - S10-D19: `--reissue-tokens` quedó documentado en S10-D123, pero no se corrió en vivo.
- Pilar 2: los 10 pasos PASS, salvo tres que quedan NO PROBADOS: el efecto en vivo del intervalo y la entrega push (ambos sin VAPID en desarrollo y con headless) y `verify-backup` en desarrollo (probado en V3). 0 defectos de producto en V8.
- Defectos encontrados y corregidos en la wave V: `/me/password` (S10-D121, V4), el `Seq Scan` de «mis resultados» (S10-D119, V6), las specs de preview (S10-D122, V5), el pin de openssl (S10-D124) y los cinco guiones de humo (S10-D114 a D118, V3).
