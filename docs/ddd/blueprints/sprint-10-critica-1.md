# Crítica adversarial 1 · Plan del Sprint 10 (v1.0)

Plan criticado: docs/ddd/blueprints/sprint-10-plan.md (HEAD a35a8f7)
Método: lectura del código real (Read, Grep, Glob). Sin suite, sin contenedores.

## Veredicto: RECHAZADO (enmendable en sitio, sin rediseño)

El diseño aguanta: la cadena de migraciones, la guarda diferida de `crypto_keys`, `0048`, los lectores de la envoltura y los nombres de gate resistieron el ataque. Lo que bloquea son dos huecos HIGH que obligarían a salirse del plan a mitad de un slice, y un tercero MEDIUM que rompe el gate de C1 y C2 con archivos que el plan no lista. Con los puntos 1 a 3 corregidos en el propio documento pasa a APROBADO CON OBSERVACIONES. No hay CRITICAL.

### Hallazgos críticos (bloquean)

1. [HIGH] Un usuario `member` con `email` nulo rompe los nombres de actor en todo el panel, y el plan no lo decide ni lo prueba.
   - Evidencia:
     - `api/src/app/modules/auth/users.py:181-185`: `_display_name(user_id, email: str)` hace `email.split("@", 1)[0]`.
     - `users.py:194-198`: `user_refs_for` arma `UserRef(email=fila.email, display_name=_display_name(...))`. `users.py:152-153`: `names_for` devuelve `fila.email`.
     - Consumidores de `user_names_for` o `user_refs_for`: `dashboard/service.py:202`, `audit/queries.py:237, 248, 292`, `results/reads.py:181`, `athletes/metrics.py:105, 122, 245`, `athletes/records.py:306, 349, 446`, `classes/queries.py:127`.
   - Por qué rompe: desde C1, B4, D1 y D2 el socio es actor (`recorded_by`, `created_by`, `audit_log.user_id`). Con S10-D26 su `auth.users.email` es nulo. La primera escritura del portal deja en 500 el inicio del panel, la lista de auditoría, los resultados del WOD (la bandeja de C2) y las medidas que ve el coach.
   - El plan no dice cómo se llama ese actor, y ninguna prueba de A2 lo cubre.
   - Agravante: S10-D44 remite al blueprint, que dice «`auth/users.py` (725): no se toca» (`sprint-10-blueprint-portal.md:121`), pero A2 y A4 lo listan como modificado. Quedan 75 líneas de margen y ninguna partición prevista.
   - Corrección:
     - Decisión nueva: `display_name` de una cuenta `member` (un literal como «Socio», o el nombre del socio resuelto por quien llama con `member_id`; nunca descifrar el correo); `UserRef.email` pasa a `str | None`; `names_for` filtra o devuelve un texto fijo.
     - En A2, prueba `tests/auth/test_user_refs_member.py` y una por consumidor (dashboard, audit, `results/reads`, `athletes/metrics`) con un actor `member`.
     - Partición explícita de `users.py` (por ejemplo `auth/user_reads.py` con `names_for`, `user_refs_for` y `search_user_ids`), con su alta en `PRIVATE_HELPERS`.
     - El front ya tolera `user_email` nulo (`web/src/features/system/schemas.ts:321`).

2. [HIGH] `core/crypto/service.py` tiene un tope de 593 líneas y hoy mide 589; seis slices lo modifican.
   - Evidencia:
     - `api/tests/architecture/test_file_and_function_size.py:136, 144-146`: `MAX_LINEAS_SERVICE_S6_B1 = 593`.
     - El archivo mide 589 (conteo por Grep).
     - El plan lo lista en G3, K1, K2, K3, K4 y R1.
     - El blueprint afirma lo contrario: «`service.py` (589) no crece» (`sprint-10-blueprint-cripto.md:177`).
     - Mismo archivo de pruebas, línea 189: `cli_ops/retire_key.py` tiene tope 200 y mide 196.
   - Por qué rompe: `tests/architecture` corre en todos los gates. El primer slice que sume cinco líneas queda en rojo y hay que partir un archivo fuera del plan.
   - Corrección:
     - Añadir a S10-D44 la extracción antes de G3. Por ejemplo `core/crypto/service_retire.py` con `retire_key`, `_signatures_reference`, `count_*` y `next_key_state`, reexportados por `service.py`.
     - Decir qué pasa con `FUNCIONES_DE_ROTACION` / `ARCHIVOS_DE_ROTACION` (líneas 63-64 de la prueba), que busca `retire_key` en `service.py` o `rotation.py`.
     - Declarar que `retire_key.py` no se toca, o darle su partición.

