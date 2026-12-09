#!/usr/bin/env bash
# rewrap-smoke.sh --provider local|openbao
#
# Ensayo de la re-envoltura de las DEK a ML-KEM-768 sobre el stack de `prod-smoke.sh` (Sprint 10, S10-X2; US-199,
# S10-D3, S10-D54, S10-D95). Lo llama prod-smoke.sh al final de su variante (local: tras openbao_restore_e2e.sh;
# openbao: tras openbao-api-smoke.sh). SOLO opera sobre el proyecto Compose `apex-smoke` y una base `*_smoke`: lo
# comprueba con el nombre del proyecto en DC y con `SELECT current_database()` ANTES de cualquier `rewrap-keys`, y
# nunca usa la bandera de base real (la guía de operación es la única que la nombra; test_rewrap_guard.py lo vigila).
# No baja ni borra nada del stack: solo crea su propio socio y su propia medida.
#
# Contenido (las dos variantes de proveedor):
#   1. socio con autorización y una medida; `reveal` de ambos, hash de las columnas cifradas con una consulta fija.
#   2. respaldo firmado (run.sh + `backup_sign`), `init-keys --data-class backup.signature` y `key.wrap`,
#      `verify-backup` (con KEK local: `export-kek` y `verify-kek-backup --as` por pty).
#   3. `rewrap-keys --to ML-KEM-768 --dry-run`, dos tandas de `--max-keys 3` (cada una con `restart api worker`,
#      `reveal` de un socio y de una medida y `--run-once notify`), el resto hasta terminar, hash idéntico.
#   4. con OpenBao: sellar a mitad (el job queda `failed` con un código, sin texto del servidor), desellar y reanudar.
#   5. `verify-kek-backup` otra vez (local), `rotate-kek` y `--trim` (OpenBao), `retire-key` sobre la `kem` (se
#      niega), `retire-local-kek` (local: se niega con `kem` local; OpenBao: ya la retiró prod-smoke.sh), CBOM en
#      los dos formatos.
#   6. `rewrap-keys --to classic`, hash idéntico.
#   7. muerte real: `rewrap-keys` en segundo plano y `docker kill -s KILL` del contenedor al ver la primera fila
#      `wrap` del lote; reinicio de api y worker, lectura y reanudación; hasta tres intentos. Si el comando termina
#      siempre antes del corte se anota «no logrado en el smoke; cubierto por R2».
#
# Desello (S10-D95): las llaves de desello de OpenBao viven solo en la memoria de openbao-smoke.sh. prod-smoke.sh
# abre un tubo anónimo (descriptor 7) y openbao-smoke.sh vuelca ahí las cinco llaves al iniciar; este guion lee tres
# de ese descriptor (REWRAP_SMOKE_KEYS_FD) y las usa por stdin de `wget`. Nunca van a un archivo, a argv ni al log.
# Si el descriptor no llega (Git Bash en Windows no hereda ese tubo) el sellado se omite y se dice; en la CI es falla.
#
# Variables obligatorias: DC (comando compose del humo, una cadena con `-p apex-smoke`), REWRAP_SMOKE_ADMIN_EMAIL,
#   REWRAP_SMOKE_ADMIN_PASSWORD, REWRAP_SMOKE_BASE (http://127.0.0.1:8380), REWRAP_SMOKE_ORIGIN.
# Opcionales: REWRAP_SMOKE_CA (raíz de la CA con --tls), OPS_ENV_FILE, REWRAP_SMOKE_KEYS_FD (3 a 9).
# Ningún secreto se imprime (contraseñas, tokens, llaves, frases de age, documentos ni correos): los cuerpos viajan
# por archivos 600 de un directorio temporal propio y los mensajes solo llevan códigos y conteos.
set -uo pipefail

PROVIDER=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --provider)
      [ "$#" -ge 2 ] || { echo "rewrap-smoke: --provider necesita local u openbao" >&2; exit 2; }
      case "$2" in local|openbao) PROVIDER="$2" ;; *) echo "rewrap-smoke: --provider debe ser local u openbao" >&2; exit 2 ;; esac
      shift 2 ;;
    *) echo "rewrap-smoke: argumento desconocido: $1" >&2; exit 2 ;;
  esac
done
[ -n "$PROVIDER" ] || { echo "rewrap-smoke: falta --provider" >&2; exit 2; }

