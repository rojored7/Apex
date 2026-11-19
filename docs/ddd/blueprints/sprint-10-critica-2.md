# Crítica adversarial 2 · Plan del Sprint 10 (v1.0)

Plan criticado: `docs/ddd/blueprints/sprint-10-plan.md` con la sección 9 (S10-D64 a S10-D70), HEAD `ae6e8ec`.
Método: lectura del código real (Read, Grep, Glob). Sin suite, sin contenedores.

## Veredicto: RECHAZADO (enmendable en sitio, sin rediseño)

De las siete enmiendas, cuatro cierran su hallazgo (S10-D66, D67, D69, D70). Tres no lo cierran como están escritas: S10-D65 rompe dos pruebas de arquitectura que no nombra y su gate es inválido; S10-D68 parte de un supuesto falso sobre el CLI; y el login del socio por índice ciego (S10-D26) falla en el commit por falta de actor. Con los hallazgos 1 a 3 corregidos en el plan pasa a APROBADO CON OBSERVACIONES; basta comprobar el texto de esas tres enmiendas. No hay CRITICAL ni se reabre ninguna decisión S10-D1 a D22.

### Hallazgos críticos (bloquean)

1. [HIGH] S10-D65: mover `count_rows_by_key`, `count_audit_blobs` y `retire_key` a `service_retire.py` pone en rojo pruebas de arquitectura que la enmienda no nombra, y el gate de `G0` no arranca.
   - `test_guarded_calls.py:434-436, 442-444, 456-480`: `with_for_update` en `core/crypto/` solo en `service.py` y `migration.py`, y `count_rows_by_key` con `FOR UPDATE` dentro de `service.py` (`service.py:512` `_lock_key`, `:524`).
   - `test_sql_literals_constant.py:199-208`: `AUDIT_BLOBS_BY_KEY_SQL` debe ser constante de `service.py` y usarse ahí (`count_audit_blobs`, `service.py:541`).
   - `next_key_state` y `validate_reason` se usan dentro de `service.py` (272, 321, 480) y lo movido necesita `_run` (158): ciclo si se reexporta.
   - `slice-gate.sh:133` rechaza carpetas como argumento (`tests/crypto`).
   - `test_core_import_direction.py:213` y `test_third_party_confinement.py:173-178` dejarían de vigilar el archivo nuevo sin fallar.
   - Corrección A (recomendada): sacar solo lo puro a `core/crypto/service_rules.py` (`next_key_state`, `InvalidTransition`, `KeyEvent`, `validate_reason` y sus expresiones, `_SIGNATURES`, `_signatures_reference`, `recent_kek_verify`), sin importar `service.py`; lo que bloquea se queda. Libera unas 70 líneas; medir el margen en `G0`. Gates no sellantes `cli` (`test_retire_key_cli.py`, `test_rotate_key_cli.py`), `attachments` (`test_reencrypt.py`), `athletes` (`test_metric_rotation.py`) y sello `slice-gate.sh crypto` sin lista.

2. [HIGH] S10-D68 afirma «El CLI tiene `crypto_runtime`», pero `issue-reset-link` y `unlock-user` abren `cli_runtime` (`cli_ops/accounts.py:80, 128`); `blind_index` exige keyring (`bus.py:138`, `keyring.py:191-194`); `resolve_actor` llama `ids_by_email` en todo comando (`cli_base.py:40-51`). Con D68 literal un `--as` mal escrito da excepción sin capturar; pasar `accounts.py` a `crypto_runtime` rompe `unlock-user` de un admin durante un sellado (`cli_base.py:173-179`) y puede crear llaves.
   - Corrección: `ids_by_email` intacta; función nueva `auth.service.account_id_by_login_email` (personal primero, luego `login_email.find_member_user`), solo para `_admin_actor_and_target`; `accounts.py` sigue en `cli_runtime` y carga el keyring bajo demanda (`persist=False`, sin firma) con una ayuda de `cli_base`; con `CryptoError` sale con 2. Prueba: con el custodio sellado, `unlock-user` de un admin sale con 0 y el de un socio con 2. A2 lista `cli_ops/accounts.py`, `cli_base.py` y un gate `cli`.

