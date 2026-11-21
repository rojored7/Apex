#!/usr/bin/env bash
# test_db_roles.sh
#
# Roles de aplicación contra un stack REAL (S4B-W0-3; S4B-D9, D61, D71, D100): corre `psql` dentro
# del servicio `db` como cada rol (`apex_api`, `apex_worker`, `apex_backup`) y comprueba que lo
# permitido funciona y lo prohibido falla con 42501. Las sentencias que escriben van dentro de
# `BEGIN; ... ROLLBACK;` (o con `WHERE false`): nunca deja datos. Las contraseñas salen del archivo
# de entorno (`.env.ops`, o `.env` si no existe: en desarrollo es la suma de los dos) y viajan solo
# en el entorno del comando (`PGPASSWORD` sin valor en `-e`); el script nunca las imprime.
#
# Corre en `prod-smoke` y en `e2e-stack` (que aplican `dbsetup`), nunca en `images` (S4B-D100).
# Variables: DC (comando compose; por defecto el de producción con los dos --env-file) y
# OPS_ENV_FILE (archivo con APEX_*_DB_PASSWORD y POSTGRES_DB). Hasta que existan los roles falla
# por rol inexistente (Rojo).
# S5-W0-4: DB_OWNER_MODE=nueva|existente (por omision nueva) comprueba el propietario de los esquemas;
# ver el bloque "propietario de los esquemas". Lee APEX_OWNER_DB_PASSWORD, MIGRATE_DB_USER y TOOLS_DB_USER.
set -uo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
OPS_ENV_FILE="${OPS_ENV_FILE:-}"
if [ -z "$OPS_ENV_FILE" ]; then
  if [ -f .env.ops ]; then OPS_ENV_FILE=.env.ops; else OPS_ENV_FILE=.env; fi
fi
if [ -z "${DC:-}" ]; then
  if [ -f .env.ops ]; then
    DC="docker compose --env-file .env --env-file .env.ops -f infra/compose.yml"
  else
    DC="docker compose --env-file .env -f infra/compose.yml"
  fi
fi
[ -f "$OPS_ENV_FILE" ] || { echo "  FALLA no existe $OPS_ENV_FILE"; exit 1; }

valor() { # clave -> valor de OPS_ENV_FILE (sin comillas ni CR)
  grep -E "^$1=" "$OPS_ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '\r'
}
BASE="$(valor POSTGRES_DB)"
[ -n "$BASE" ] || BASE=apex
PW_API="$(valor APEX_API_DB_PASSWORD)"
PW_WORKER="$(valor APEX_WORKER_DB_PASSWORD)"
PW_BACKUP="$(valor APEX_BACKUP_DB_PASSWORD)"

fallas=0
ok() { echo "  ok   $1"; }
falla() { echo "  FALLA $1"; fallas=$((fallas + 1)); }

SALIDA=""
# psql_como <rol> <sql>: ejecuta como el rol; SALIDA = stdout+stderr con SQLSTATE; devuelve el código.
psql_como() {
  local rol="$1" sql="$2" pw
  case "$rol" in
    apex_api) pw="$PW_API" ;;
    apex_worker) pw="$PW_WORKER" ;;
    apex_backup) pw="$PW_BACKUP" ;;
    *) echo "rol desconocido $rol" >&2; return 2 ;;
  esac
  local rc
  SALIDA="$(PGPASSWORD="$pw" $DC exec -T -e PGPASSWORD db psql -X -At -h 127.0.0.1 \
    -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -U "$rol" -d "$BASE" -c "$sql" 2>&1)"
  rc=$?
  SALIDA="${SALIDA//$'\r'/}"
  return "$rc"
}
transaccion() { printf 'BEGIN; %s; ROLLBACK;' "$1"; }