: "${DC:?rewrap-smoke: falta DC}"
: "${REWRAP_SMOKE_ADMIN_EMAIL:?rewrap-smoke: falta REWRAP_SMOKE_ADMIN_EMAIL}"
: "${REWRAP_SMOKE_ADMIN_PASSWORD:?rewrap-smoke: falta REWRAP_SMOKE_ADMIN_PASSWORD}"
: "${REWRAP_SMOKE_BASE:?rewrap-smoke: falta REWRAP_SMOKE_BASE}"
: "${REWRAP_SMOKE_ORIGIN:?rewrap-smoke: falta REWRAP_SMOKE_ORIGIN}"

# Solo el proyecto apex-smoke (un único -p): nunca `apex` ni `apex-ensayo`.
case "$DC" in
  *"-p apex-smoke "*"-p "*) echo "rewrap-smoke: DC con más de un -p" >&2; exit 2 ;;
  *"-p apex-smoke "*) ;;
  *) echo "rewrap-smoke: DC debe apuntar al proyecto apex-smoke" >&2; exit 2 ;;
esac

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
OPS_ENV_FILE="${OPS_ENV_FILE:-.env.ops}"
valor() { if [ -f "$OPS_ENV_FILE" ]; then grep -E "^$1=" "$OPS_ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '\r' || true; fi; }
SUPER="$(valor POSTGRES_USER)"; [ -n "$SUPER" ] || SUPER=apex
BASE="$(valor POSTGRES_DB)"; [ -n "$BASE" ] || BASE=apex
case "$BASE" in
  *_smoke) ;;
  *) echo "rewrap-smoke: la base '$BASE' no termina en _smoke" >&2; exit 2 ;;
esac