3. [HIGH] El login de un socio por índice ciego falla en el commit por falta de actor: `blind_index` anota una fila `index` en `crypto_ops` (`bus.py:140-146`, `oplog.py:99`) antes de cualquier `actor_scope` (`sessions.py:373`); el commit materializa en modo estricto y `get_actor()` lanza `MissingActorError` (`oplog.py:169-172, 200-207`). `forgot_deliver` tiene el mismo riesgo.
   - Corrección: `find_member_user` corre dentro de `actor_scope(SYSTEM_USER_ID)`; un correo inexistente no deja fila (sin commit; `after_soft_rollback`). Pruebas en A2: login correcto de socio deja exactamente una fila `index` de `auth.login_email` con el usuario técnico; correo inexistente, cero; `forgot_deliver` de un socio no falla por actor.

### Observaciones

4. [MEDIUM] `MemberPort` (S10-D25) no tiene lectura de nombres por lote. Corrección: A1 nace con `names(session, member_ids) -> dict[UUID, str]` sobre `members.service.names_for` (`members/service.py:667`); A2 suma `auth/user_reads.py`.
5. [MEDIUM] Las pruebas nuevas de D64 y D68 no están en ningún gate. Corrección: gates no sellantes `dashboard`, `audit`, `results`, `athletes` y `cli`; las dos de `tests/auth/` entran al sello de A2.
6. [MEDIUM] A2 creció demasiado. Corrección: slice `A2-0` previo que parte `users.py` a `user_reads.py` sin cambio de comportamiento (`names_for`, `user_names_for`, `user_refs_for`, `_display_name`, `search_user_ids`, `ids_by_email`, `SYSTEM_DISPLAY_NAME`, `USER_SEARCH_LIMIT`). Conteo: 47 slices.
7. [MEDIUM] S10-D68 solo nombra `ACCOUNT_BUCKET`; `unlock` olvida también `ACCOUNT_GLOBAL_BUCKET` (`users.py:705-706`); la clave real es `f"{correo}|{red}"` (`sessions.py:372`) y `forget` borra por prefijo (`ratelimit.py:165-177`); `FORGOT_ACCOUNT_BUCKET` usa el correo tecleado (`links.py:176-181`). Corrección: claves `idx:<hex>|<red>` e `idx:<hex>` para un socio; `unlock` olvida las dos con `email_idx`; orden en login: búsqueda, claves, reserva; con el custodio sellado la clave cae al correo tecleado, solo en memoria, y `forgot` sigue así: residual aceptado con número.
8. [LOW] `UserSummary.email` es `str` (`auth/schemas.py:48`, `sessions.py:353`). Corrección: `str | None`, nulo para `member`; el front toma el correo de `/auth/me`.
9. [LOW] S10-D70 punto 14: `test_env_example.py:195, 457, 486` admiten `_PER_15MIN`; `test_user_limits_catalog.py` no mira sufijos; 20 por hora no equivale a 5 cada 15 minutos. Corrección: fijar `USER_PASSWORD_CHANGE_LIMIT_PER_15MIN` con ventana 900 y decir que convive con `CHANGE_PASSWORD_BUCKET` (`users.py:104-110`, fallos de la contraseña actual).
10. [LOW] `wave0-gate.sh` termina en `slice-gate.sh architecture` (`wave0-gate.sh:96`): en G1 el gate `crypto` queda como no sellante previo.
11. [LOW] Con D64, la búsqueda por actor (`audit/queries.py:230, 285`) no coincide con lo que se muestra para un socio, y `members.history -> audit -> auth -> puerto -> members` llega a profundidad 3 (G-04 permite 2). Anotar como residual aceptado.
12. [LOW] La Wave 3d tiene 5 slices con `G0`; S10-D66 no incluye A2 entre los slices que tocan `test_no_cross_models.py`.

### Supuestos verificados

- D64 no reabre el ciclo `auth -> members` (`test_service_import_graph.py:139-146`).
- `ids_by_email` puede moverse (`users.py:156-164`; llamadores `cli_base.py:40`, `accounts.py:103`).
- La partición no rompe pruebas que miran `users.py` (`test_service_import_graph.py:669-674`).
- `audit` ya tolera el correo nulo (`audit/schemas.py:106`, `audit/queries.py:215`).
- `web/system` es módulo válido (`slice-gate.sh:166`).
- `up -d --no-build --force-recreate` sirve en desarrollo (`infra/compose.dev.yml:38-40, 54-56`).
- S10-D66, D69 y D70 (puntos 9, 10, 11 y 13) cierran su hallazgo.

No verificado: `tests/conftest.py`, `infra/compose.yml`, `infra/deploy.sh`, pruebas de `web/`, y las líneas que necesitan G3, K1 a K4 y R1 en `service.py`.