permitida() { # rol descripción sql
  if psql_como "$1" "$(transaccion "$3")"; then ok "$1 puede: $2"; else falla "$1 debía poder: $2 (${SALIDA:0:160})"; fi
}
prohibida() { # rol descripción sql
  if psql_como "$1" "$(transaccion "$3")"; then
    falla "$1 NO debía poder: $2"
  elif grep -q '42501' <<< "$SALIDA"; then
    ok "$1 no puede (42501): $2"
  else
    falla "$1 falló, pero no por privilegios (42501): $2 (${SALIDA:0:160})"
  fi
}

guardada() { # rol descripción sql mensaje: falla por la guarda (23514), no por privilegios
  if psql_como "$1" "$(transaccion "$3")"; then
    falla "$1 NO debía poder: $2"
  elif grep -q '23514' <<< "$SALIDA" && grep -q "$4" <<< "$SALIDA"; then
    ok "$1 no puede (guarda 23514): $2"
  else
    falla "$1 falló, pero no por la guarda (23514 '$4'): $2 (${SALIDA:0:160})"
  fi
}

SYS='00000000-0000-0000-0000-000000000001'
AUDIT_INSERT="INSERT INTO audit.audit_log (id, seq, at, user_id, action, table_name, prev_hash, hash, created_at, updated_at, created_by) VALUES (gen_random_uuid(), (SELECT coalesce(max(seq), 0) + 1 FROM audit.audit_log), now(), '$SYS', 'login', 'auth.users', repeat('ab', 32), repeat('ab', 32), now(), now(), '$SYS')"
OPS_INSERT="INSERT INTO crypto.crypto_ops (id, created_by, user_id, verb, result) VALUES (gen_random_uuid(), '$SYS', '$SYS', 'encrypt', 'ok')"
JOB_INSERT="INSERT INTO worker.job_runs (id, created_by, job_name, run_date, started_at, result) VALUES (gen_random_uuid(), '$SYS', 'prueba_roles', current_date, now(), 'running')"

echo "test_db_roles: base $BASE, claves desde $OPS_ENV_FILE"
for rol in apex_api apex_worker apex_backup; do
  [ -n "$(valor "$(echo "$rol" | tr 'a-z' 'A-Z')_DB_PASSWORD")" ] || falla "$OPS_ENV_FILE sin la contraseña de $rol"
done

# --- atributos: ninguno es superusuario ni crea nada --------------------------------------------
for rol in apex_api apex_worker apex_backup; do
  if psql_como "$rol" "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = current_user" \
    && [ "$SALIDA" = "f|f|f|f" ]; then
    ok "$rol sin superusuario, CREATEROLE, CREATEDB ni BYPASSRLS"
  else
    falla "$rol con atributos peligrosos o inexistente (${SALIDA:0:120})"
  fi
done