fallas=0
ok() { printf '  ok   %s\n' "$1"; }
falla() { printf '  FALLA %s\n' "$1" >&2; fallas=$((fallas + 1)); }
nota() { printf '  nota %s\n' "$1"; }
aleatorio() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }
mascara() { if [ -n "${CI:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::add-mask::%s\n' "$1"; fi; }
nativa() { if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

T="$(mktemp -d)"
chmod 700 "$T"
trap 'rm -rf "$T"' EXIT
umask 077

# sql <consulta>: una sola celda, como el propietario del clúster por el socket local de `db`.
sql() { $DC exec -T db psql -X -At -v ON_ERROR_STOP=1 -U "$SUPER" -d "$BASE" -c "$1" 2> /dev/null | tr -d '\r' || true; }

# La base REAL a la que se conecta el ensayo debe terminar en _smoke, ANTES de cualquier `rewrap-keys`.
BASE_REAL="$(sql "SELECT current_database()")"
case "$BASE_REAL" in
  *_smoke) ;;
  *) echo "rewrap-smoke: la base conectada no termina en _smoke" >&2; exit 2 ;;
esac

# La base que verá el contenedor `tools` (su DATABASE_URL) también debe terminar en _smoke; solo se muestra el código de salida.
if $DC --profile tools run --rm -T --no-deps --entrypoint python tools -c "import os,sys; sys.exit(0 if os.environ['DATABASE_URL'].split('?')[0].endswith('_smoke') else 2)" > /dev/null 2>&1; then :; else
  echo "rewrap-smoke: la base de tools no termina en _smoke" >&2; exit 2
fi

CURL_CA=()
[ -z "${REWRAP_SMOKE_CA:-}" ] || CURL_CA=(--cacert "$REWRAP_SMOKE_CA")
BASE_URL="$REWRAP_SMOKE_BASE"
ORIGIN="$REWRAP_SMOKE_ORIGIN"
EMAIL="$REWRAP_SMOKE_ADMIN_EMAIL"

# --- HTTP (cuerpos y Authorization por archivos 600) -----------------------------------------------------------------------
AUTH=""
http() { # <MÉTODO> <ruta> [archivo-cuerpo]: imprime el código; el cuerpo queda en $T/resp
  local args=(-sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 60 -o "$T/resp" -w '%{http_code}' -X "$1" -H "Origin: $ORIGIN")
  [ -z "$AUTH" ] || args+=(-H "@$AUTH")
  [ -z "${3:-}" ] || args+=(-H 'Content-Type: application/json' --data-binary "@$3")
  curl "${args[@]}" "$BASE_URL$2" 2> /dev/null | tr -d '\r' || true
}
cuerpo() { printf '%s' "$2" > "$T/$1.json"; printf '%s' "$T/$1.json"; }
# id_de: el PRIMER "id" del JSON, el del recurso; un sed codicioso tomaba el último (S10-D116).
id_de() { grep -o '"id" *: *"[0-9a-f-]\{36\}"' "$T/resp" | head -1 | grep -o '[0-9a-f-]\{36\}'; }
# login_admin deja el código en LOGIN_CODE y AUTH en el shell que llama: nunca dentro de $(...), que perdería AUTH (S10-D112).
LOGIN_CODE=""
login_admin() {
  local c t
  printf '{"email":"%s","password":"%s"}' "$EMAIL" "$REWRAP_SMOKE_ADMIN_PASSWORD" > "$T/login.json"
  AUTH=""
  c="$(http POST /api/v1/auth/login "$T/login.json")"
  t="$(sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p' "$T/resp" | head -1)"
  rm -f "$T/login.json"
  if [ "$c" = "200" ] && [ -n "$t" ]; then printf 'Authorization: Bearer %s\n' "$t" > "$T/auth_admin"; AUTH="$T/auth_admin"; fi
  LOGIN_CODE="$c"
}

worker_cli() { $DC run --rm -T worker python -m app.worker.main "$@"; }
tools_cli() { $DC --profile tools run --rm -T "$@"; }

# esperar_sano <servicio...>: cada uno healthy en 180 s.
esperar_sano() {
  local svc id t
  for svc in "$@"; do
    t=0
    while [ "$t" -lt 180 ]; do
      id="$($DC ps -q "$svc" 2> /dev/null | head -1 | tr -d '\r')"
      if [ -n "$id" ] && [ "$(docker inspect -f '{{.State.Health.Status}}' "$id" 2> /dev/null | tr -d '\r')" = healthy ]; then break; fi
      sleep 3
      t=$((t + 3))
    done
    [ "$t" -lt 180 ] || return 1
  done
}
# crypto_ok <segundos>: /health del api con "crypto": "ok".
crypto_ok() {
  local t=0 cuerpo
  while [ "$t" -le "$1" ]; do
    cuerpo="$(curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 10 "$BASE_URL/api/v1/health" 2> /dev/null | tr -d '\r' || true)"
    if printf '%s' "$cuerpo" | grep -Eq '"crypto": ?"ok"'; then return 0; fi
    sleep 3
    t=$((t + 3))
  done
  return 1
}

echo "rewrap-smoke: base $BASE, proveedor $PROVIDER"

# --- 1. socio con autorización, medida, lecturas y hash ----------------------------------------------------------------
login_admin
if [ "$LOGIN_CODE" != "200" ]; then falla "login del admin"; echo "rewrap-smoke: $fallas fallas"; exit 1; fi
SUFIJO="$(date +%s)"
DOC="9$(printf '%09d' $(( (RANDOM * 32768 + RANDOM) % 1000000000 )))"
codigo="$(http POST /api/v1/members "$(cuerpo m1 "{\"first_name\":\"Rewrap\",\"last_name\":\"Humo$SUFIJO\",\"document_type\":\"CC\",\"document\":\"$DOC\",\"email\":\"rewrap.$SUFIJO@smoke.apex.local\",\"data_consent\":true}")")"
MID="$(id_de)"
if [ "$codigo" = "201" ] && [ -n "$MID" ]; then ok "socio con autorización de datos creado"; else falla "POST /members respondió '$codigo'"; echo "rewrap-smoke: $fallas fallas"; exit 1; fi
DIA="$(date -u -d "@$(( $(date +%s) - 86400 ))" +%F)"
codigo="$(http POST "/api/v1/athletes/$MID/metrics" "$(cuerpo met "{\"measured_on\":\"$DIA\",\"weight_g\":82500,\"height_cm\":175,\"body_fat_pct\":18,\"notes\":\"rewrap-$SUFIJO\"}")")"
METRIC="$(id_de)"
if [ "$codigo" = "201" ] && [ -n "$METRIC" ]; then ok "medida creada"; else falla "alta de la medida respondió '$codigo'"; echo "rewrap-smoke: $fallas fallas"; exit 1; fi

# lecturas <etiqueta>: sesión nueva, `reveal` del documento del socio y del peso de la medida, y `--run-once notify`.
lecturas() {
  local c
  login_admin
  if [ "$LOGIN_CODE" != "200" ]; then falla "$1: login del admin"; return 1; fi
  c="$(http POST "/api/v1/members/$MID/reveal" "$(cuerpo rev1 '{"field":"document"}')")"
  if [ "$c" = "200" ] && grep -Eq "\"value\" *: *\"$DOC\"" "$T/resp"; then ok "$1: reveal del socio coincide"; else falla "$1: reveal del socio ($c)"; fi
  c="$(http POST "/api/v1/athletes/$MID/metrics/$METRIC/reveal" "$(cuerpo rev2 '{"field":"weight_g"}')")"
  if [ "$c" = "200" ] && grep -Eq '"value" *: *82500 *[,}]' "$T/resp"; then ok "$1: reveal de la medida coincide"; else falla "$1: reveal de la medida ($c)"; fi
  if worker_cli --run-once notify > /dev/null 2>&1; then ok "$1: --run-once notify sale con 0"; else falla "$1: --run-once notify no salió con 0"; fi
}
reiniciar() { # restart api worker y espera; deja la sesión lista para `lecturas`
  $DC restart api worker > /dev/null 2>&1 || { falla "restart api worker"; return 1; }
  esperar_sano api worker || { falla "api y worker no volvieron a healthy"; return 1; }
}
# Hash fijo de las columnas cifradas (socios, medidas y correo cifrado de las cuentas): la re-envoltura no debe cambiarlo.
hash_columnas() {
  sql "SELECT md5(string_agg(h, '|' ORDER BY k)) FROM (
    SELECT 'm' || id::text AS k, md5(concat_ws('~', document, phone, email, emergency_contact, birth_date)) AS h FROM members.members
    UNION ALL SELECT 'b' || id::text, md5(concat_ws('~', weight_g, height_cm, body_fat_pct, notes)) FROM athletes.body_metrics
    UNION ALL SELECT 'u' || id::text, md5(coalesce(email_cipher::text, '')) FROM auth.users) t"
}
n_alg() { sql "SELECT count(*) FROM crypto.crypto_keys WHERE wrap_algorithm = '$1'"; }
pendientes_kem() { sql "SELECT count(*) FROM crypto.crypto_keys WHERE purpose IN ('encrypt','index') AND state <> 'retired' AND wrap_algorithm <> 'ML-KEM-768'"; }
ultimo_job() { sql "SELECT status || ' ' || coalesce(error, '-') FROM crypto.crypto_jobs WHERE kind = 'rewrap_dek' ORDER BY created_at DESC LIMIT 1"; }

