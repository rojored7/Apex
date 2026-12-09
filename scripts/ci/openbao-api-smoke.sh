#!/usr/bin/env bash
# openbao-api-smoke.sh
#
# Humo del api con OpenBao como proveedor de llaves (Sprint 10, S10-X1; deuda S10-D10, S10-D60) y del portal
# del socio sobre el stack real de `prod-smoke.sh --provider openbao`. Lo llama prod-smoke.sh cuando api,
# worker y tools ya corren con el overlay infra/compose.openbao.yml (CRYPTO_PROVIDER=openbao, KEK local
# retirada). Solo opera sobre el proyecto Compose `apex-smoke` y su base `*_smoke`; no baja ni borra nada.
#
# Comprueba:
#   1. api y worker no tienen kek.bin (ni plano ni en custody/) y el api corre con CRYPTO_PROVIDER=openbao.
#   2. alta de un socio con autorización de datos, alta de una medida y `reveal` (solo se dice «coincide»).
#   3. la fila `athlete.metric` activa es de openbao con wrap_algorithm = 'transit-aes256-gcm96'.
#   4. firma del bus del respaldo: `init-keys --data-class backup.signature`, `--run-once backup_sign` y
#      `backup_check` con `firma_bus = 1`. El algoritmo lo elige init-keys (ML-DSA-65, o Ed25519 si Transit
#      no lo ofrece, S10-D55): aquí solo importa que la firma del bus exista y verifique.
#   5. portal (US-185, US-188, US-190): cuenta del socio por enlace de activación, `auth.users.email` nulo,
#      403 del `member` en el panel, un envío `pending` que el api descarta y otro que valida, sin poder
#      cambiar `source` (apex_api); apex_worker lee suscripciones, solo actualiza `disabled_*` y no ve athletes.
#   6. `/sw.js` y `/manifest.webmanifest` con su tipo y sus cabeceras de caché.
#
# Variables obligatorias: DC (comando compose del humo, una cadena con `-p apex-smoke`),
#   OPENBAO_API_SMOKE_ADMIN_EMAIL, OPENBAO_API_SMOKE_ADMIN_PASSWORD, OPENBAO_API_SMOKE_BASE (http://127.0.0.1:8380),
#   OPENBAO_API_SMOKE_ORIGIN (http://localhost:8380).
# Opcionales: OPENBAO_API_SMOKE_CA (raíz de la CA, con --tls), OPS_ENV_FILE (POSTGRES_*, APEX_*_DB_PASSWORD).
# Ningún secreto se imprime (contraseñas, tokens, llaves, enlaces de activación, correos ni endpoints push):
# los cuerpos y las cabeceras Authorization viajan por archivos 600 en un directorio temporal propio y los
# mensajes solo llevan códigos HTTP y conteos.
set -uo pipefail

: "${DC:?openbao-api-smoke: falta DC}"
: "${OPENBAO_API_SMOKE_ADMIN_EMAIL:?openbao-api-smoke: falta OPENBAO_API_SMOKE_ADMIN_EMAIL}"
: "${OPENBAO_API_SMOKE_ADMIN_PASSWORD:?openbao-api-smoke: falta OPENBAO_API_SMOKE_ADMIN_PASSWORD}"
: "${OPENBAO_API_SMOKE_BASE:?openbao-api-smoke: falta OPENBAO_API_SMOKE_BASE}"
: "${OPENBAO_API_SMOKE_ORIGIN:?openbao-api-smoke: falta OPENBAO_API_SMOKE_ORIGIN}"

# Solo el proyecto apex-smoke (un único -p): nunca `apex` ni `apex-ensayo`.
case "$DC" in
  *"-p apex-smoke "*"-p "*) echo "openbao-api-smoke: DC con más de un -p" >&2; exit 2 ;;
  *"-p apex-smoke "*) ;;
  *) echo "openbao-api-smoke: DC debe apuntar al proyecto apex-smoke" >&2; exit 2 ;;
esac

OPS_ENV_FILE="${OPS_ENV_FILE:-.env.ops}"
valor() { if [ -f "$OPS_ENV_FILE" ]; then grep -E "^$1=" "$OPS_ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '\r' || true; fi; }
SUPER="$(valor POSTGRES_USER)"; [ -n "$SUPER" ] || SUPER=apex
BASE="$(valor POSTGRES_DB)"; [ -n "$BASE" ] || BASE=apex
case "$BASE" in
  *_smoke) ;;
  *) echo "openbao-api-smoke: la base '$BASE' no termina en _smoke" >&2; exit 2 ;;