# --- apex_api -----------------------------------------------------------------------------------
permitida apex_api "SELECT en members.members" "SELECT count(*) FROM members.members"
permitida apex_api "INSERT en audit.audit_log" "$AUDIT_INSERT"
permitida apex_api "INSERT en crypto.crypto_ops" "$OPS_INSERT"
permitida apex_api "SELECT en public.alembic_version" "SELECT version_num FROM public.alembic_version"
permitida apex_api "SELECT en worker.job_runs" "SELECT count(*) FROM worker.job_runs"
permitida apex_api "SELECT ... FOR SHARE en crypto.crypto_keys" "SELECT id FROM crypto.crypto_keys FOR SHARE"
permitida apex_api "UPDATE (updated_at) en crypto.crypto_keys" "UPDATE crypto.crypto_keys SET updated_at = updated_at WHERE false"
permitida apex_api "DELETE en auth.refresh_tokens" "DELETE FROM auth.refresh_tokens WHERE false"
prohibida apex_api "ALTER TABLE audit.audit_log DISABLE TRIGGER ALL" "ALTER TABLE audit.audit_log DISABLE TRIGGER ALL"
prohibida apex_api "SET session_replication_role = replica" "SET session_replication_role = replica"
prohibida apex_api "TRUNCATE audit.audit_log" "TRUNCATE audit.audit_log"
prohibida apex_api "DELETE FROM payments.payments" "DELETE FROM payments.payments"
prohibida apex_api "UPDATE audit.audit_log" "UPDATE audit.audit_log SET action = 'x'"
# S6-R1 (0024): el api tiene UPDATE (state, ...) y lo frena la guarda; el resto de columnas, el privilegio.
guardada apex_api "UPDATE crypto.crypto_keys SET state = 'retired' (guarda 0024)" "UPDATE crypto.crypto_keys SET state = 'retired' WHERE id = (SELECT id FROM crypto.crypto_keys WHERE state = 'active' LIMIT 1)" "el api solo pasa una llave encrypt de active a decrypt_only"
prohibida apex_api "UPDATE crypto.crypto_keys SET wrapped_material" "UPDATE crypto.crypto_keys SET wrapped_material = wrapped_material"
prohibida apex_api "UPDATE payments.payments SET amount_cop" "UPDATE payments.payments SET amount_cop = 1"
prohibida apex_api "UPDATE auth.users SET is_active (S5-D203)" "UPDATE auth.users SET is_active = is_active WHERE false"
permitida apex_api "UPDATE auth.users SET password_hash (S5-D203)" "UPDATE auth.users SET password_hash = password_hash WHERE false"
prohibida apex_api "INSERT payments con void_reason (S5-D202)" "INSERT INTO payments.payments (void_reason) VALUES ('x')"
prohibida apex_api "UPDATE public.alembic_version" "UPDATE public.alembic_version SET version_num = 'x'"
prohibida apex_api "INSERT en worker.job_runs" "$JOB_INSERT"
prohibida apex_api "CREATE TABLE public.x()" "CREATE TABLE public.x()"
# S9-V3 (esquema athletes, 0042 a 0044): las medidas y los records se insertan y se actualizan por columna;
# nadie borra. Las sentencias llevan WHERE false: se prueba el privilegio, no las guardas de fila.
BM_COLS="id, created_at, updated_at, created_by, member_id, measured_on, recorded_by, weight_g, height_cm, body_fat_pct, notes"
PR_COLS="id, created_at, updated_at, created_by, member_id, kind, movement_id, benchmark_id, wod_id, value_g, level, seconds, rounds, reps, load_g, capped, achieved_on, source, result_id"
permitida apex_api "SELECT en athletes.body_metrics" "SELECT count(*) FROM athletes.body_metrics"
permitida apex_api "INSERT por columna en athletes.body_metrics" "INSERT INTO athletes.body_metrics ($BM_COLS) SELECT $BM_COLS FROM athletes.body_metrics WHERE false"
permitida apex_api "UPDATE (weight_g, voided_at) en athletes.body_metrics" "UPDATE athletes.body_metrics SET weight_g = weight_g, voided_at = voided_at, voided_by = voided_by, updated_at = updated_at WHERE false"
prohibida apex_api "UPDATE athletes.body_metrics SET member_id" "UPDATE athletes.body_metrics SET member_id = member_id WHERE false"
prohibida apex_api "UPDATE athletes.body_metrics SET measured_on" "UPDATE athletes.body_metrics SET measured_on = measured_on WHERE false"
prohibida apex_api "DELETE FROM athletes.body_metrics" "DELETE FROM athletes.body_metrics WHERE false"
prohibida apex_api "TRUNCATE athletes.body_metrics" "TRUNCATE athletes.body_metrics"
permitida apex_api "SELECT en athletes.personal_records" "SELECT count(*) FROM athletes.personal_records"
permitida apex_api "INSERT por columna en athletes.personal_records" "INSERT INTO athletes.personal_records ($PR_COLS) SELECT $PR_COLS FROM athletes.personal_records WHERE false"
permitida apex_api "UPDATE (invalidated_*) en athletes.personal_records" "UPDATE athletes.personal_records SET invalidated_at = invalidated_at, invalidated_reason = invalidated_reason, invalidated_by = invalidated_by, invalidated_by_result_id = invalidated_by_result_id, updated_at = updated_at WHERE false"
prohibida apex_api "INSERT de invalidated_at en athletes.personal_records" "INSERT INTO athletes.personal_records (id, invalidated_at) SELECT id, invalidated_at FROM athletes.personal_records WHERE false"
prohibida apex_api "UPDATE athletes.personal_records SET value_g" "UPDATE athletes.personal_records SET value_g = value_g WHERE false"
prohibida apex_api "UPDATE athletes.personal_records SET member_id" "UPDATE athletes.personal_records SET member_id = member_id WHERE false"
prohibida apex_api "DELETE FROM athletes.personal_records" "DELETE FROM athletes.personal_records WHERE false"
prohibida apex_api "TRUNCATE athletes.personal_records" "TRUNCATE athletes.personal_records"
# S10-D2 (US-194): suscripciones push; el api lee, inserta y da de baja; el worker lee y da de baja.
permitida apex_api "SELECT en members.push_subscriptions" "SELECT count(*) FROM members.push_subscriptions"
permitida apex_api "UPDATE (disabled_*) en members.push_subscriptions" "UPDATE members.push_subscriptions SET disabled_at = disabled_at, disabled_reason = disabled_reason, updated_at = updated_at WHERE false"
prohibida apex_api "UPDATE members.push_subscriptions SET endpoint" "UPDATE members.push_subscriptions SET endpoint = endpoint WHERE false"
prohibida apex_api "DELETE FROM members.push_subscriptions" "DELETE FROM members.push_subscriptions WHERE false"
permitida apex_worker "SELECT en members.push_subscriptions" "SELECT count(*) FROM members.push_subscriptions"
permitida apex_worker "UPDATE (disabled_*) en members.push_subscriptions" "UPDATE members.push_subscriptions SET disabled_at = disabled_at, disabled_reason = disabled_reason, updated_at = updated_at WHERE false"
prohibida apex_worker "INSERT en members.push_subscriptions" "INSERT INTO members.push_subscriptions (id) VALUES (gen_random_uuid())"
prohibida apex_worker "DELETE FROM members.push_subscriptions" "DELETE FROM members.push_subscriptions WHERE false"