3. [MEDIUM, bloquea el gate de C1 y C2] Los slices que crean archivos privados no listan `_imports.py` ni `test_no_cross_models.py`.
   - Evidencia:
     - `api/tests/architecture/test_no_cross_models.py:402-410` exige que los archivos en disco de `classes`, `wods`, `results` y `tv` sean exactamente `PRIVATE_HELPERS[modulo]`.
     - Las líneas 171-173 (`members`) y 290-293 (`notifications`) fijan conjuntos exactos.
     - `_imports.py` solo figura en A1, A2, A3 y D4.
   - Qué falta, por slice:
     - C1 (`results/submit.py`) y C2 (`results/validate.py`): el gate falla por la igualdad en disco.
     - D1, D2, D6, D8 y A1 a A3: no falla nada, y eso es peor. El helper queda fuera de la regla `private_helper` si nadie edita el conjunto y su prueba exacta.
     - B1: `portal` no está en la lista parametrizada de la línea 402.
   - Corrección: sumar `tests/architecture/_imports.py` y `test_no_cross_models.py` a la lista de archivos de B1, C1, C2, D1, D2, D6 y D8; añadir `portal` y `athletes` a la parametrización de la línea 402.

### Observaciones (no bloquean, pero mejoran)

4. [MEDIUM] Pruebas nombradas en el Rojo que ningún gate del slice corre.
   - `tests/migrations/test_api_role_paths.py` en A2 y C2.
   - `tests/migrations/test_worker_role_paths.py` en D2 y G2.
   - `tests/migrations/test_triggers_siempre_activos.py` en G2: vive en `tests/migrations/`, así que no corre sola.
   - Corrección: añadirlas a la lista del gate sellante de cada slice.

5. [MEDIUM] Cambios de front en el árbol principal sellados con un gate solo de api.
   - Slices: A2 (`web/src/features/system`), A3 (`errorCodes.ts`), C1 (enumeración `source`), K1, K2 y R1 (`schemas.ts`, `cryptoLabels.ts`).
   - `slice-gate.sh` con módulo de api no corre eslint, tsc ni vitest (`scripts/workflow/slice-gate.sh:238-241`).
   - Corrección: un `slice-gate.sh web/system <prueba>` (o `web/core`) no sellante antes del sello en cada uno.

6. [MEDIUM] Operaciones de cuenta sobre una cuenta `member` sin definir.
   - `users.py:705-706`: `unlock` llama `ratelimit.forget(ACCOUNT_BUCKET, usuario.email)`. Con `email` nulo no limpia el contador o falla por tipo.
   - `cli_ops/accounts.py:112`: `issue-reset-link` y `unlock-user` resuelven el objetivo con `ids_by_email`, que busca por `User.email` en claro (`users.py:162`). Nunca encuentran una cuenta de socio.
   - Corrección: decidir y probar en A2 o A4.

7. [MEDIUM] Dependencias declaradas que no son las reales.
   - C1, D1 y D2 dicen «Depende de: A4», pero modifican `portal/{router,schemas,service}.py` y `tests/portal/test_idor.py`, que nacen en B1.
   - K0 dice «Depende de: W0-5», pero su `test_adr_docs.py (nueve)` supone el ADR-008 de G2.
   - Corrección: C1, D1 y D2 dependen de B1; K0 depende de G2.

8. [MEDIUM] Guiones de infraestructura que no se ejecutan hasta V3.
   - X1 y X2 sellan con `bash -n` y `slice-gate.sh architecture`.
   - G1 cambia `infra/openbao/bootstrap.sh`, `policies/` y `scripts/ci/check-key-files.sh` con gate `crypto`. `test_openbao_infra.sh` y `test_check_key_files.sh` solo corren dentro de `wave0-gate.sh` (líneas 51-56).
   - Corrección: G1, X1 y X2 sellan con `wave0-gate.sh <slice>`; una corrida de `prod-smoke --provider openbao` al cierre de la Wave 3f, no en V3.