esac
PW_API="$(valor APEX_API_DB_PASSWORD)"
PW_WORKER="$(valor APEX_WORKER_DB_PASSWORD)"

fallas=0
ok() { printf '  ok   %s\n' "$1"; }
falla() { printf '  FALLA %s\n' "$1" >&2; fallas=$((fallas + 1)); }

T="$(mktemp -d)"
chmod 700 "$T"
trap 'rm -rf "$T"' EXIT
umask 077

CURL_CA=()
[ -z "${OPENBAO_API_SMOKE_CA:-}" ] || CURL_CA=(--cacert "$OPENBAO_API_SMOKE_CA")
BASE_URL="$OPENBAO_API_SMOKE_BASE"
ORIGIN="$OPENBAO_API_SMOKE_ORIGIN"
aleatorio() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }
mascara() { if [ -n "${CI:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::add-mask::%s\n' "$1"; fi; }

# sql <consulta>: una sola celda, como el propietario del clúster por el socket local de `db`.
sql() { $DC exec -T db psql -X -At -v ON_ERROR_STOP=1 -U "$SUPER" -d "$BASE" -c "$1" 2> /dev/null | tr -d '\r' || true; }

# La base REAL a la que se conecta el humo también debe terminar en _smoke (no solo el nombre del archivo de entorno).
BASE_REAL="$(sql "SELECT current_database()")"
case "$BASE_REAL" in
  *_smoke) ;;
  *) echo "openbao-api-smoke: la base conectada no termina en _smoke" >&2; exit 2 ;;
esac

# psql_como <rol> <sql>: ejecuta como el rol de aplicación; deja SALIDA (stdout y stderr con SQLSTATE) y devuelve el código de psql.
SALIDA=""
psql_como() {
  local rol="$1" pw rc
  case "$rol" in apex_api) pw="$PW_API" ;; apex_worker) pw="$PW_WORKER" ;; *) return 2 ;; esac
  PGPASSWORD="$pw" $DC exec -T -e PGPASSWORD db psql -X -At -h 127.0.0.1 -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -U "$rol" -d "$BASE" -c "$2" > "$T/psql.out" 2>&1
  rc=$?
  SALIDA="$(tr -d '\r' < "$T/psql.out")"
  return "$rc"
}
permitida() { # <rol> <descripción> <sql>
  local cod=""
  if psql_como "$1" "$3"; then ok "$1: $2"; else
    cod="$(printf '%s' "$SALIDA" | grep -oE '^ERROR: +[0-9A-Z]{5}' | grep -oE '[0-9A-Z]{5}$' | head -1)"
    falla "$1: $2 (SQLSTATE $cod)"
  fi
}
prohibida() { # <rol> <descripción> <sql>: debe fallar con 42501
  if psql_como "$1" "$3"; then falla "$1: $2 (se permitió)"; elif printf '%s' "$SALIDA" | grep -q '42501'; then ok "$1: $2 (42501)"; else falla "$1: $2 (falló sin 42501)"; fi
}

# http <MÉTODO> <ruta> [archivo-cuerpo]: imprime el código; el cuerpo queda en $T/resp. AUTH apunta al archivo -H @.
AUTH=""
http() {
  local args=(-sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 60 -o "$T/resp" -w '%{http_code}' -X "$1" -H "Origin: $ORIGIN")
  [ -z "$AUTH" ] || args+=(-H "@$AUTH")
  [ -z "${3:-}" ] || args+=(-H 'Content-Type: application/json' --data-binary "@$3")
  curl "${args[@]}" "$BASE_URL$2" 2> /dev/null | tr -d '\r' || true
}
cuerpo() { printf '%s' "$2" > "$T/$1.json"; printf '%s' "$T/$1.json"; }
# id_de: el PRIMER "id" del JSON, el del recurso; un sed codicioso tomaba el último (p. ej. el de un movimiento del WOD; S10-D116).
id_de() { grep -o '"id" *: *"[0-9a-f-]\{36\}"' "$T/resp" | head -1 | grep -o '[0-9a-f-]\{36\}'; }
doc_aleatorio() { printf '9%09d' $(( (RANDOM * 32768 + RANDOM) % 1000000000 )); }
# login <correo> <contraseña> <archivo-auth>: deja la cabecera Authorization en un archivo 600; imprime el código.
login() {
  local c t
  printf '{"email":"%s","password":"%s"}' "$1" "$2" > "$T/login.json"
  AUTH=""
  c="$(http POST /api/v1/auth/login "$T/login.json")"
  t="$(sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p' "$T/resp" | head -1)"
  rm -f "$T/login.json"
  if [ "$c" = "200" ] && [ -n "$t" ]; then printf 'Authorization: Bearer %s\n' "$t" > "$3"; fi
  printf '%s' "$c"
}
worker_cli() { $DC run --rm -T worker python -m app.worker.main "$@"; }