# --- apex_worker --------------------------------------------------------------------------------
prohibida apex_worker "UPDATE members.members SET first_name" "UPDATE members.members SET first_name = 'x'"
prohibida apex_worker "UPDATE members.members SET updated_at" "UPDATE members.members SET updated_at = now() WHERE false"
permitida apex_worker "UPDATE memberships.memberships SET status" "UPDATE memberships.memberships SET status = status"
prohibida apex_worker "SELECT ... FOR UPDATE en members.members" "SELECT id FROM members.members FOR UPDATE"
permitida apex_worker "SELECT ... FOR UPDATE en memberships.memberships" "SELECT id FROM memberships.memberships FOR UPDATE"
permitida apex_worker "INSERT en worker.job_runs" "$JOB_INSERT"
permitida apex_worker "INSERT en audit.audit_log" "$AUDIT_INSERT"
prohibida apex_worker "SELECT en payments.payments" "SELECT count(*) FROM payments.payments"
# S8-C2 (V3): el worker no lee WODs ni resultados (la TV y el panel los sirven desde el api).
prohibida apex_worker "SELECT en wods.wods" "SELECT count(*) FROM wods.wods"
prohibida apex_worker "SELECT en results.wod_results" "SELECT count(*) FROM results.wod_results"
# S9-V3: el worker no ve el esquema athletes (sin USAGE): ni medidas cifradas ni records.
prohibida apex_worker "SELECT en athletes.body_metrics" "SELECT count(*) FROM athletes.body_metrics"
prohibida apex_worker "SELECT en athletes.personal_records" "SELECT count(*) FROM athletes.personal_records"
prohibida apex_worker "INSERT en athletes.body_metrics" "INSERT INTO athletes.body_metrics (id) SELECT id FROM athletes.body_metrics WHERE false"
prohibida apex_worker "DELETE FROM athletes.personal_records" "DELETE FROM athletes.personal_records WHERE false"
permitida apex_worker "SELECT en crypto.crypto_keys (S5-D34)" "SELECT count(*) FROM crypto.crypto_keys"
prohibida apex_worker "UPDATE crypto.crypto_keys SET updated_at" "UPDATE crypto.crypto_keys SET updated_at = now() WHERE false"
permitida apex_worker "SELECT por columna en members.members (S5-D204)" "SELECT id, first_name, last_name, sex, phone, email, status, deleted_at, data_consent_at, created_at, updated_at FROM members.members"
prohibida apex_worker "SELECT document en members.members" "SELECT document FROM members.members"
prohibida apex_worker "SELECT * en members.members" "SELECT * FROM members.members"
prohibida apex_worker "DELETE en worker.job_runs" "DELETE FROM worker.job_runs"