9. [LOW] P-REBUILD 1 es `$DC restart api`. Un `restart` no aplica bloques `environment` nuevos de `infra/compose.yml` (W0-2 con `VAPID_*` y las ocho `USER_*`; K3). Corrección: `$DC up -d --no-build --force-recreate api worker` en esos dos slices.

10. [LOW] La parada 4 no lista una escritura que el propio plan provoca. Tras A2, el api de desarrollo crea al arrancar las llaves `encrypt` e `index` de `auth.login_email` en `apex-db-1` (`core/crypto/bootstrap.py:46-48`), y V2 las espera. Corrección: añadirla a la lista de escrituras permitidas.

11. [LOW] El vector de K0 lo genera el mismo Rojo que define el formato. Corrección: la prueba debe recomputar `info`, `K_auth` y la etiqueta con primitivas sueltas, sin importar `kem.py`, y comparar byte a byte.

12. [LOW] `slice-gate.sh cli` no incluye `cli_keyring.py` (`slice-gate.sh:113`). K1 lo modifica y ruff no lo ve. Corrección: correr `uv run ruff check src/app/cli_keyring.py` a mano en K1, o sumarlo al guion.

13. [LOW] W0-5 no dice qué pasa si la sonda de primitivas falla. Corrección: declarar parada dura (el Bloque K no empieza).

14. [LOW, sin verificar] El nombre `USER_PASSWORD_CHANGE_LIMIT_PER_15MIN`: comprobar en el Rojo de W0-2 si `test_user_limits_catalog.py` o `test_env_example.py` exigen los sufijos `_PER_MIN`, `_PER_HOUR` o `_PER_DAY`.

### Supuestos verificados

- Trece migraciones con id de 32 caracteres o menos: CONFIRMADO (`0057_crypto_jobs_kind_rewrap_dek` y `0052_notifications_record_target` miden 32 exactos). Cabeza actual `0044_body_metrics_time_checks`.
- `deploy.sh` aplica todo de una vez y la guarda diferida estorba al `ALTER`: CONFIRMADO y cubierto (`migrations/env.py:97-99`; `0024_crypto_rotation_from_api.py:254-256`; S10-C18 con `SET CONSTRAINTS ... IMMEDIATE`, sondeado en W0-5; el `UPDATE` de llenado pasa el `BEFORE` de `0025`).
- Descartar necesita migración: CONFIRMADO (`0040_results_void.py:147-154`); validar no necesita tocar la guarda (`0040:64-70, 87-93`).
- `wave0-gate.sh` no existe: FALSO, existe (`scripts/workflow/wave0-gate.sh`).
- Los módulos de gate son válidos: CONFIRMADO contra `slice-gate.sh:96-120`.
- La arista `(members, auth)` no crea ciclo: CONFIRMADO (`test_service_import_graph.py:76`).
- El arranque del api crea la DEK y la llave de índice de la clase nueva: CONFIRMADO (`bootstrap.py:46-48`; `grants.sql:203`).
- Grants por columna en `auth.users`: CONFIRMADO (`grants.sql:194`); hay que sumar `email_cipher` y `email_idx`.
- El worker no necesita la clase nueva: CONFIRMADO (`worker/jobs/__init__.py:27`, `keyring.py:94`).
- Prefijos del CHECK de L-10: CONFIRMADO (`apxw1`, `vault:v<n>:`, `wrapped_material` es `LargeBinary`).
- Los sitios que envuelven o abren son los del blueprint: CONFIRMADO (`cli_keyring.py:47`, `keys_data_class.py:122`, `bootstrap.py:54`, `kek_backup.py:46`, `keyring.py:106`, `migration.py:217-221`, `rotation.py:66, 90`, `service.py:287`).
- `ML-DSA-65` no necesita migración de CHECK: CONFIRMADO (`models.py:51, 84`).
- La guarda de base de `rewrap-keys` deja pasar el smoke: CONFIRMADO (`apex_smoke`, `scripts/ci/prod-smoke.sh:137, 140`).
- Existe la etiqueta para el rollback: CONFIRMADO (`v0.6.0`).
- Ningún evento de `auth` lleva correo: CONFIRMADO.
- 36 cubetas y 35 variables: coherente con 28 y 27 más ocho (no se contó el catálogo).

No verificado: `tests/conftest.py`, `infra/compose.yml`, `infra/deploy.sh`, las pruebas de `web/` y que V1 a V9 quepan en memoria en esta máquina.