echo "openbao-api-smoke: base $BASE"

# --- 1. api y worker sin kek.bin, api en openbao -------------------------------------------------------------------------
if [ "$($DC exec -T api printenv CRYPTO_PROVIDER 2> /dev/null | tr -d '\r')" = "openbao" ]; then ok "el api corre con CRYPTO_PROVIDER=openbao"; else falla "el api no corre con CRYPTO_PROVIDER=openbao"; fi
for SVC in api worker; do
  if $DC exec -T "$SVC" test ! -e /run/apex/keys/kek.bin -a ! -e /run/apex/keys/custody/kek.bin; then ok "$SVC sin kek.bin (/run/apex/keys/kek.bin ni custody/kek.bin)"; else falla "$SVC conserva kek.bin"; fi
done

# --- 2. sesión del admin, socio con autorización de datos y medida con reveal ------------------------------------------------
codigo="$(login "$OPENBAO_API_SMOKE_ADMIN_EMAIL" "$OPENBAO_API_SMOKE_ADMIN_PASSWORD" "$T/auth_admin")"
if [ "$codigo" != "200" ]; then falla "login del admin respondió '$codigo'"; echo "openbao-api-smoke: $fallas fallas"; exit 1; fi
AUTH="$T/auth_admin"
ok "login del admin"

SUFIJO="$(date +%s)"
CORREO_SOCIO="humo.$SUFIJO@smoke.apex.local"
codigo="$(http POST /api/v1/members "$(cuerpo m1 "{\"first_name\":\"Portal\",\"last_name\":\"Humo$SUFIJO\",\"document_type\":\"CC\",\"document\":\"$(doc_aleatorio)\",\"email\":\"$CORREO_SOCIO\",\"data_consent\":true}")")"
MID="$(id_de)"
if [ "$codigo" = "201" ] && [ -n "$MID" ]; then ok "socio con autorización de datos creado"; else falla "POST /members respondió '$codigo'"; echo "openbao-api-smoke: $fallas fallas"; exit 1; fi

HOY="$(date -u -d "@$(( $(date +%s) - 86400 ))" +%F)"
NOTA="nota-openbao-$SUFIJO"
codigo="$(http POST "/api/v1/athletes/$MID/metrics" "$(cuerpo met "{\"measured_on\":\"$HOY\",\"weight_g\":82500,\"height_cm\":175,\"body_fat_pct\":18,\"notes\":\"$NOTA\"}")")"
METRIC="$(id_de)"
if [ "$codigo" = "201" ] && [ -n "$METRIC" ]; then ok "alta de una medida con el api en OpenBao: 201"; else falla "alta de la medida respondió '$codigo'"; fi
revela() { # <campo> <regex del valor esperado>: 200 y el valor esperado, sin imprimir nada
  local c
  c="$(http POST "/api/v1/athletes/$MID/metrics/$METRIC/reveal" "$(cuerpo rev "{\"field\":\"$1\"}")")"
  [ "$c" = "200" ] && grep -Eq "\"value\" *: *$2" "$T/resp"
}
if revela weight_g '82500 *[,}]'; then ok "reveal de weight_g: coincide"; else falla "reveal de weight_g: no coincide"; fi
if revela notes "\"$NOTA\""; then ok "reveal de notes: coincide"; else falla "reveal de notes: no coincide"; fi