# --- apex_backup: lee todo, no escribe nada -----------------------------------------------------
for tabla in audit.audit_log auth.users crypto.crypto_keys members.members memberships.memberships payments.payments plans.plans settings.settings_sections worker.job_runs public.alembic_version; do
  permitida apex_backup "SELECT en $tabla" "SELECT count(*) FROM $tabla"
done
prohibida apex_backup "INSERT en audit.audit_log" "$AUDIT_INSERT"
prohibida apex_backup "INSERT en worker.job_runs" "$JOB_INSERT"
prohibida apex_backup "UPDATE members.members" "UPDATE members.members SET updated_at = now() WHERE false"
prohibida apex_backup "DELETE en auth.refresh_tokens" "DELETE FROM auth.refresh_tokens WHERE false"
# S9-V3: el respaldo lee las dos tablas de athletes (pg_read_all_data y USAGE) y no escribe en ellas.
permitida apex_backup "SELECT en athletes.body_metrics" "SELECT count(*) FROM athletes.body_metrics"
permitida apex_backup "SELECT en athletes.personal_records" "SELECT count(*) FROM athletes.personal_records"
prohibida apex_backup "UPDATE athletes.body_metrics" "UPDATE athletes.body_metrics SET updated_at = now() WHERE false"
prohibida apex_backup "DELETE FROM athletes.personal_records" "DELETE FROM athletes.personal_records WHERE false"

# --- propietario de los esquemas (S5-W0-4; S5-D6, D62, D89, D96, D101; M-12) ---------------------
# DB_OWNER_MODE=nueva (por omision): pila nueva, el dueno es `apex_owner` (NOSUPERUSER) y MIGRATE_DB_USER
# y TOOLS_DB_USER valen `apex_owner`. DB_OWNER_MODE=existente: servidor ya instalado; el dueno sigue
# siendo MIGRATE_DB_USER (el propietario actual, normalmente POSTGRES_USER) y el script solo exige que
# ese rol exista y sea el dueno de los esquemas. Que `deploy.sh` rechace con 2 un MIGRATE_DB_USER
# inexistente (S5-D96) lo cubre test_deploy_script.sh ("rol de MIGRATE_DB_USER inexistente").
MODO="${DB_OWNER_MODE:-nueva}"
DUENIO="$(valor MIGRATE_DB_USER)"
TOOLS_ROL="$(valor TOOLS_DB_USER)"
PW_OWNER="$(valor APEX_OWNER_DB_PASSWORD)"
SUPER="$(valor POSTGRES_USER)"
[ -n "$SUPER" ] || SUPER=apex
ESQUEMAS_APP="audit auth crypto members memberships payments plans settings worker"

SALIDA_SU=""
# psql_super <sql>: como el propietario del clúster por el socket local de `db` (confianza local).
psql_super() {
  local rc
  SALIDA_SU="$($DC exec -T db psql -X -At -v ON_ERROR_STOP=1 -U "$SUPER" -d "$BASE" -c "$1" 2>&1)"
  rc=$?
  SALIDA_SU="${SALIDA_SU//$'\r'/}"
  return "$rc"
}