# rw <args...>: rewrap-keys con admin y confirmación; el código queda en RC y la salida en $T/rw.out.
RC=0
rw() {
  $DC --profile tools run --rm -T tools rewrap-keys "$@" --as "$EMAIL" --confirm REENVOLVER > "$T/rw.out" 2>&1
  RC=$?
}
# limpia_salida: la salida de rewrap-keys no lleva texto del servidor, direcciones ni credenciales.
limpia_salida() {
  if grep -Eqi 'vault:|https?://|token|passw|secret|apxk1|apxw1|AGE-SECRET' "$T/rw.out"; then falla "$1: la salida de rewrap-keys trae texto del servidor o material"; else ok "$1: salida sin texto del servidor ni material"; fi
}
# completar <destino>: repite `--max-keys 3` hasta salida 0 (máximo 20 corridas).
completar() {
  local i=0
  while [ "$i" -lt 20 ]; do
    rw --to "$1" --max-keys 3
    [ "$RC" -eq 0 ] && return 0
    [ "$RC" -eq 1 ] || return 1
    i=$((i + 1))
  done
  return 1
}

lecturas "base"
HASH0="$(hash_columnas)"
if [ -n "$HASH0" ]; then ok "hash de las columnas cifradas tomado"; else falla "no se pudo calcular el hash de las columnas"; fi
if [ "$(n_alg ML-KEM-768)" = "0" ]; then ok "ninguna llave envuelta con ML-KEM-768 al empezar"; else falla "ya hay llaves ML-KEM-768 al empezar"; fi