# --- 3. la llave de athlete.metric vive en OpenBao ----------------------------------------------------------------------------
ACTIVA="$(sql "SELECT count(*) FROM crypto.crypto_keys WHERE data_class = 'athlete.metric' AND purpose = 'encrypt' AND state = 'active' AND provider = 'openbao' AND wrap_algorithm = 'transit-aes256-gcm96'")"
if [ "$ACTIVA" = "1" ]; then ok "athlete.metric: una fila activa con provider = 'openbao' y wrap_algorithm = 'transit-aes256-gcm96'"; else falla "athlete.metric: filas activas de openbao/transit-aes256-gcm96 = '$ACTIVA' (se esperaba 1)"; fi
OTRAS="$(sql "SELECT count(*) FROM crypto.crypto_keys WHERE state = 'active' AND purpose IN ('encrypt','index') AND provider <> 'openbao'")"
if [ "$OTRAS" = "0" ]; then ok "ninguna llave de cifrado activa quedó en el proveedor local"; else falla "'$OTRAS' llaves de cifrado activas no son de openbao"; fi

# --- 4. firma del bus del respaldo ---------------------------------------------------------------------------------------------
if $DC --profile tools run --rm -T tools init-keys --data-class backup.signature --as "$OPENBAO_API_SMOKE_ADMIN_EMAIL" > /dev/null 2>&1; then
  ok "init-keys --data-class backup.signature (fila de firma del bus)"
else
  falla "init-keys --data-class backup.signature falló"
fi
if worker_cli --run-once backup_sign > /dev/null 2>&1; then ok "--run-once backup_sign sale con 0"; else falla "--run-once backup_sign no salió con 0"; fi
if worker_cli --run-once backup_check > /dev/null 2>&1; then ok "--run-once backup_check sale con 0"; else falla "--run-once backup_check no salió con 0"; fi
estado_bc="$(worker_cli --status backup_check 2> /dev/null | tr -d '\r' | grep '^{"details": ' | tail -1 || true)"
if printf '%s' "$estado_bc" | grep -Eq '"firma_bus": ?1'; then ok "backup_check con firma_bus = 1"; else falla "backup_check sin firma_bus = 1"; fi

# --- 5. portal: cuenta del socio, 403 en el panel, envío pendiente descartado y validado -----------------------------------------
# WOD de prueba (un principal por día: se prueba desde hoy hacia atrás, dentro de la ventana de 7 días del envío).
codigo="$(http POST /api/v1/movements "$(cuerpo mov "{\"name\":\"Humo openbao $SUFIJO\",\"category\":\"other\",\"unit\":\"reps\"}")")"
MOV="$(id_de)"
if [ "$codigo" = "201" ] && [ -n "$MOV" ]; then ok "movimiento de prueba creado"; else falla "POST /movements respondió '$codigo'"; fi
# Fecha de Bogotá con su desfase fijo (UTC-5, sin horario de verano): `TZ=America/Bogota` cae en UTC donde no hay
# tzdata (Alpine del auxiliar) y entre las 19:00 y las 24:00 de Bogotá el WOD nacía mañana (422; S10-D118).
BOG_HOY="$(date -u -d "@$(( $(date +%s) - 5 * 3600 ))" +%F)"
WOD=""
for k in 0 1 2 3 4 5 6; do
  dia="$(date -u -d "$BOG_HOY -$k day" +%F)"
  codigo="$(http POST /api/v1/wods "$(cuerpo wod "{\"date\":\"$dia\",\"title\":\"Humo openbao $SUFIJO\",\"score_type\":\"reps\",\"movements\":[{\"movement_id\":\"$MOV\",\"position\":1,\"reps\":\"10\",\"is_primary\":true}]}")")"
  if [ "$codigo" = "201" ]; then WOD="$(id_de)"; break; fi
done
if [ -n "$WOD" ]; then ok "WOD de prueba creado (dentro de la ventana de envío)"; else falla "no se pudo crear un WOD en los últimos 7 días (último código '$codigo')"; fi