echo "test_db_roles: modo de propietario '$MODO'"
case "$MODO" in
  nueva)
    [ "$DUENIO" = "apex_owner" ] || falla "modo nueva: MIGRATE_DB_USER debe ser apex_owner (vale '$DUENIO')"
    [ "$TOOLS_ROL" = "apex_owner" ] || falla "modo nueva: TOOLS_DB_USER debe ser apex_owner (vale '$TOOLS_ROL')"
    [ -n "$PW_OWNER" ] || falla "$OPS_ENV_FILE sin APEX_OWNER_DB_PASSWORD"
    if psql_super "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication FROM pg_roles WHERE rolname = 'apex_owner'" \
      && [ "$SALIDA_SU" = "f|f|f|f|f" ]; then
      ok "apex_owner sin superusuario, CREATEROLE, CREATEDB, BYPASSRLS ni REPLICATION"
    else
      falla "apex_owner inexistente o con atributos peligrosos (${SALIDA_SU:0:120})"
    fi
    prohibida_owner() { # descripción sql
      if PGPASSWORD="$PW_OWNER" $DC exec -T -e PGPASSWORD db psql -X -At -h 127.0.0.1 -v ON_ERROR_STOP=1 \
        -v VERBOSITY=verbose -U apex_owner -d "$BASE" -c "$2" >/tmp/owner.$$ 2>&1; then
        falla "apex_owner NO debía poder: $1"
      elif grep -q '42501' /tmp/owner.$$; then
        ok "apex_owner no puede (42501): $1"
      else
        falla "apex_owner falló, pero no por privilegios (42501): $1"
      fi
      rm -f /tmp/owner.$$
    }
    prohibida_owner "SET session_replication_role = replica" "SET session_replication_role = replica"
    prohibida_owner "COPY ... TO PROGRAM" "COPY (SELECT 1) TO PROGRAM 'true'"
    ;;
  existente)
    [ -n "$DUENIO" ] || falla "modo existente: MIGRATE_DB_USER vacío en $OPS_ENV_FILE"
    if psql_super "SELECT 1 FROM pg_roles WHERE rolname = '$DUENIO'" && [ "$SALIDA_SU" = "1" ]; then
      ok "el rol de MIGRATE_DB_USER ($DUENIO) existe"
    else
      falla "el rol de MIGRATE_DB_USER ($DUENIO) no existe (deploy.sh sale con 2, S5-D96)"
    fi
    [ "$TOOLS_ROL" = "$DUENIO" ] || falla "modo existente: TOOLS_DB_USER ($TOOLS_ROL) debe ser el mismo propietario ($DUENIO)"
    ;;
  *) falla "DB_OWNER_MODE desconocido: $MODO (nueva|existente)" ;;
esac

# En ambos modos MIGRATE_DB_USER es el dueño de los esquemas de la aplicación (pg_namespace).
for esquema in $ESQUEMAS_APP; do
  if psql_super "SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = '$esquema'" \
    && [ "$SALIDA_SU" = "$DUENIO" ]; then
    ok "el esquema $esquema es de $DUENIO"
  else
    falla "el esquema $esquema no es de $DUENIO (${SALIDA_SU:0:80})"
  fi
done
# PUBLIC no puede crear en public en ninguno de los dos modos (S4B-D9, S5-D89).
if psql_super "SELECT has_schema_privilege('apex_api', 'public', 'CREATE')" && [ "$SALIDA_SU" = "f" ]; then
  ok "los roles de aplicación no crean en public"
else
  falla "un rol de aplicación puede crear en public (${SALIDA_SU:0:80})"
fi

# --- el script nunca imprime una contraseña -----------------------------------------------------
for pw in "$PW_API" "$PW_WORKER" "$PW_BACKUP"; do
  if [ -n "$pw" ] && grep -qF -- "$pw" <<< "$SALIDA"; then falla "la salida contiene una contraseña de rol"; fi
done

echo "test_db_roles: $fallas fallas"
[ "$fallas" -eq 0 ]