# --- 2. respaldo firmado, filas de firma y de envoltura, custodia -----------------------------------------------------------
respaldo_firmado() { # <etiqueta>
  local s
  s="$($DC run --rm -T backup /opt/backup/run.sh < /dev/null 2>&1 | tr -d '\r')" || { printf '%s\n' "$s" | tail -5 >&2; falla "$1: run.sh falló"; return 1; }
  case "$s" in *"listo apex-"*) ;; *) falla "$1: run.sh no terminó con 'listo'"; return 1 ;; esac
  if worker_cli --run-once backup_sign > /dev/null 2>&1; then ok "$1: respaldo y --run-once backup_sign"; else falla "$1: --run-once backup_sign no salió con 0"; return 1; fi
}
KEKOUT="apex-smoke-kek-out"
PTY_PY="$(nativa "$ROOT/scripts/ci/prod-smoke-pty.py")"
pty_tools() { # <argv JSON>: el comando del CLI bajo un pty dentro de tools, con la frase en el entorno (PTY_FRASE)
  PTY_FRASE="$PTY_FRASE" MSYS_NO_PATHCONV=1 $DC --profile tools run --rm -T --no-deps -v "$KEKOUT:/salida" -v "$PTY_PY:/t/ptyrun.py:ro" \
    -e PTY_FRASE -e PTY_ARGV="$1" --entrypoint python tools /t/ptyrun.py > /dev/null 2>&1
}
verifica_kek() { # <etiqueta>: solo con KEK local
  if pty_tools "[\"python\",\"-m\",\"app.cli\",\"verify-kek-backup\",\"/salida/kek.age\",\"--as\",\"$EMAIL\"]"; then ok "$1: verify-kek-backup --as"; else falla "$1: verify-kek-backup falló"; fi
}

if tools_cli tools init-keys --data-class backup.signature --as "$EMAIL" > /dev/null 2>&1; then ok "init-keys --data-class backup.signature"; else falla "init-keys --data-class backup.signature"; fi
if tools_cli tools init-keys --data-class key.wrap --as "$EMAIL" > /dev/null 2>&1; then ok "init-keys --data-class key.wrap (fila kem)"; else falla "init-keys --data-class key.wrap"; fi
if [ "$PROVIDER" = "local" ]; then
  docker volume rm -f "$KEKOUT" > /dev/null 2>&1 || true
  docker volume create "$KEKOUT" > /dev/null
  MSYS_NO_PATHCONV=1 $DC --profile tools run --rm -T --no-deps --user root --cap-add CHOWN -v "$KEKOUT:/salida" --entrypoint sh tools -c 'chown 10001:10001 /salida' > /dev/null 2>&1 \
    || falla "no se pudo ceder $KEKOUT a 10001"
  PTY_FRASE="$(aleatorio 16)"
  mascara "$PTY_FRASE"
  if pty_tools "[\"python\",\"-m\",\"app.cli\",\"export-kek\",\"--out\",\"/salida/kek.age\",\"--as\",\"$EMAIL\"]"; then ok "export-kek (copia de la KEK con age -p)"; else falla "export-kek falló"; fi
  verifica_kek "inicio"
else
  nota "verify-kek-backup no aplica: la KEK local ya se retiró (S5-D186) y el manifiesto lleva la instantánea de OpenBao"
fi
respaldo_firmado "inicio"
if tools_cli tools verify-backup > /dev/null 2>&1; then ok "verify-backup (minisign, digests y firma del bus)"; else falla "verify-backup no salió con 0"; fi

# --- 3. a ML-KEM-768 en tandas, con lecturas entre una y otra ---------------------------------------------------------------
rw --to ML-KEM-768 --dry-run
if [ "$RC" -eq 0 ] && grep -q 'total=' "$T/rw.out"; then ok "rewrap-keys --dry-run: plan sin escribir"; else falla "rewrap-keys --dry-run salió con $RC"; fi
if [ "$(n_alg ML-KEM-768)" = "0" ]; then ok "--dry-run no escribió nada"; else falla "--dry-run escribió"; fi

rw --to ML-KEM-768 --max-keys 3
if [ "$RC" -eq 1 ]; then ok "primera tanda (--max-keys 3): interrumpida, salida 1"; else falla "primera tanda salió con $RC (se esperaba 1)"; fi
limpia_salida "primera tanda"
N1="$(n_alg ML-KEM-768)"
if [ "$N1" -ge 1 ] 2> /dev/null && [ "$N1" -le 3 ]; then ok "primera tanda: $N1 llaves en ML-KEM-768"; else falla "primera tanda dejó '$N1' llaves ML-KEM-768 (se esperaban de 1 a 3)"; fi
if reiniciar; then lecturas "tanda 1 con envolturas mezcladas"; fi