codigo="$(http POST "/api/v1/members/$MID/portal-account")"
USER_ID="$(sed -n 's/.*"user_id" *: *"\([0-9a-f-]\{36\}\)".*/\1/p' "$T/resp" | head -1)"
TOKEN_ACT="$(sed -n 's/.*"activation_url" *: *"[^"]*\/restablecer\/\([A-Za-z0-9_-]*\)".*/\1/p' "$T/resp" | head -1)"
if [ "$codigo" = "201" ] && [ -n "$USER_ID" ]; then ok "cuenta de portal creada (POST /members/{id}/portal-account: 201)"; else falla "portal-account respondió '$codigo'"; fi
[ -z "$TOKEN_ACT" ] || mascara "$TOKEN_ACT"
CLAVE_SOCIO="$(aleatorio 16)"
mascara "$CLAVE_SOCIO"
if [ -n "$TOKEN_ACT" ]; then
  printf '{"token":"%s","new_password":"%s"}' "$TOKEN_ACT" "$CLAVE_SOCIO" > "$T/reset.json"
  codigo="$(http POST /api/v1/auth/reset "$T/reset.json")"
  rm -f "$T/reset.json"
  if [ "$codigo" = "204" ]; then ok "el socio activó su cuenta con el enlace (204)"; else falla "auth/reset respondió '$codigo'"; fi
else
  falla "no hay enlace de activación: sin SMTP el api lo devuelve (email_sent=false)"
fi
unset TOKEN_ACT

EMAIL_NULO="$(sql "SELECT count(*) FROM auth.users WHERE id = '$USER_ID' AND role = 'member' AND email IS NULL AND email_cipher IS NOT NULL AND email_idx IS NOT NULL")"
if [ "$EMAIL_NULO" = "1" ]; then ok "auth.users.email es nulo en la cuenta del socio (correo cifrado e indexado)"; else falla "auth.users de la cuenta del socio sin email nulo y cifrado (filas='$EMAIL_NULO')"; fi

codigo="$(login "$CORREO_SOCIO" "$CLAVE_SOCIO" "$T/auth_socio")"
if [ "$codigo" = "200" ]; then ok "login del socio con la clave que eligió"; else falla "login del socio respondió '$codigo'"; fi
AUTH="$T/auth_socio"
if [ -f "$T/auth_socio" ]; then
  codigo="$(http GET /api/v1/members)"
  if [ "$codigo" = "403" ]; then ok "un member recibe 403 en el panel (GET /members)"; else falla "GET /members con un member respondió '$codigo' (se esperaba 403)"; fi
  codigo="$(http GET "/api/v1/athletes/$MID/metrics")"
  if [ "$codigo" = "403" ]; then ok "un member recibe 403 en las medidas del panel (GET /athletes/{id}/metrics)"; else falla "GET /athletes/{id}/metrics con un member respondió '$codigo' (se esperaba 403)"; fi
  codigo="$(http GET /api/v1/me/summary)"
  if [ "$codigo" = "200" ]; then ok "el member entra a su portal (GET /me/summary: 200)"; else falla "GET /me/summary respondió '$codigo'"; fi

  envia() { # envía una marca de 100 repeticiones por el portal; imprime el código
    http POST /api/v1/me/results "$(cuerpo env "{\"wod_id\":\"$WOD\",\"level\":\"rx\",\"reps\":100}")"
  }
  codigo="$(envia)"
  if [ "$codigo" = "201" ]; then ok "el socio envía una marca por el portal (201)"; else falla "POST /me/results respondió '$codigo'"; fi
  PENDIENTE="$(sql "SELECT id FROM results.wod_results WHERE member_id = '$MID' AND wod_id = '$WOD' AND status = 'pending' AND source = 'portal' ORDER BY created_at DESC LIMIT 1")"
  if [ -n "$PENDIENTE" ]; then ok "la marca nace pending con source = 'portal'"; else falla "no hay un resultado pending con source = 'portal'"; fi

  AUTH="$T/auth_admin"
  codigo="$(http POST "/api/v1/results/$PENDIENTE/reject" "$(cuerpo rej '{"reason":"duplicado"}')")"
  DESCARTADO="$(sql "SELECT count(*) FROM results.wod_results WHERE id = '$PENDIENTE' AND rejected_by IS NOT NULL AND rejected_at IS NOT NULL AND source = 'portal' AND is_current = false")"
  if [ "$codigo" = "200" ] && [ "$DESCARTADO" = "1" ]; then ok "apex_api descarta un pending (200; rejected_* en la base, source intacto)"; else falla "descartar un pending respondió '$codigo' (filas='$DESCARTADO')"; fi

  AUTH="$T/auth_socio"
  codigo="$(envia)"
  if [ "$codigo" = "201" ]; then ok "tras el descarte el socio puede enviar otra marca (201)"; else falla "segundo envío respondió '$codigo'"; fi
  PENDIENTE="$(sql "SELECT id FROM results.wod_results WHERE member_id = '$MID' AND wod_id = '$WOD' AND status = 'pending' AND source = 'portal' ORDER BY created_at DESC LIMIT 1")"
  AUTH="$T/auth_admin"
  codigo="$(http POST "/api/v1/results/$PENDIENTE/validate")"
  VALIDADO="$(sql "SELECT count(*) FROM results.wod_results WHERE id = '$PENDIENTE' AND status = 'validated' AND validated_by IS NOT NULL AND validated_at IS NOT NULL AND source = 'portal'")"
  if [ "$codigo" = "200" ] && [ "$VALIDADO" = "1" ]; then ok "apex_api valida un pending (200; validated_* en la base, source intacto)"; else falla "validar un pending respondió '$codigo' (filas='$VALIDADO')"; fi
fi
AUTH=""

# Roles de base: lo que apex_api puede y no puede sobre results.wod_results, y lo que ve apex_worker.
permitida apex_api "UPDATE (validated_*, rejected_*, status) en results.wod_results" "UPDATE results.wod_results SET validated_by = validated_by, validated_at = validated_at, rejected_by = rejected_by, rejected_at = rejected_at, reject_reason = reject_reason, status = status, is_current = is_current, updated_at = updated_at WHERE false"
prohibida apex_api "UPDATE results.wod_results SET source" "UPDATE results.wod_results SET source = source WHERE false"
prohibida apex_api "DELETE FROM results.wod_results" "DELETE FROM results.wod_results WHERE false"
permitida apex_worker "SELECT en members.push_subscriptions" "SELECT count(*) FROM members.push_subscriptions"
permitida apex_worker "UPDATE (disabled_at, disabled_reason, updated_at) en members.push_subscriptions" "UPDATE members.push_subscriptions SET disabled_at = disabled_at, disabled_reason = disabled_reason, updated_at = updated_at WHERE false"
prohibida apex_worker "UPDATE members.push_subscriptions SET endpoint" "UPDATE members.push_subscriptions SET endpoint = endpoint WHERE false"
prohibida apex_worker "INSERT en members.push_subscriptions" "INSERT INTO members.push_subscriptions (id) VALUES (gen_random_uuid())"
prohibida apex_worker "SELECT en athletes.body_metrics" "SELECT count(*) FROM athletes.body_metrics"

# --- 6. service worker y manifiesto del portal ------------------------------------------------------------------------------------
cabeceras() { # <ruta>: imprime el código HTTP; las cabeceras quedan en $T/h
  curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -D "$T/h.raw" -o /dev/null -w '%{http_code}' "$BASE_URL$1" 2> /dev/null | tr -d '\r' || true
  tr -d '\r' < "$T/h.raw" > "$T/h" 2> /dev/null || : > "$T/h"
}
codigo="$(cabeceras /sw.js)"
if [ "$codigo" = "200" ] && grep -iq '^content-type: text/javascript' "$T/h" && grep -iq '^cache-control: .*no-cache' "$T/h" \
  && grep -iq "^content-security-policy: default-src 'none'; img-src 'self'" "$T/h" && grep -iq '^x-content-type-options: nosniff' "$T/h"; then
  ok "/sw.js: 200, text/javascript, no-cache, CSP propia y nosniff"
else
  falla "/sw.js: código '$codigo' o cabeceras distintas de las del contrato (S10-D45)"
fi
codigo="$(cabeceras /manifest.webmanifest)"
if [ "$codigo" = "200" ] && grep -iq '^content-type: application/manifest+json' "$T/h" && grep -iq '^cache-control: .*no-cache' "$T/h" \
  && grep -iq '^x-content-type-options: nosniff' "$T/h"; then
  ok "/manifest.webmanifest: 200, application/manifest+json, no-cache y nosniff"
else
  falla "/manifest.webmanifest: código '$codigo' o cabeceras distintas de las del contrato (S10-D45)"
fi

# --- 7. nada sensible en los logs (los patrones viajan por un archivo 600, no por argv) -------------------------------------------
printf '%s\n' "$NOTA" "$CLAVE_SOCIO" "$CORREO_SOCIO" > "$T/patrones"
LOGS="$($DC logs api worker web 2>&1 || true)"
if [ "$(printf '%s' "$LOGS" | wc -l)" -eq 0 ]; then
  falla "no se pudieron leer los logs de api, worker y web"
else
  EN_LOG="$(printf '%s' "$LOGS" | grep -c -F -f "$T/patrones" || true)"
  if [ "$EN_LOG" = "0" ]; then ok "ni la nota, ni la clave, ni el correo del socio aparecen en los logs de api, worker y web"; else falla "datos del socio aparecen '$EN_LOG' veces en los logs"; fi
fi

echo "openbao-api-smoke: $fallas fallas"
[ "$fallas" -eq 0 ]