# 4. OpenBao: sellar a mitad, desellar y reanudar ------------------------------------------------------------------------------
estado_sello() { $DC exec -T openbao wget -q -O - http://127.0.0.1:8200/v1/sys/seal-status 2> /dev/null | tr ',' '\n' | sed -n 's/.*"sealed": *\([a-z]*\).*/\1/p' | tr -d '\r'; }
desellar() { # lee tres llaves del descriptor y las manda por stdin de wget; nada en archivo, argv ni log
  local k llaves=() n=0
  while [ "$n" -lt 3 ] && IFS= read -r -t 5 -u "$REWRAP_SMOKE_KEYS_FD" k; do
    llaves+=("$k")
    n=$((n + 1))
  done
  k=""
  [ "$n" -eq 3 ] || { llaves=(); return 1; }
  for k in "${llaves[@]}"; do
    printf '{"key":"%s"}' "$k" | $DC exec -T openbao wget -q -O /dev/null --header 'Content-Type: application/json' --post-file=/dev/stdin http://127.0.0.1:8200/v1/sys/unseal
  done
  llaves=(); k=""
}
if [ "$PROVIDER" = "openbao" ]; then
  FD="${REWRAP_SMOKE_KEYS_FD:-}"
  case "$FD" in [3-9]) if { true >&"$FD"; } 2> /dev/null; then FD_OK=1; else FD_OK=0; fi ;; *) FD_OK=0 ;; esac
  if [ "$FD_OK" -eq 1 ]; then
    $DC restart openbao > /dev/null 2>&1
    esperar_sano openbao || falla "openbao no volvió a healthy tras el reinicio"
    if [ "$(estado_sello)" = "true" ]; then ok "openbao sellado a mitad de la re-envoltura"; else falla "openbao no quedó sellado"; fi
    rw --to ML-KEM-768
    JOB="$(ultimo_job)"
    if [ "$RC" -eq 1 ] && printf '%s' "$JOB" | grep -Eq '^failed [a-z_]+$' && [ "$JOB" != "failed interrupted" ]; then ok "con openbao sellado: salida 1 y job failed con código ($JOB)"; else falla "con openbao sellado: salida $RC y job '$JOB' (se esperaba 1 y failed <código>)"; fi
    limpia_salida "con openbao sellado"
    if desellar && [ "$(estado_sello)" = "false" ]; then ok "openbao desellado con tres llaves del descriptor"; else falla "no se pudo desellar con las llaves del descriptor"; fi
    if crypto_ok 90; then ok "el api se recuperó sin reiniciar (/health con crypto ok)"; else falla "el api no recuperó crypto ok tras el desello"; fi
  elif [ -n "${CI:-}" ]; then
    falla "CI definida: falta el descriptor de las llaves de desello (REWRAP_SMOKE_KEYS_FD) para sellar a mitad"
  else
    nota "omitido: sellar a mitad exige el descriptor REWRAP_SMOKE_KEYS_FD con las llaves de desello (solo Linux/CI; las llaves nunca van a un archivo)"
  fi
fi

# 3 (cont.). segunda tanda y el resto hasta terminar ---------------------------------------------------------------------------
rw --to ML-KEM-768 --max-keys 3
[ "$RC" -le 1 ] && ok "segunda tanda (reanuda el mismo trabajo): salida $RC" || falla "segunda tanda salió con $RC"
if reiniciar; then lecturas "tanda 2 con envolturas mezcladas"; fi
if completar ML-KEM-768; then ok "re-envoltura a ML-KEM-768 completa (salida 0)"; else falla "la re-envoltura a ML-KEM-768 no terminó (último código $RC)"; fi
if [ "$(pendientes_kem)" = "0" ]; then ok "ninguna DEK de encrypt|index queda fuera de ML-KEM-768"; else falla "quedan DEK sin re-envolver"; fi
if [ "$(ultimo_job)" = "done -" ]; then ok "el último job rewrap_dek quedó en done"; else falla "último job rewrap_dek: '$(ultimo_job)'"; fi
rw --to ML-KEM-768
if [ "$RC" -eq 0 ] && grep -q 'nada que re-envolver' "$T/rw.out"; then ok "repetir el comando no hace nada (idempotente)"; else falla "repetir rewrap-keys salió con $RC o re-envolvió algo"; fi
if reiniciar; then lecturas "todo en ML-KEM-768"; fi
if [ "$(hash_columnas)" = "$HASH0" ]; then ok "hash idéntico con todas las DEK en ML-KEM-768"; else falla "el hash de las columnas cifradas cambió con ML-KEM-768"; fi

# --- 5. custodia, KEK, retiros y CBOM con la kem viva ------------------------------------------------------------------------------
[ "$PROVIDER" != "local" ] || verifica_kek "tras la re-envoltura"
if [ "$PROVIDER" = "openbao" ]; then
  respaldo_firmado "antes de rotate-kek"
  if tools_cli tools rotate-kek --as "$EMAIL" > /dev/null 2>&1; then ok "rotate-kek (la kem y las DEK de OpenBao quedan en la versión vigente)"; else falla "rotate-kek no salió con 0"; fi
  respaldo_firmado "tras rotate-kek"
  # `--trim` pide la palabra RECORTAR por la entrada estándar; no tiene --yes ni --confirm (S10-D117).
  if printf 'RECORTAR\n' | tools_cli tools rotate-kek --trim --as "$EMAIL" > /dev/null 2>&1; then ok "rotate-kek --trim"; else falla "rotate-kek --trim no salió con 0"; fi
  if reiniciar; then lecturas "tras rotate-kek --trim"; fi
  if [ "$(hash_columnas)" = "$HASH0" ]; then ok "hash idéntico tras rotate-kek --trim"; else falla "el hash cambió tras rotate-kek --trim"; fi
fi
KEM_ID="$(sql "SELECT id FROM crypto.crypto_keys WHERE purpose = 'kem' AND state = 'active' LIMIT 1")"
if [ -n "$KEM_ID" ]; then
  tools_cli tools retire-key "$KEM_ID" --as "$EMAIL" --confirm-audit-blobs 0 > /dev/null 2>&1; RC=$?
  if [ "$RC" -eq 1 ] || [ "$RC" -eq 2 ]; then ok "retire-key sobre la kem se niega (salida $RC)"; else falla "retire-key sobre la kem salió con $RC (se esperaba un rechazo, 1 o 2)"; fi
  if [ "$(sql "SELECT state FROM crypto.crypto_keys WHERE id = '$KEM_ID'")" = "active" ]; then ok "la fila kem sigue activa"; else falla "la fila kem cambió de estado"; fi
else
  falla "no hay fila kem activa"
fi
if [ "$PROVIDER" = "local" ]; then
  tools_cli tools retire-local-kek --yes --as "$EMAIL" > /dev/null 2>&1; RC=$?
  if [ "$RC" -eq 1 ] || [ "$RC" -eq 2 ]; then ok "retire-local-kek se niega con una kem local (salida $RC)"; else falla "retire-local-kek salió con $RC (se esperaba un rechazo, 1 o 2)"; fi
  if tools_cli --no-deps --entrypoint sh tools -c 'test -e /run/apex/keys/custody/kek.bin || test -e /run/apex/keys/kek.bin' > /dev/null 2>&1; then ok "la KEK local sigue en su sitio"; else falla "la KEK local ya no existe"; fi
else
  nota "retire-local-kek ya lo corrió prod-smoke.sh antes de este ensayo (la KEK local no existe)"
fi
for fmt in json cyclonedx; do
  if tools_cli tools cbom --format "$fmt" --as "$EMAIL" > "$T/cbom.$fmt" 2> /dev/null && [ -s "$T/cbom.$fmt" ]; then ok "cbom --format $fmt"; else falla "cbom --format $fmt"; fi
done
if grep -q 'ML-KEM-768' "$T/cbom.cyclonedx" 2> /dev/null; then ok "el CBOM CycloneDX registra la envoltura ML-KEM-768"; else falla "el CBOM CycloneDX no menciona ML-KEM-768"; fi
rm -f "$T/cbom.json" "$T/cbom.cyclonedx"

# --- 6. de vuelta a la envoltura clásica ---------------------------------------------------------------------------------------------
respaldo_firmado "antes de volver a classic"
if completar classic; then ok "rewrap-keys --to classic completo (salida 0)"; else falla "rewrap-keys --to classic no terminó (último código $RC)"; fi
if [ "$(n_alg ML-KEM-768)" = "0" ]; then ok "ninguna llave queda en ML-KEM-768"; else falla "quedan llaves en ML-KEM-768"; fi
if reiniciar; then lecturas "de vuelta en classic"; fi
if [ "$(hash_columnas)" = "$HASH0" ]; then ok "hash idéntico tras volver a classic"; else falla "el hash de las columnas cifradas cambió tras volver a classic"; fi

# --- 7. muerte real del proceso ---------------------------------------------------------------------------------------------------------
MUERTE="apex-smoke-rewrap-muerte"
LOGRADA=0
intento=1
while [ "$intento" -le 3 ] && [ "$LOGRADA" -eq 0 ]; do
  docker rm -f "$MUERTE" > /dev/null 2>&1 || true
  $DC --profile tools run --rm -T --name "$MUERTE" tools rewrap-keys --to ML-KEM-768 --as "$EMAIL" --confirm REENVOLVER > "$T/muerte.out" 2>&1 &
  PID=$!
  MATADO=0
  t=0
  while [ "$t" -lt 240 ] && kill -0 "$PID" 2> /dev/null; do
    FILAS="$(sql "SELECT count(*) FROM crypto.crypto_ops o WHERE o.verb = 'wrap' AND o.batch_id = (SELECT id FROM crypto.crypto_jobs WHERE kind = 'rewrap_dek' ORDER BY created_at DESC LIMIT 1)")"
    if [ "${FILAS:-0}" -ge 1 ] 2> /dev/null; then
      if docker kill -s KILL "$MUERTE" > /dev/null 2>&1; then MATADO=1; fi
      break
    fi
    t=$((t + 1))
  done
  wait "$PID" 2> /dev/null || true
  docker rm -f "$MUERTE" > /dev/null 2>&1 || true
  JOB="$(ultimo_job)"
  case "$JOB" in
    running*|pending*) if [ "$MATADO" -eq 1 ]; then LOGRADA=1; fi ;;
  esac
  if [ "$LOGRADA" -eq 0 ]; then
    # Terminó antes del corte: se vuelve a classic para que el siguiente intento tenga trabajo pendiente.
    nota "muerte, intento $intento: el comando terminó antes del corte (job '$JOB')"
    completar classic > /dev/null 2>&1 || true
    intento=$((intento + 1))
  fi
done
if [ "$LOGRADA" -eq 1 ]; then
  ok "muerte real: SIGKILL al contenedor tools tras la primera fila wrap; el job quedó sin terminar ($JOB)"
  sleep 5
  if reiniciar; then lecturas "tras la muerte (envolturas mezcladas)"; fi
  if [ "$(hash_columnas)" = "$HASH0" ]; then ok "hash idéntico con el corte a medias"; else falla "el hash cambió tras la muerte del proceso"; fi
  reanudado=0
  for _ in 1 2 3 4 5; do
    rw --to ML-KEM-768 --max-keys 50
    if [ "$RC" -eq 0 ]; then reanudado=1; break; fi
    sleep 5
  done
  if [ "$reanudado" -eq 1 ]; then ok "reanudación tras la muerte: la re-envoltura terminó (salida 0)"; else falla "no se pudo reanudar tras la muerte (último código $RC)"; fi
  if [ "$(pendientes_kem)" = "0" ]; then ok "tras reanudar no queda ninguna DEK fuera de ML-KEM-768"; else falla "tras reanudar quedan DEK sin re-envolver"; fi
  if reiniciar; then lecturas "tras reanudar"; fi
  respaldo_firmado "cierre"
  if completar classic; then ok "vuelta a classic al cerrar"; else falla "no se pudo volver a classic al cerrar"; fi
  if reiniciar; then lecturas "cierre en classic"; fi
  if [ "$(hash_columnas)" = "$HASH0" ]; then ok "hash idéntico al cerrar"; else falla "el hash cambió al cerrar"; fi
else
  nota "no logrado en el smoke; cubierto por R2"
fi

[ "$PROVIDER" != "local" ] || docker volume rm -f "$KEKOUT" > /dev/null 2>&1 || true
echo "rewrap-smoke: $fallas fallas"
[ "$fallas" -eq 0 ]
