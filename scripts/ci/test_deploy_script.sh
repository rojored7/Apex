#!/usr/bin/env bash
# test_deploy_script.sh: pruebas de infra/deploy.sh con docker, git, curl, sleep y stat FALSOS
# (S4B-B4, US-117, paso 78; S4B-D41, D67, D78, D94). Bash puro. No toca ningun daemon ni repo.
#
# Contrato que fija este archivo (lo implementa el Verde, paso 80):
#   deploy.sh --ref <vX.Y.Z> --expect-sha <40 hex> [--kek-file <ruta>] [--i-know-no-backup]
#             [--i-know-unsigned-ref]
#   - salidas: 0 ok; 2 uso o preverificacion (sin tocar docker salvo `compose ... config -q`);
#     distinto de 0 si falla algo posterior (respaldo, build); la salud falla con 1;
#   - la raiz es el padre de infra/ (se calcula desde la ruta del script, no desde el cwd);
#   - --ref con forma vX.Y.Z (nunca main); --expect-sha de 40 hex; ambos obligatorios;
#   - orden: argumentos -> git (fetch --tags, rev-parse REF^{commit} == SHA, verify-tag solo si
#     existe .github/allowed_signers, checkout -q, status --porcelain vacio) -> archivos (.env y
#     .env.ops presentes, modo `stat -c %a` <= 600, propietario `stat -c %u` == `id -u`, no
#     rastreados con `git ls-files --error-unmatch`, sin `cambiar-esto`, .env sin ^POSTGRES_ ni
#     ^DATABASE_URL=, APEX_{API,WORKER,BACKUP}_DB_PASSWORD de >= 24 caracteres y distintas,
#     --kek-file legible, BACKUP_AGE_RECIPIENT y BACKUP_SIGN_PUBKEY no vacios salvo con
#     --i-know-no-backup) -> `docker compose --env-file .env --env-file .env.ops -f
#     infra/compose.yml config -q` -> db en marcha (`compose ... ps ... db` imprime algo; si no,
#     salida 2) -> respaldo `compose ... run --rm backup /opt/backup/run.sh --prefix pre-deploy`
#     (se toma el nombre de la linea `run.sh: listo pre-deploy-AAAAMMDD-HHMMSS`) y comprobacion
#     de los dos archivos, .minisig y cabecera age mediante otro `compose ... run|exec` (sin
#     nombrar run.sh) -> `docker tag` de las tres imagenes a `:prev-<fecha>` y
#     <DEPLOY_STATE_DIR>/deploy-<fecha>.state.json -> `compose ... build` (o, con
#     DEPLOY_SKIP_BUILD=1, `docker image inspect` de la etiqueta OCI revision == REF, si no 2)
#     -> `compose ... up -d` -> sondeo con curl de http://127.0.0.1:$WEB_PORT/api/v1/health cada
#     3 s (sleep) hasta DEPLOY_HEALTH_TIMEOUT, exito con "db":"ok" y "migrations":"ok" en el
#     cuerpo -> lectura de /proc/1/environ del api (S4B-D56) -> exito imprime la `version`;
#     fallo imprime 100 lineas del log del api (`logs --tail 100 api`) y escribe
#     <DEPLOY_STATE_DIR>/rollback-<fecha>.txt;
#   - variables: DEPLOY_NOW (AAAAMMDD-HHMMSS, solo pruebas), DEPLOY_STATE_DIR (por omision
#     FUERA del repo, para no ensuciar el arbol), DEPLOY_HEALTH_TIMEOUT (por omision 120),
#     DEPLOY_SKIP_BUILD, WEB_PORT (del .env.ops);
#   - deploy-<fecha>.state.json (sin jq) lleva las claves "ref", "sha", "prev_tag", "manifest" y
#     "images"; rollback-<fecha>.txt nombra las etiquetas prev-*, la ruta del manifiesto y la
#     frase "este script no restaura la base", y no contiene PASSWORD, SECRET ni AGE-SECRET.
# Fallo esperado en el Rojo: el stub sale con 99.
# Rojo S6-W0-4 (S6-D63, D64, D82; E11): perfil tls en DEPLOY_COMPOSE_EXTRA, real-ip.conf fuera del árbol y
# prod-smoke/compose-smoke con el perfil tls (bloques «Rojo S6-W0-4» al final).
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
SRC_DEPLOY="$ROOT/infra/deploy.sh"
FAKES_SRC="$ROOT/scripts/ci/fakes"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/apex-deploy-tests.XXXXXX")"
trap 'rm -rf "$TMP_ROOT"' EXIT
PASSES=0
FAILS=0
_ok() { PASSES=$((PASSES + 1)); echo "  ok   $1"; }
_fail() { FAILS=$((FAILS + 1)); echo "  FALLA $1"; }
assert_eq() { if [ "$2" = "$3" ]; then _ok "$1"; else _fail "$1 (esperado '$2', obtenido '$3')"; fi; }
assert_contains() { case "$2" in *"$3"*) _ok "$1" ;; *) _fail "$1 (no contiene '$3')" ;; esac; }
assert_lacks() { case "$2" in *"$3"*) _fail "$1 (contiene '$3')" ;; *) _ok "$1" ;; esac; }
assert_nonzero() { if [ "$2" -ne 0 ]; then _ok "$1"; else _fail "$1 (salio con 0)"; fi; }

echo "test_deploy_script"
if [ ! -f "$SRC_DEPLOY" ]; then
  _fail "existe infra/deploy.sh"
  echo "test_deploy_script: $FAILS fallas"
  exit 1
fi

# --- falsos ejecutables en una carpeta propia (Windows no guarda el bit +x) -------------------
FAKEBIN="$TMP_ROOT/bin"
mkdir -p "$FAKEBIN"
for f in docker git curl sleep stat; do
  cp "$FAKES_SRC/$f" "$FAKEBIN/$f"
  chmod +x "$FAKEBIN/$f"
done

SHA=0123456789abcdef0123456789abcdef01234567
OTRO_SHA=fedcba9876543210fedcba9876543210fedcba98
REF=v0.1.0
NOW=20261103-120000
N=0
R=""; LOGD=""; LOGG=""; STATE=""

# mk_repo: crea un repositorio de prueba con .env y .env.ops validos e inventados (no reales).
mk_repo() {
  N=$((N + 1))
  R="$TMP_ROOT/repo$N"
  mkdir -p "$R/infra" "$R/state"
  cp "$SRC_DEPLOY" "$R/infra/deploy.sh"
  : > "$R/infra/compose.yml"
  # Rojo S6-W0-4: el overlay tls y la plantilla de real-ip.conf viajan con la etiqueta (la plantilla es la real).
  : > "$R/infra/compose.tls.yml"
  mkdir -p "$R/infra/nginx/snippets"
  [ ! -f "$ROOT/infra/nginx/snippets/real-ip.conf.in" ] || cp "$ROOT/infra/nginx/snippets/real-ip.conf.in" "$R/infra/nginx/snippets/real-ip.conf.in"
  printf 'ENV=production\nCORS_ORIGINS=https://apex.ejemplo.local\nLOG_LEVEL=INFO\n' > "$R/.env"
  cat > "$R/.env.ops" << 'OPS'
POSTGRES_USER=apex
POSTGRES_PASSWORD=prueba-propietario-0000000000000000
POSTGRES_DB=apex
DATABASE_URL=postgresql+asyncpg://apex:prueba-propietario-0000000000000000@db:5432/apex
APEX_API_DB_PASSWORD=prueba-rol-api-1111111111111111
APEX_WORKER_DB_PASSWORD=prueba-rol-worker-22222222222222
APEX_BACKUP_DB_PASSWORD=prueba-rol-backup-33333333333333
APEX_OWNER_DB_PASSWORD=prueba-rol-owner-4444444444444444
BACKUP_AGE_RECIPIENT=age1-destinatario-de-prueba
BACKUP_SIGN_PUBKEY=RWQ-clave-publica-de-prueba
WEB_PORT=8480
MIGRATE_DB_USER=apex_owner
OPS
  printf 'age-encryption.org/v1\nmaterial-de-prueba\n' > "$R/kek.bin"
  LOGD="$R/docker.log"; LOGG="$R/git.log"; : > "$LOGD"; : > "$LOGG"
  STATE="$R/state"
}

# set_var <archivo> <CLAVE> <valor>: reemplaza (o anade) CLAVE=valor en el repo actual.
set_var() {
  local f="$R/$1" k="$2" v="$3"
  { grep -v "^$k=" "$f" || true; printf '%s=%s\n' "$k" "$v"; } > "$f.tmp"
  mv "$f.tmp" "$f"
}
drop_var() { { grep -v "^$2=" "$R/$1" || true; } > "$R/$1.tmp"; mv "$R/$1.tmp" "$R/$1"; }

# d [VAR=valor ...] -- <argumentos de deploy.sh>: corre deploy.sh con los falsos; deja RC y OUT.
RC=0; OUT=""
d() {
  local extra=()
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do extra+=("$1"); shift; done
  [ "$#" -gt 0 ] && shift
  RC=0
  OUT="$(cd "$R" && env \
      PATH="$FAKEBIN:$PATH" HOME="$R" \
      FAKE_DOCKER_LOG="$LOGD" FAKE_GIT_LOG="$LOGG" FAKE_CURL_LOG="$R/curl.log" FAKE_DOCKER_UPENV_LOG="$R/upenv.log" FAKE_SLEEP_LOG="$R/sleep.log" \
      FAKE_GIT_REV="$SHA" DEPLOY_NOW="$NOW" DEPLOY_STATE_DIR="$STATE" DEPLOY_HEALTH_TIMEOUT=3 \
      ${extra[@]+"${extra[@]}"} \
      bash infra/deploy.sh "$@" 2>&1)" || RC=$?
}
# Argumentos validos (una palabra por argumento; las rutas de prueba no llevan espacios).
# (S4B-D179: sin .github/allowed_signers la etiqueta no tiene firma verificable y se exige la bandera.)
buenos() { echo --ref "$REF" --expect-sha "$SHA" --kek-file "$R/kek.bin" --i-know-unsigned-ref; }
sin_firma_ok() { echo --ref "$REF" --expect-sha "$SHA" --kek-file "$R/kek.bin"; }
# docker_ajeno: lineas del registro de docker que NO son `config -q` (debe quedar vacio en los 2).
docker_ajeno() { grep -Ev ' config -q|(^|[[:space:]])version([[:space:]]|$)' "$LOGD" || true; }
# S6-W0-2 (S6-D78): las dos consultas de versión no cuentan como «usar docker» (van antes que git).
docker_sin_version() { grep -Ev '(^|[[:space:]])version([[:space:]]|$)' "$LOGD" || true; }

# caso_2 <descripcion> [VAR=valor ...] -- <args>: sale con 2 y sin docker salvo config -q.
caso_2() {
  local desc="$1"; shift
  d "$@"
  assert_eq "$desc: sale con 2" 2 "$RC"
  assert_eq "$desc: ningun docker salvo config -q" "" "$(docker_ajeno)"
}

echo "-- argumentos"
mk_repo; d --
assert_eq "sin argumentos: sale con 2" 2 "$RC"
mk_repo; d -- --expect-sha "$SHA"
assert_eq "sin --ref: sale con 2" 2 "$RC"
mk_repo; d -- --ref "$REF"
assert_eq "--ref sin --expect-sha: sale con 2" 2 "$RC"
assert_eq "--ref sin --expect-sha: sin docker" "" "$(cat "$LOGD")"
mk_repo; d -- --ref main --expect-sha "$SHA" --kek-file "$R/kek.bin"
assert_eq "--ref main (no es una etiqueta vX.Y.Z): sale con 2" 2 "$RC"
mk_repo; d -- --ref "$REF" --expect-sha abc123 --kek-file "$R/kek.bin"
assert_eq "--expect-sha corto: sale con 2" 2 "$RC"
mk_repo; d -- --ref "$REF" --expect-sha "$SHA" --opcion-rara
assert_eq "opcion desconocida: sale con 2" 2 "$RC"
assert_eq "argumentos invalidos: sin docker" "" "$(cat "$LOGD")"

echo "-- git: SHA, arbol limpio y firma"
mk_repo; d FAKE_GIT_REV="$OTRO_SHA" -- $(buenos)
assert_eq "SHA distinto: sale con 2" 2 "$RC"
assert_eq "SHA distinto: no llama a docker" "" "$(docker_sin_version)"
assert_contains "SHA distinto: lo dice" "$OUT" "SHA"
mk_repo; d FAKE_GIT_REV="" -- $(buenos)
assert_eq "la etiqueta no existe (rev-parse falla): sale con 2" 2 "$RC"
mk_repo; d FAKE_GIT_FETCH_RC=1 -- $(buenos)
assert_eq "git fetch --tags falla: sale con 2" 2 "$RC"
assert_eq "git fetch falla: no llama a docker" "" "$(docker_sin_version)"
mk_repo; d FAKE_GIT_PORCELAIN=" M api/src/app/main.py" -- $(buenos)
assert_eq "arbol sucio: sale con 2" 2 "$RC"
assert_eq "arbol sucio: no llama a docker" "" "$(docker_sin_version)"
mk_repo; d -- $(buenos)
assert_lacks "con --i-know-unsigned-ref y sin allowed_signers no llama a verify-tag" "$(cat "$LOGG")" "verify-tag"
assert_contains "usa git fetch --tags" "$(cat "$LOGG")" "fetch --tags"
assert_contains "verifica la etiqueta con rev-parse" "$(cat "$LOGG")" "rev-parse"
assert_contains "pasa al SHA desprendido con checkout -q --detach" "$(cat "$LOGG")" "checkout -q --detach $SHA"
assert_lacks "nunca hace push" "$(cat "$LOGG")" "push"
assert_lacks "nunca hace pull" "$(cat "$LOGG")" "pull"
# M2 (S4B-D179): fail-closed. Sin allowed_signers y sin la bandera: 2, sin checkout ni docker.
mk_repo; d -- $(sin_firma_ok)
assert_eq "sin allowed_signers ni --i-know-unsigned-ref: sale con 2" 2 "$RC"
assert_contains "sin firma: el mensaje pide --i-know-unsigned-ref" "$OUT" "etiqueta sin firma verificable: use --i-know-unsigned-ref"
assert_lacks "sin firma: no hay checkout" "$(cat "$LOGG")" "checkout"
assert_eq "sin firma: no llama a docker" "" "$(docker_sin_version)"
mk_repo; mkdir -p "$R/.github"; printf 'rojored7 ssh-ed25519 AAAA-de-prueba\n' > "$R/.github/allowed_signers"
d FAKE_GIT_VERIFY_RC=1 -- $(sin_firma_ok)
assert_eq "allowed_signers presente y firma invalida: sale con 2" 2 "$RC"
assert_contains "con allowed_signers llama a verify-tag" "$(cat "$LOGG")" "verify-tag"
assert_lacks "firma invalida: no hay checkout" "$(cat "$LOGG")" "checkout"
mk_repo; mkdir -p "$R/.github"; printf 'rojored7 ssh-ed25519 AAAA-de-prueba\n' > "$R/.github/allowed_signers"
d -- $(sin_firma_ok)
assert_eq "allowed_signers presente y firma valida, sin bandera: sale con 0" 0 "$RC"
mk_repo; mkdir -p "$R/.github"; printf 'rojored7 ssh-ed25519 AAAA-de-prueba\n' > "$R/.github/allowed_signers"
d FAKE_GIT_VERIFY_RC=1 -- $(buenos)
assert_eq "firma invalida con --i-know-unsigned-ref: sigue (0)" 0 "$RC"

echo "-- M1: el checkout va despues de las comprobaciones que no dependen del codigo nuevo"
# S4B-D191: un .env copiado del ejemplo conserva el comentario de cabecera que nombra cambiar-esto.
mk_repo; { printf '# ejemplo: cambiar todos los "cambiar-esto"\n'; cat "$R/.env"; } > "$R/.env.n"; mv "$R/.env.n" "$R/.env"
{ printf '  # tambien indentado: cambiar-esto\n'; cat "$R/.env.ops"; } > "$R/.env.ops.n"; mv "$R/.env.ops.n" "$R/.env.ops"
d -- $(buenos)
assert_eq "cambiar-esto solo en comentarios: sale con 0" 0 "$RC"
mk_repo; set_var .env OTRA_CLAVE cambiar-esto; d -- $(buenos)
assert_eq "fallo de .env: sale con 2" 2 "$RC"
assert_lacks "fallo de .env: no hubo checkout (HEAD intacto)" "$(cat "$LOGG")" "checkout"
mk_repo; d FAKE_STAT_MODE=644 -- $(buenos)
assert_lacks "modo 644: no hubo checkout" "$(cat "$LOGG")" "checkout"
mk_repo; set_var .env.ops BACKUP_SIGN_PUBKEY ""; d -- $(buenos)
assert_lacks "sin llave publica de firma: no hubo checkout" "$(cat "$LOGG")" "checkout"
mk_repo; d -- --ref "$REF" --expect-sha "$SHA" --kek-file "$R/no-existe.bin" --i-know-unsigned-ref
assert_lacks "KEK ausente: no hubo checkout" "$(cat "$LOGG")" "checkout"
mk_repo; d DEPLOY_SKIP_BUILD=1 FAKE_DOCKER_REVISION=otra -- $(buenos)
assert_lacks "SKIP_BUILD con etiqueta distinta: no hubo checkout" "$(cat "$LOGG")" "checkout"
mk_repo; d FAKE_DOCKER_CONFIG_RC=1 -- $(buenos)
assert_eq "config -q falla tras el checkout: sale con 2" 2 "$RC"
assert_eq "config -q falla: checkout al SHA y vuelta al codigo anterior (2 checkouts)" 2 "$(grep -c '^checkout' "$LOGG")"
mk_repo; d FAKE_DOCKER_DB_RUNNING=0 -- $(buenos)
assert_eq "db detenida: tambien restaura el codigo (2 checkouts)" 2 "$(grep -c '^checkout' "$LOGG")"
mk_repo; d -- $(buenos)
assert_eq "camino feliz: un solo checkout (no se restaura)" 1 "$(grep -c '^checkout' "$LOGG")"

echo "-- L5, L6, L7: DEPLOY_NOW, DEPLOY_COMPOSE_EXTRA y cabecera de la KEK"
mk_repo; d DEPLOY_NOW="../../etc/x" -- $(buenos)
assert_eq "DEPLOY_NOW con forma invalida: sale con 2" 2 "$RC"
mk_repo; d DEPLOY_COMPOSE_EXTRA="infra/compose.otro.yml" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA fuera de la lista blanca: 2" 2 "$RC"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=infra/*" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA con comodin: 2" 2 "$RC"
mk_repo; d DEPLOY_COMPOSE_EXTRA="infra/compose.verify.yml" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA=infra/compose.verify.yml: 0" 0 "$RC"
assert_contains "pasa -f infra/compose.verify.yml a compose" "$(cat "$LOGD")" "-f infra/compose.verify.yml"
mk_repo; printf 'no-es-age\nmaterial\n' > "$R/kek.bin"
caso_2 "KEK sin cabecera age" -- $(buenos)
mk_repo; : > "$R/kek.bin"
caso_2 "KEK vacia" -- $(buenos)

echo "-- L4: el log del api se filtra antes de imprimirlo"
mk_repo
d FAKE_CURL_BODY='{"status":"degraded","db":"ok","migrations":"mismatch"}' FAKE_DOCKER_LOG_EXTRA="error input_value=secreto-123 TOKEN=abc" -- $(buenos)
assert_eq "salud en mismatch (log con valores): sale con 1" 1 "$RC"
assert_contains "se imprime el log normal" "$OUT" "linea de log falsa 1"
assert_lacks "no se imprime input_value" "$OUT" "input_value"
assert_lacks "no se imprime TOKEN" "$OUT" "TOKEN"

echo "-- el api debe traer DATABASE_URL con su rol"
mk_repo; d FAKE_DOCKER_DATABASE_URL="" -- $(buenos)
assert_eq "DATABASE_URL ausente en el api: sale con 1" 1 "$RC"
mk_repo; d FAKE_DOCKER_DATABASE_URL="postgresql+asyncpg://apex:x@db:5432/apex" -- $(buenos)
assert_eq "DATABASE_URL con el propietario: sale con 1" 1 "$RC"

echo "-- S5-W0-3 (L-9): las variables prohibidas del api suman POSTGRES_*; web no ve SMTP_* ni TELEGRAM_*"
mk_repo; d FAKE_DOCKER_API_ENV_EXTRA="POSTGRES_USER=apex" -- $(buenos)
assert_eq "api con POSTGRES_USER: sale con 1" 1 "$RC"
assert_contains "nombra POSTGRES_USER" "$OUT" "POSTGRES_USER"
assert_lacks "no imprime el valor" "$OUT" "POSTGRES_USER=apex"
mk_repo; d FAKE_DOCKER_API_ENV_EXTRA="POSTGRES_DB=apex" -- $(buenos)
assert_eq "api con POSTGRES_DB: sale con 1" 1 "$RC"
mk_repo; d FAKE_DOCKER_API_ENV_EXTRA="SMTP_PASSWORD=x TELEGRAM_BOT_TOKEN=y OPENBAO_TOKEN_FILE=/run/apex/openbao/token" -- $(buenos)
assert_eq "api con SMTP_PASSWORD, TELEGRAM_BOT_TOKEN y OPENBAO_TOKEN_FILE (le tocan): 0" 0 "$RC"
mk_repo; d -- $(buenos)
assert_eq "web limpio: 0" 0 "$RC"
assert_contains "deploy.sh lee /proc/1/environ de web" "$(cat "$LOGD")" "exec -T web"
mk_repo; d FAKE_DOCKER_WEB_ENV="SMTP_HOST=smtp.ejemplo.test" -- $(buenos)
assert_eq "web con SMTP_HOST: sale con 1" 1 "$RC"
assert_contains "nombra SMTP_HOST" "$OUT" "SMTP_HOST"
mk_repo; d FAKE_DOCKER_WEB_ENV="TELEGRAM_CHAT_ID=-100123" -- $(buenos)
assert_eq "web con TELEGRAM_CHAT_ID: sale con 1" 1 "$RC"
mk_repo; d FAKE_DOCKER_WEB_ENV="SMTP_PASSWORD=secreto-web-123" -- $(buenos)
assert_eq "web con SMTP_PASSWORD: sale con 1" 1 "$RC"
assert_lacks "no imprime el valor del secreto" "$OUT" "secreto-web-123"

echo "-- S5-W0-3 (revisión de seguridad, M1 y M2): secretos de canal fuera de .env; BACKUP_SIGN_PUBKEY fuera del api"
mk_repo; printf 'SMTP_PASSWORD=secreto-en-env-123\n' >> "$R/.env"; d -- $(buenos)
assert_eq ".env con SMTP_PASSWORD con valor: sale con 2" 2 "$RC"
assert_contains "nombra SMTP_PASSWORD" "$OUT" "SMTP_PASSWORD"
assert_lacks "no imprime el valor" "$OUT" "secreto-en-env-123"
assert_eq "sin docker" "" "$(docker_sin_version)"
mk_repo; printf 'TELEGRAM_BOT_TOKEN=123456:token-en-env\n' >> "$R/.env"; d -- $(buenos)
assert_eq ".env con TELEGRAM_BOT_TOKEN con valor: sale con 2" 2 "$RC"
assert_lacks "no imprime el token" "$OUT" "token-en-env"
mk_repo; printf 'SMTP_PASSWORD=\nTELEGRAM_BOT_TOKEN=\n' >> "$R/.env"; d -- $(buenos)
assert_eq ".env con las dos claves en blanco: 0" 0 "$RC"
mk_repo; printf 'SMTP_PASSWORD=desde-ops\nTELEGRAM_BOT_TOKEN=desde-ops\n' >> "$R/.env.ops"; d -- $(buenos)
assert_eq "las dos con valor en .env.ops: 0" 0 "$RC"
mk_repo; d FAKE_DOCKER_API_ENV_EXTRA="BACKUP_SIGN_PUBKEY=RWQ-x" -- $(buenos)
assert_eq "api con BACKUP_SIGN_PUBKEY: sale con 1" 1 "$RC"
assert_contains "nombra BACKUP_SIGN_PUBKEY" "$OUT" "BACKUP_SIGN_PUBKEY"
assert_lacks "no imprime el valor" "$OUT" "RWQ-x"

echo "-- .env y .env.ops"
mk_repo; rm "$R/.env"
caso_2 "sin .env" -- $(buenos)
mk_repo; rm "$R/.env.ops"
caso_2 "sin .env.ops" -- $(buenos)
mk_repo; set_var .env POSTGRES_PASSWORD ""
caso_2 ".env con POSTGRES_PASSWORD=" -- $(buenos)
mk_repo; set_var .env DATABASE_URL ""
caso_2 ".env con DATABASE_URL=" -- $(buenos)
mk_repo; set_var .env OTRA_CLAVE cambiar-esto
caso_2 ".env con cambiar-esto" -- $(buenos)
# S6-D91: rutas de llaves planas en .env (servidor que actualiza a v0.3 sin tocar .env) -> 2 sin construir.
for k in JWT_PRIVATE_KEY_PATH:/run/apex/keys/jwt_ed25519.pem JWT_PUBLIC_KEY_PATH:/run/apex/keys/jwt_ed25519.pub CRYPTO_LOCAL_KEK_PATH:/run/apex/keys/kek.bin CRYPTO_LOCAL_SIGNING_KEY_PATH:/run/apex/keys/sign-ed25519.key; do
  mk_repo; set_var .env "${k%%:*}" "${k#*:}"
  caso_2 ".env con ${k%%:*} en el layout plano (S6-D91)" -- $(buenos)
  assert_contains "nombra ${k%%:*}" "$OUT" "${k%%:*}"
done
mk_repo; set_var .env JWT_PRIVATE_KEY_PATH /run/apex/keys/jwt/jwt_ed25519.pem; set_var .env CRYPTO_LOCAL_KEK_PATH /run/apex/keys/custody/kek.bin; d -- $(buenos)
assert_eq ".env con rutas del layout nuevo: sale con 0" 0 "$RC"
# S7-D23 (3), H-1: la llave de firma vive en sign/ (v0.4). La única forma buena es .env SIN la línea
# (o con una ruta bajo sign/); vacía o bajo custody/ aborta antes de --migrate-layout y de construir.
mk_repo; set_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH /run/apex/keys/custody/sign-ed25519.key
caso_2 "test_firma_en_custody_aborta_pidiendo_borrar_la_linea" -- $(buenos)
assert_contains "nombra la variable y pide borrar la línea" "$OUT" "CRYPTO_LOCAL_SIGNING_KEY_PATH"
assert_contains "pide borrar la línea" "$OUT" "borre la línea"
assert_lacks "no llega a migrate-layout" "$(cat "$LOGD")" "migrate-layout"
mk_repo; drop_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH; d -- $(buenos)
assert_eq "test_firma_sin_linea_pasa" 0 "$RC"
mk_repo; set_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH ""
caso_2 "test_firma_con_linea_vacia_aborta" -- $(buenos)
assert_contains "la línea vacía pide borrarla" "$OUT" "está vacía"
mk_repo; set_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH /run/apex/keys/sign/sign-ed25519.key; d -- $(buenos)
assert_eq "test_firma_en_sign_pasa" 0 "$RC"
# S7-W0-3b (L-3): `..` y las rutas relativas se rechazan aunque contengan `/sign/`.
mk_repo; set_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH /run/apex/keys/sign/../custody/sign-ed25519.key
caso_2 "test_firma_con_punto_punto_aborta" -- $(buenos)
assert_contains "el punto punto nombra la variable" "$OUT" "CRYPTO_LOCAL_SIGNING_KEY_PATH"
mk_repo; set_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH keys/sign/sign-ed25519.key
caso_2 "test_firma_relativa_aborta" -- $(buenos)
assert_contains "la relativa nombra la variable" "$OUT" "CRYPTO_LOCAL_SIGNING_KEY_PATH"
# La preverificación de v0.3 sobre el mismo .env sin la línea (deploy.sh de la etiqueta, con los falsos).
if git cat-file -e v0.3.0:infra/deploy.sh 2> /dev/null; then
  mk_repo; git show v0.3.0:infra/deploy.sh > "$R/infra/deploy.sh"; drop_var .env CRYPTO_LOCAL_SIGNING_KEY_PATH
  set_var .env JWT_PRIVATE_KEY_PATH /run/apex/keys/jwt/jwt_ed25519.pem; set_var .env CRYPTO_LOCAL_KEK_PATH /run/apex/keys/custody/kek.bin
  d -- $(buenos)
  assert_lacks "test_deploy_v030_acepta_env_sin_linea_de_firma: no rechaza el .env" "$OUT" "CRYPTO_LOCAL_SIGNING_KEY_PATH"
else
  echo "  (sin la etiqueta v0.3.0 en este clon: se omite la preverificación de v0.3)"
fi
mk_repo; set_var .env.ops POSTGRES_PASSWORD cambiar-esto
caso_2 ".env.ops con cambiar-esto" -- $(buenos)
mk_repo; set_var .env.ops APEX_API_DB_PASSWORD cambiar-esto
caso_2 "contrasena de rol con cambiar-esto" -- $(buenos)
mk_repo; set_var .env.ops APEX_API_DB_PASSWORD corta12345
caso_2 "contrasena de rol de 10 caracteres" -- $(buenos)
mk_repo; set_var .env.ops APEX_WORKER_DB_PASSWORD "$(grep '^APEX_API_DB_PASSWORD=' "$R/.env.ops" | cut -d= -f2-)"
caso_2 "dos contrasenas de rol iguales" -- $(buenos)
mk_repo
caso_2 ".env.ops con modo 644" FAKE_STAT_MODE=644 -- $(buenos)
mk_repo
caso_2 ".env.ops de otro propietario" FAKE_STAT_UID=424242 -- $(buenos)
mk_repo
caso_2 ".env.ops rastreado por git" FAKE_GIT_TRACKED=".env.ops" -- $(buenos)
mk_repo
caso_2 ".env rastreado por git" FAKE_GIT_TRACKED=".env" -- $(buenos)
mk_repo
caso_2 "sin --kek-file" -- --ref "$REF" --expect-sha "$SHA"
mk_repo
caso_2 "KEK que no existe" -- --ref "$REF" --expect-sha "$SHA" --kek-file "$R/no-existe.bin"
mk_repo; set_var .env.ops BACKUP_AGE_RECIPIENT ""
caso_2 "sin BACKUP_AGE_RECIPIENT" -- $(buenos)
mk_repo; drop_var .env.ops BACKUP_AGE_RECIPIENT
caso_2 "BACKUP_AGE_RECIPIENT ausente" -- $(buenos)
mk_repo; set_var .env.ops BACKUP_SIGN_PUBKEY ""
caso_2 "sin BACKUP_SIGN_PUBKEY" -- $(buenos)
mk_repo; d FAKE_DOCKER_CONFIG_RC=1 -- $(buenos)
assert_eq "compose config -q falla: sale con 2" 2 "$RC"
assert_eq "compose config -q falla: nada mas de docker" "" "$(docker_ajeno)"
mk_repo; d -- $(buenos)
assert_contains "valida con compose config -q y los dos --env-file" "$(cat "$LOGD")" "--env-file .env --env-file .env.ops -f infra/compose.yml config -q"

echo "-- db detenida y respaldo pre-deploy"
mk_repo; d FAKE_DOCKER_DB_RUNNING=0 -- $(buenos)
assert_eq "db detenida: sale con 2" 2 "$RC"
assert_lacks "db detenida: no hay respaldo" "$(cat "$LOGD")" "run.sh"
assert_lacks "db detenida: no construye" "$(cat "$LOGD")" " build"
mk_repo; d FAKE_DOCKER_BACKUP_RC=1 -- $(buenos)
assert_nonzero "respaldo falla: sale distinto de 0" "$RC"
assert_lacks "respaldo falla: no construye" "$(cat "$LOGD")" " build"
assert_lacks "respaldo falla: no levanta" "$(cat "$LOGD")" " up "
mk_repo; d FAKE_DOCKER_BACKUP_CHECK_RC=1 -- $(buenos)
assert_nonzero "archivos del respaldo incompletos: sale distinto de 0" "$RC"
assert_lacks "archivos incompletos: no construye" "$(cat "$LOGD")" " build"
mk_repo; d -- $(buenos) --i-know-no-backup
assert_eq "--i-know-no-backup: sale con 0" 0 "$RC"
assert_lacks "--i-know-no-backup: no corre run.sh" "$(cat "$LOGD")" "run.sh"
mk_repo; set_var .env.ops BACKUP_AGE_RECIPIENT ""
d -- $(buenos) --i-know-no-backup
assert_eq "--i-know-no-backup no exige BACKUP_AGE_RECIPIENT" 0 "$RC"

echo "-- camino feliz"
mk_repo; d -- $(buenos)
assert_eq "camino feliz: sale con 0" 0 "$RC"
dlog="$(cat "$LOGD")"
assert_contains "respaldo con --prefix pre-deploy" "$dlog" "run --rm backup /opt/backup/run.sh --prefix pre-deploy"
assert_contains "etiqueta prev-<fecha> de apex-api" "$dlog" "apex-api:prev-$NOW"
assert_contains "etiqueta prev-<fecha> de apex-web" "$dlog" "apex-web:prev-$NOW"
assert_contains "etiqueta prev-<fecha> de apex-backup" "$dlog" "apex-backup:prev-$NOW"
assert_contains "construye" "$dlog" " build"
assert_contains "levanta con up -d" "$dlog" " up -d"
assert_contains "imprime la version" "$OUT" "$REF"
estado="$STATE/deploy-$NOW.state.json"
if [ -f "$estado" ]; then _ok "escribe deploy-<fecha>.state.json"; else _fail "escribe deploy-<fecha>.state.json"; fi
cuerpo_estado="$(cat "$estado" 2> /dev/null || true)"
for clave in '"ref"' '"sha"' '"prev_tag"' '"manifest"' '"images"'; do
  assert_contains "state.json lleva $clave" "$cuerpo_estado" "$clave"
done
assert_contains "state.json nombra el manifiesto pre-deploy" "$cuerpo_estado" "pre-deploy-20261103-120000"
assert_contains "state.json nombra prev-<fecha>" "$cuerpo_estado" "prev-$NOW"
assert_eq "state.json sin secretos" 0 "$(printf '%s' "$cuerpo_estado" | grep -cE 'PASSWORD|SECRET|AGE-SECRET' || true)"
assert_contains "sondea el /health del puerto de .env.ops" "$(cat "$R/curl.log" 2> /dev/null || true)" "127.0.0.1:8480/api/v1/health"
assert_lacks "nunca down -v" "$dlog" "down -v"
assert_lacks "nunca volume rm" "$dlog" "volume rm"
assert_lacks "nunca pull" "$dlog" " pull"
assert_lacks "nunca push" "$dlog" "push"

echo "-- fallo de salud"
mk_repo
d FAKE_CURL_BODY='{"status":"degraded","db":"ok","migrations":"mismatch"}' -- $(buenos)
assert_eq "salud en mismatch: sale con 1" 1 "$RC"
rb="$STATE/rollback-$NOW.txt"
if [ -f "$rb" ]; then _ok "escribe rollback-<fecha>.txt"; else _fail "escribe rollback-<fecha>.txt"; fi
cuerpo_rb="$(cat "$rb" 2> /dev/null || true)"
assert_contains "rollback nombra apex-api:prev-<fecha>" "$cuerpo_rb" "apex-api:prev-$NOW"
assert_contains "rollback nombra apex-web:prev-<fecha>" "$cuerpo_rb" "apex-web:prev-$NOW"
assert_contains "rollback nombra apex-backup:prev-<fecha>" "$cuerpo_rb" "apex-backup:prev-$NOW"
assert_contains "rollback nombra el manifiesto pre-deploy" "$cuerpo_rb" "pre-deploy-20261103-120000.json"
assert_contains "rollback dice que no restaura la base" "$cuerpo_rb" "este script no restaura la base"
# S10-K3 (S10-D51): la línea fija sobre la envoltura ML-KEM, sin preguntar a la base.
assert_contains "rollback avisa de las filas ML-KEM-768" "$cuerpo_rb" "rewrap-keys --status"
assert_contains "rollback exige una imagen v1.0 o posterior" "$cuerpo_rb" "toda imagen a la que se vuelva debe ser v1.0 o posterior"
assert_eq "rollback sin PASSWORD/SECRET/AGE-SECRET" 0 "$(printf '%s' "$cuerpo_rb" | grep -cE 'PASSWORD|SECRET|AGE-SECRET' || true)"
assert_contains "imprime el log del api al fallar" "$OUT" "linea de log falsa"
assert_contains "pide 100 lineas del log" "$(cat "$LOGD")" "--tail 100"
mk_repo
d FAKE_CURL_RC=7 FAKE_CURL_BODY="" -- $(buenos)
assert_eq "api que no responde: sale con 1" 1 "$RC"
if [ -f "$STATE/rollback-$NOW.txt" ]; then _ok "api que no responde: escribe rollback"; else _fail "api que no responde: escribe rollback"; fi
mk_repo
d FAKE_CURL_BODY='{"status":"degraded","db":"unknown","migrations":"ok"}' -- $(buenos)
assert_eq "db no ok: sale con 1" 1 "$RC"
mk_repo
d FAKE_DOCKER_UP_RC=1 -- $(buenos)
assert_nonzero "up -d falla: sale distinto de 0" "$RC"

echo "-- S5-W0-2 · sellado de OpenBao (S5-D15): el 503 con db y migrations ok es un despliegue correcto"
# Contrato que fija este bloque (lo implementa el Verde, W0-2.4): el sondeo usa curl -sS SIN -f (el
# curl falso sale con 22 y sin cuerpo si recibe -f ante un HTTP >= 400, como el real), lee el cuerpo
# del 503 y, si trae "crypto":"sealed" con db y migrations en ok, imprime el mensaje y sale con 0.
SELLADO='{"status":"degraded","db":"ok","migrations":"ok","crypto":"sealed","version":"v0.1.0"}'
MSG_SELLADO="api en estado sellado: desellar OpenBao (docs/operacion/openbao.md)"
mk_repo; d FAKE_CURL_HTTP=503 FAKE_CURL_BODY="$SELLADO" -- $(buenos)
assert_eq "503 con crypto sealed, db ok y migrations ok: sale con 0" 0 "$RC"
assert_contains "503 sellado: imprime el aviso de desellado" "$OUT" "$MSG_SELLADO"
if [ -f "$STATE/rollback-$NOW.txt" ]; then _fail "503 sellado: no escribe rollback"; else _ok "503 sellado: no escribe rollback"; fi
mk_repo; d FAKE_CURL_BODY="$SELLADO" -- $(buenos)
assert_eq "200 con crypto sealed: sale con 0" 0 "$RC"
assert_contains "200 sellado: imprime el aviso de desellado" "$OUT" "$MSG_SELLADO"
mk_repo; d FAKE_CURL_HTTP=503 FAKE_CURL_BODY='{"status":"degraded","db":"unknown","migrations":"ok","crypto":"sealed"}' -- $(buenos)
assert_eq "503 sellado pero con db no ok: sale con 1" 1 "$RC"
mk_repo; d FAKE_CURL_HTTP=503 FAKE_CURL_BODY='{"status":"degraded","db":"ok","migrations":"mismatch","crypto":"sealed"}' -- $(buenos)
assert_eq "503 sellado pero con migrations en mismatch: sale con 1" 1 "$RC"
mk_repo; d -- $(buenos)
assert_lacks "crypto ok: sin aviso de sellado" "$OUT" "estado sellado"

echo "-- S5-W0-2 · compose.openbao.yml y kek.bin (S5-D74)"
mk_repo; set_var .env CRYPTO_PROVIDER openbao
caso_2 "CRYPTO_PROVIDER=openbao sin infra/compose.openbao.yml" -- $(buenos)
assert_contains "sin overlay: el mensaje nombra compose.openbao.yml" "$OUT" "compose.openbao.yml"
mk_repo; set_var .env CRYPTO_PROVIDER openbao; : > "$R/infra/compose.openbao.yml"
d -- $(buenos)
assert_eq "CRYPTO_PROVIDER=openbao con el overlay presente: sale con 0" 0 "$RC"
assert_contains "con openbao el up -d lleva -f infra/compose.openbao.yml" "$(grep ' up -d' "$LOGD" || true)" "-f infra/compose.openbao.yml"
assert_contains "con openbao el config -q valida el overlay" "$(grep ' config -q' "$LOGD" || true)" "-f infra/compose.openbao.yml"
assert_contains "con openbao el reporte final nombra openbao" "$OUT" "openbao"
mk_repo; : > "$R/infra/compose.openbao.yml"
d -- $(buenos)
assert_eq "CRYPTO_PROVIDER ausente (local) con overlay presente: sale con 0" 0 "$RC"
assert_lacks "con local no se aplica el overlay" "$(cat "$LOGD")" "compose.openbao.yml"
mk_repo; set_var .env CRYPTO_PROVIDER openbao; : > "$R/infra/compose.openbao.yml"
d FAKE_DOCKER_KEK_PRESENT=1 -- $(buenos)
assert_eq "kek.bin presente en keys con openbao: el despliegue sigue (0)" 0 "$RC"
assert_contains "kek.bin presente: avisa" "$OUT" "aviso: kek.bin sigue en el volumen keys"
assert_contains "kek.bin: se consulta con docker compose run|exec sobre keys/kek.bin" "$(cat "$LOGD")" "keys/kek.bin"
mk_repo; set_var .env CRYPTO_PROVIDER openbao; : > "$R/infra/compose.openbao.yml"
d FAKE_DOCKER_KEK_PRESENT=0 -- $(buenos)
assert_lacks "kek.bin ausente: sin aviso" "$OUT" "aviso: kek.bin sigue en el volumen keys"
mk_repo; d FAKE_DOCKER_KEK_PRESENT=1 -- $(buenos)
assert_lacks "con CRYPTO_PROVIDER=local no se avisa de kek.bin" "$OUT" "aviso: kek.bin sigue en el volumen keys"

echo "-- S5-W0-2 · rol de MIGRATE_DB_USER antes de migrate (S5-D96)"
mk_repo; d FAKE_DOCKER_ROLE_EXISTS=0 -- $(buenos)
assert_eq "rol de MIGRATE_DB_USER inexistente: sale con 2" 2 "$RC"
assert_contains "rol inexistente: dice cuál y cómo arreglarlo" "$OUT" 'el rol apex_owner no existe: corra `dbsetup` o fije MIGRATE_DB_USER'
assert_lacks "rol inexistente: no construye" "$(cat "$LOGD")" " build"
assert_lacks "rol inexistente: no levanta" "$(cat "$LOGD")" " up "
assert_lacks "rol inexistente: no etiqueta imagenes prev-" "$(cat "$LOGD")" "prev-"
mk_repo; d -- $(buenos)
assert_eq "rol de MIGRATE_DB_USER existente: sale con 0" 0 "$RC"
assert_contains "consulta el rol con psql en el contenedor db (como propietario)" "$(grep 'psql' "$LOGD" || true)" "apex_owner"
assert_contains "la consulta del rol usa exec/run sobre db" "$(grep 'psql' "$LOGD" || true)" " db "
mk_repo; drop_var .env.ops MIGRATE_DB_USER
caso_2 "MIGRATE_DB_USER ausente en .env.ops (sin valor por defecto)" -- $(buenos)
assert_contains "MIGRATE_DB_USER ausente: el mensaje la nombra" "$OUT" "MIGRATE_DB_USER"
mk_repo; set_var .env.ops MIGRATE_DB_USER ""
caso_2 "MIGRATE_DB_USER vacía en .env.ops" -- $(buenos)

echo "-- S5-W0-4 · APEX_OWNER_DB_PASSWORD en pila nueva (MIGRATE_DB_USER=apex_owner; S5-D6, D89)"
mk_repo; drop_var .env.ops APEX_OWNER_DB_PASSWORD
caso_2 "pila nueva sin APEX_OWNER_DB_PASSWORD en .env.ops" -- $(buenos)
assert_contains "sin APEX_OWNER_DB_PASSWORD: el mensaje la nombra" "$OUT" "APEX_OWNER_DB_PASSWORD"
mk_repo; set_var .env.ops APEX_OWNER_DB_PASSWORD ""
caso_2 "pila nueva con APEX_OWNER_DB_PASSWORD vacia" -- $(buenos)
mk_repo; set_var .env.ops APEX_OWNER_DB_PASSWORD cambiar-esto
caso_2 "pila nueva con APEX_OWNER_DB_PASSWORD = cambiar-esto" -- $(buenos)
mk_repo; set_var .env.ops APEX_OWNER_DB_PASSWORD corta
caso_2 "pila nueva con APEX_OWNER_DB_PASSWORD de menos de 24 caracteres" -- $(buenos)
mk_repo; set_var .env.ops APEX_OWNER_DB_PASSWORD "$(grep '^APEX_API_DB_PASSWORD=' "$R/.env.ops" | cut -d= -f2-)"
caso_2 "pila nueva con APEX_OWNER_DB_PASSWORD igual a la de apex_api" -- $(buenos)
assert_lacks "contrasena del propietario repetida: no la imprime" "$OUT" "prueba-rol-api-1111111111111111"
mk_repo; drop_var .env.ops APEX_OWNER_DB_PASSWORD; set_var .env.ops MIGRATE_DB_USER apex
caso_2 "servidor existente (MIGRATE_DB_USER=apex) sin MIGRATE_DB_PASSWORD: falla cerrado" -- $(buenos)
assert_contains "sin MIGRATE_DB_PASSWORD: el mensaje la nombra" "$OUT" "MIGRATE_DB_PASSWORD"
mk_repo; drop_var .env.ops APEX_OWNER_DB_PASSWORD; set_var .env.ops MIGRATE_DB_USER apex; set_var .env.ops MIGRATE_DB_PASSWORD prueba-propietario-0000000000000000
d -- $(buenos)
assert_eq "servidor existente con MIGRATE_DB_PASSWORD: no exige APEX_OWNER_DB_PASSWORD" 0 "$RC"
mk_repo; set_var .env.ops TOOLS_DB_USER apex
caso_2 "TOOLS_DB_USER=apex sin TOOLS_DB_PASSWORD: falla cerrado" -- $(buenos)
assert_contains "sin TOOLS_DB_PASSWORD: el mensaje la nombra" "$OUT" "TOOLS_DB_PASSWORD"
mk_repo; d -- $(buenos)
assert_eq "pila nueva con APEX_OWNER_DB_PASSWORD valida: sale con 0" 0 "$RC"

echo "-- S5-W0-2 · el curl falso entiende -o y -w (sondeo de deploy.sh, decisión 8)"
CF="$FAKEBIN/curl"
sal="$(FAKE_CURL_HTTP=503 FAKE_CURL_BODY='{"db":"ok"}' "$CF" -sS -o "$TMP_ROOT/cuerpo.txt" -w '%{http_code}' --max-time 5 http://x/y)"
assert_eq "curl falso -o -w: stdout es solo el código HTTP" "503" "$sal"
assert_eq "curl falso -o: el cuerpo va al archivo" '{"db":"ok"}' "$(cat "$TMP_ROOT/cuerpo.txt")"
sal="$(FAKE_CURL_BODY='{"db":"ok"}' "$CF" -sS http://x/y)"
assert_eq "curl falso sin -o ni -w: el cuerpo va a stdout" '{"db":"ok"}' "$sal"
rc=0; "$CF" -fsS -o "$TMP_ROOT/c2.txt" -w '%{http_code}' http://x/y > /dev/null 2>&1 || rc=$?
assert_eq "curl falso: con -f y HTTP 200 sale con 0" 0 "$rc"
rc=0; FAKE_CURL_HTTP=503 "$CF" -fsS -o "$TMP_ROOT/c3.txt" http://x/y > /dev/null 2>&1 || rc=$?
assert_eq "curl falso: con -f y HTTP 503 sale con 22" 22 "$rc"
rc=0; FAKE_CURL_RC=7 "$CF" -sS -o "$TMP_ROOT/c4.txt" -w '%{http_code}' http://x/y > /dev/null 2>&1 || rc=$?
assert_eq "curl falso: FAKE_CURL_RC=7 sale con 7" 7 "$rc"

echo "-- S5-W0-2 · L2: el archivo temporal del sondeo no queda (trap en EXIT)"
if grep -q "trap 'rm -f \"\${PROBE_TMP:-}\"' EXIT" "$SRC_DEPLOY"; then _ok "deploy.sh borra el temporal del sondeo con trap EXIT"; else _fail "deploy.sh sin trap EXIT para el temporal del sondeo"; fi
mk_repo; mkdir -p "$R/tmpdir"
d TMPDIR="$R/tmpdir" -- $(buenos)
assert_eq "sondeo sano con TMPDIR propio: sale con 0" 0 "$RC"
assert_eq "sondeo sano: no queda ningún temporal" 0 "$(find "$R/tmpdir" -type f | wc -l | tr -d ' ')"
mk_repo; mkdir -p "$R/tmpdir"
d TMPDIR="$R/tmpdir" FAKE_CURL_BODY='{"status":"degraded","db":"unknown","migrations":"ok"}' -- $(buenos)
assert_eq "sondeo fallido con TMPDIR propio: sale con 1" 1 "$RC"
assert_eq "sondeo fallido: no queda ningún temporal" 0 "$(find "$R/tmpdir" -type f | wc -l | tr -d ' ')"

echo "-- DEPLOY_SKIP_BUILD"
mk_repo; d DEPLOY_SKIP_BUILD=1 FAKE_DOCKER_REVISION=otra-etiqueta -- $(buenos)
assert_eq "SKIP_BUILD con etiqueta OCI distinta: sale con 2" 2 "$RC"
assert_lacks "SKIP_BUILD distinta: no levanta" "$(cat "$LOGD")" " up "
mk_repo; d DEPLOY_SKIP_BUILD=1 FAKE_DOCKER_REVISION="$REF" -- $(buenos)
assert_eq "SKIP_BUILD con etiqueta OCI igual: sale con 0" 0 "$RC"
assert_lacks "SKIP_BUILD igual: no construye" "$(cat "$LOGD")" " build"
assert_contains "SKIP_BUILD lee org.opencontainers.image.revision" "$(cat "$LOGD")" "org.opencontainers.image.revision"

echo "-- Rojo S6-W0-2 (S6-D78, E4): versiones mínimas Docker Engine 26 / API 1.45 y Compose 2.26"
# El chequeo va al principio, antes del checkout y de cualquier otro uso de docker: solo se admiten
# las dos consultas de versión (`docker version --format '{{.Server.APIVersion}}'` y
# `docker compose version --short`). La comparación es numérica por componentes (1.9 < 1.45,
# 2.100 > 2.26). Con una versión ilegible también sale con 2.
docker_salvo_version() { grep -Ev '(^|[[:space:]])version([[:space:]]|$)' "$LOGD" || true; }
version_baja() { # <descripcion> <VAR=valor> <texto esperado en el mensaje>
  mk_repo; d "$2" -- $(buenos)
  assert_eq "$1: sale con 2" 2 "$RC"
  assert_contains "$1: dice el mínimo" "$OUT" "Docker Engine 26 / API 1.45 y Compose 2.26 o superiores"
  assert_contains "$1: dice lo que tiene" "$OUT" "$3"
  assert_eq "$1: ningún docker salvo las consultas de versión" "" "$(docker_salvo_version)"
  assert_lacks "$1: no hubo checkout" "$(cat "$LOGG")" "checkout"
}
version_baja "API 1.44" FAKE_DOCKER_API_VERSION=1.44 "1.44"
version_baja "API 1.9 (1.9 < 1.45, no es una comparación de texto)" FAKE_DOCKER_API_VERSION=1.9 "1.9"
version_baja "Compose 2.25.9" FAKE_DOCKER_COMPOSE_VERSION=2.25.9 "2.25.9"
version_baja "Compose 1.29.2" FAKE_DOCKER_COMPOSE_VERSION=1.29.2 "1.29.2"
version_baja "versión de API ilegible" FAKE_DOCKER_API_VERSION=ilegible "ilegible"
version_baja "versión de Compose ilegible" FAKE_DOCKER_COMPOSE_VERSION=ilegible "ilegible"
for par in "FAKE_DOCKER_API_VERSION=1.45" "FAKE_DOCKER_API_VERSION=1.56" "FAKE_DOCKER_API_VERSION=1.100" \
  "FAKE_DOCKER_COMPOSE_VERSION=2.26.0" "FAKE_DOCKER_COMPOSE_VERSION=2.100.0" "FAKE_DOCKER_COMPOSE_VERSION=5.6.1"; do
  mk_repo; d "$par" -- $(buenos)
  assert_eq "$par: sigue (0)" 0 "$RC"
  assert_contains "$par: consulta la versión de la API" "$(cat "$LOGD")" "version --format"
  assert_contains "$par: consulta la versión de Compose" "$(cat "$LOGD")" "compose version --short"
done
mk_repo; d FAKE_DOCKER_API_VERSION=1.44 FAKE_GIT_VERIFY_RC=1 -- $(sin_firma_ok)
assert_eq "versión baja y sin firma: la versión se comprueba antes de git (sale con 2)" 2 "$RC"
assert_contains "versión baja y sin firma: el mensaje es el de las versiones" "$OUT" "Docker Engine 26 / API 1.45"

echo "-- Rojo S6-W0-2 (S6-D58, E3): init-keys --migrate-layout antes de up -d"
# La herramienta corre después de construir (la imagen vieja no conoce la bandera) y antes de
# `up -d`; es idempotente, así que una segunda corrida del despliegue solo dice «nada que migrar».
linea_de() { grep -n -- "$1" "$LOGD" | head -1 | cut -d: -f1 || true; }
mk_repo; d FAKE_DOCKER_LAYOUT=plano -- $(buenos)
assert_eq "volumen plano: migra y sigue (0)" 0 "$RC"
assert_eq "volumen plano: una sola corrida de init-keys --migrate-layout" 1 "$(grep -c 'init-keys --migrate-layout' "$LOGD" || true)"
mig="$(grep 'init-keys --migrate-layout' "$LOGD" | head -1 || true)"
assert_contains "volumen plano: la corre en el servicio tools" "$mig" "tools init-keys --migrate-layout"
assert_contains "volumen plano: con run --rm" "$mig" "run --rm"
assert_contains "volumen plano: con --no-deps (sin arrancar db ni api)" "$mig" "--no-deps"
l_build="$(linea_de ' build')"; l_mig="$(linea_de 'init-keys --migrate-layout')"; l_up="$(linea_de ' up -d')"
if [ -n "$l_build" ] && [ -n "$l_mig" ] && [ -n "$l_up" ] && [ "$l_build" -lt "$l_mig" ] && [ "$l_mig" -lt "$l_up" ]; then _ok "volumen plano: el orden es build, migrate-layout, up -d"; else _fail "volumen plano: orden build($l_build) < migrate-layout($l_mig) < up -d($l_up)"; fi
mk_repo; d FAKE_DOCKER_LAYOUT=nuevo -- $(buenos)
assert_eq "layout nuevo: sigue (0)" 0 "$RC"
assert_contains "layout nuevo: muestra «nada que migrar»" "$OUT" "nada que migrar"
assert_contains "layout nuevo: igual corre la herramienta (idempotente)" "$(cat "$LOGD")" "init-keys --migrate-layout"
mk_repo; d DEPLOY_SKIP_BUILD=1 FAKE_DOCKER_REVISION="$REF" -- $(buenos)
assert_contains "con DEPLOY_SKIP_BUILD=1 también migra el layout" "$(cat "$LOGD")" "init-keys --migrate-layout"
mk_repo; : > "$R/infra/compose.openbao.yml"; set_var .env CRYPTO_PROVIDER openbao; d -- $(buenos)
assert_contains "con CRYPTO_PROVIDER=openbao también migra el layout (la llave JWT vive en jwt/)" "$(cat "$LOGD")" "init-keys --migrate-layout"

for caso in "FAKE_DOCKER_LAYOUT=mixto" "FAKE_DOCKER_LAYOUT_RC=1"; do
  mk_repo; d "$caso" -- $(buenos)
  assert_eq "$caso: aborta con 2" 2 "$RC"
  assert_lacks "$caso: no hubo up" "$(cat "$LOGD")" " up -d"
  if grep -Eiq 'volumen[[:space:]`"]*(apex_)?keys' <<< "$OUT"; then _ok "$caso: nombra el volumen keys"; else _fail "$caso: el mensaje no nombra el volumen keys"; fi
  assert_contains "$caso: apunta a la guía de migración" "$OUT" "--migrate-layout"
  assert_eq "$caso: no se leyó el entorno del api (no se llegó al sondeo)" "" "$(grep '/proc/1/environ' "$LOGD" || true)"
done

echo "-- Rojo S6-W0-2: estático de deploy.sh y prod-smoke.sh"
assert_contains "deploy.sh invoca init-keys --migrate-layout" "$(cat "$SRC_DEPLOY")" "init-keys --migrate-layout"
assert_contains "deploy.sh consulta la versión de la API (D78)" "$(cat "$SRC_DEPLOY")" "Server.APIVersion"
assert_contains "deploy.sh consulta la versión de Compose (D78)" "$(cat "$SRC_DEPLOY")" "compose version --short"
smk_s6="$(cat "$ROOT/scripts/ci/prod-smoke.sh")"
assert_contains "prod-smoke.sh imprime la versión de Docker Engine" "$smk_s6" "Server.APIVersion"
assert_contains "prod-smoke.sh imprime la versión de Compose" "$smk_s6" "compose version --short"
assert_contains "prod-smoke.sh comprueba el layout custody del volumen keys" "$smk_s6" "/run/apex/keys/custody"
assert_contains "prod-smoke.sh comprueba el layout jwt del volumen keys" "$smk_s6" "/run/apex/keys/jwt"
assert_contains "prod-smoke.sh prueba la migración desde un volumen plano" "$smk_s6" "migrate-layout"
# S9-V3: el humo del módulo athletes cuelga de prod-smoke y de los roles de base.
assert_contains "prod-smoke.sh llama a athletes-smoke.sh (S9-V3)" "$smk_s6" "scripts/ci/athletes-smoke.sh"
ath_smk="$(cat "$ROOT/scripts/ci/athletes-smoke.sh")"
assert_contains "athletes-smoke.sh comprueba la llave athlete.metric" "$ath_smk" "athlete.metric"
assert_contains "athletes-smoke.sh comprueba consent_required" "$ath_smk" "consent_required"
assert_contains "athletes-smoke.sh rota la llave con rotate-key" "$ath_smk" "rotate-key athlete.metric"
assert_contains "test_db_roles.sh cubre athletes.body_metrics" "$(cat "$ROOT/scripts/ci/test_db_roles.sh")" "athletes.body_metrics"

echo "-- estatico de infra/deploy.sh"
fuente="$(cat "$SRC_DEPLOY")"
assert_contains "set -euo pipefail" "$fuente" "set -euo pipefail"
no_contiene() { # <descripcion> <regex ERE>; revisa TODO el archivo, comentarios incluidos
  if grep -nE -- "$2" "$SRC_DEPLOY" > /dev/null; then _fail "deploy.sh contiene $1"; else _ok "deploy.sh sin $1"; fi
}
no_contiene "down -v" 'down[[:space:]]+(-v|--volumes)'
no_contiene "volume rm" 'volume[[:space:]]+rm'
no_contiene "set -x" '(^|[[:space:];])set -[a-z]*x'
no_contiene "push" '(^|[^[:alnum:]_])push([^[:alnum:]_]|$)'
no_contiene "--force" '--force([[:space:]=]|$)'
no_contiene "pull" '(^|[^[:alnum:]_])pull([^[:alnum:]_]|$)'
no_contiene "IMAGE_TAG" 'IMAGE_TAG'
no_contiene "jq" '(^|[^[:alnum:]_])jq([^[:alnum:]_]|$)'

echo "-- prod-smoke.sh y release.yml: sin llaves age fuera de ::add-mask::"
for f in scripts/ci/prod-smoke.sh .github/workflows/release.yml; do
  if [ ! -f "$ROOT/$f" ]; then _fail "existe $f"; continue; fi
  malas="$(grep -n 'AGE-SECRET-KEY-' "$ROOT/$f" | grep -v '::add-mask::' || true)"
  if [ -z "$malas" ]; then _ok "$f sin AGE-SECRET-KEY- fuera de ::add-mask::"; else _fail "$f: $malas"; fi
done


echo "-- prod-smoke.sh: pila nueva con apex_owner (S5-D145, reemplaza S5-D120)"
smk_ps="$(cat "$ROOT/scripts/ci/prod-smoke.sh")"
assert_lacks "prod-smoke.sh ya no fija MIGRATE_DB_USER al propietario" "$smk_ps" 'fijar .env.ops MIGRATE_DB_USER apex'
assert_contains "prod-smoke.sh genera APEX_OWNER_DB_PASSWORD aleatoria" "$smk_ps" 'APEX_BACKUP_DB_PASSWORD APEX_OWNER_DB_PASSWORD; do'

echo "-- release.yml: permisos y forma (S4B-D44, D67, D81)"
RY="$ROOT/.github/workflows/release.yml"
ry="$(cat "$RY")"
assert_contains "release.yml: dispara con etiquetas v*.*.*" "$ry" 'tags: ["v*.*.*"]'
assert_contains "release.yml: permissions contents: read global" "$ry" "contents: read"
n_write="$(grep -c 'contents: write' "$RY" || true)"
assert_eq "release.yml: contents: write exactamente una vez" 1 "$n_write"
dentro_draft="$(awk '/^  draft:/{d=1} d && /contents: write/{print "si"; exit}' "$RY")"
assert_eq "release.yml: contents: write solo dentro del job draft" si "$dentro_draft"
assert_contains "release.yml: job verify" "$ry" "  verify:"
assert_contains "release.yml: job draft necesita verify" "$ry" "needs: verify"
assert_contains "release.yml: corre check-release-version.sh" "$ry" "check-release-version.sh"
assert_contains "release.yml: corre prod-smoke.sh" "$ry" "prod-smoke.sh"
# L8: la etiqueta entra por `env: TAG:` y se usa como "$TAG"; ninguna linea de `run:` interpola ${{ }}.
assert_contains "release.yml: GIT_SHA es la etiqueta (via \$TAG)" "$ry" 'GIT_SHA="$TAG"'
interpoladas="$(grep -n 'github.ref_name' "$RY" | grep -vE '^[0-9]+:[[:space:]]*(TAG: \$\{\{ github.ref_name \}\}|group:|#)' || true)"
assert_eq "release.yml: github.ref_name solo aparece en env TAG, group o comentarios" "" "$interpoladas"
assert_contains "release.yml: mascara de secretos" "$ry" "::add-mask::"
assert_lacks "release.yml: no publica imagenes (docker push)" "$ry" "docker push"
assert_lacks "release.yml: sin packages: write" "$ry" "packages: write"
assert_lacks "release.yml: no crea la etiqueta (git tag)" "$ry" "git tag"
assert_lacks "release.yml: sin git push" "$ry" "git push"

echo "-- L3: SMOKE_DIR y E2E_ENV_DIR solo bajo docs/scratch/, sin .. (salen con 2 antes de usar docker)"
SMOKE="$ROOT/scripts/ci/prod-smoke.sh"
E2E="$ROOT/infra/tests/deploy_e2e.sh"
for malo in "$ROOT/../fuera" "$ROOT/docs/scratch/../../fuera" "$ROOT/docs" "$ROOT"; do
  rc=0; salida="$(SMOKE_DIR="$malo" bash "$SMOKE" 2>&1)" || rc=$?
  assert_eq "prod-smoke con SMOKE_DIR=$malo: sale con 2" 2 "$rc"
  assert_contains "prod-smoke con SMOKE_DIR=$malo: dice por que" "$salida" "SMOKE_DIR"
  rc=0; salida="$(E2E_ENV_DIR="$malo" E2E_KEK_FILE="$ROOT/LICENSE" bash "$E2E" 2>&1)" || rc=$?
  assert_eq "deploy_e2e con E2E_ENV_DIR=$malo: sale con 2" 2 "$rc"
  assert_contains "deploy_e2e con E2E_ENV_DIR=$malo: dice por que" "$salida" "E2E_ENV_DIR"
done

echo "-- L9: deploy.sh escribe el estado y el rollback con umask 077"
n_umask="$(grep -c 'umask 077' "$SRC_DEPLOY" || true)"
if [ "$n_umask" -ge 3 ]; then _ok "deploy.sh usa umask 077 al crear carpeta, estado y rollback ($n_umask)"; else _fail "deploy.sh: umask 077 aparece $n_umask veces (se esperaban >= 3)"; fi


echo "-- Rojo S6-W0-4 (S6-D63, D64, D82; E11): perfil tls en DEPLOY_COMPOSE_EXTRA"
# Contrato (lo implementa el Verde, paso 29): DEPLOY_COMPOSE_EXTRA admite, además de infra/compose.verify.yml,
# `-f infra/compose.tls.yml` y `--profile tls` (la forma de tls.md). Con el perfil tls `web` ya no publica
# WEB_PORT: la sonda de /health es `docker compose ... exec -T web wget -qO- http://127.0.0.1/api/v1/health`
# (no curl al puerto del anfitrión), se consulta el estado de `caddy` con `compose ... ps` y el aviso final
# dice si `caddy` quedó healthy ("caddy no quedó healthy" si no). Las variables prohibidas de web suman
# APEX_TLS_*; las de caddy son todo salvo sus cinco (APEX_DOMAIN, APEX_TLS_ISSUER, APEX_ACME_EMAIL,
# APEX_ACME_CA, APEX_HSTS_MAX_AGE); solo NOMBRES, nunca valores.
TLS_EXTRA="-f infra/compose.tls.yml --profile tls"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "perfil tls: sale con 0" 0 "$RC"
assert_contains "perfil tls: config -q apila compose.tls.yml" "$(grep ' config -q' "$LOGD" || true)" "-f infra/compose.tls.yml"
assert_contains "perfil tls: config -q lleva --profile tls" "$(grep ' config -q' "$LOGD" || true)" "--profile tls"
assert_contains "perfil tls: up -d apila compose.tls.yml" "$(grep ' up -d' "$LOGD" || true)" "-f infra/compose.tls.yml"
assert_contains "perfil tls: up -d lleva --profile tls" "$(grep ' up -d' "$LOGD" || true)" "--profile tls"
assert_contains "perfil tls: la sonda es exec web wget a /api/v1/health" "$(cat "$LOGD")" "web wget -qO- http://127.0.0.1/api/v1/health"
assert_lacks "perfil tls: la sonda no usa curl al puerto del anfitrión" "$(cat "$R/curl.log" 2> /dev/null || true)" "127.0.0.1:8480"
assert_contains "perfil tls: consulta el estado de caddy con ps" "$(grep -E ' ps .*caddy' "$LOGD" || true)" "caddy"
if grep -Eiq 'caddy.*healthy' <<< "$OUT" && ! grep -Fq "caddy no quedó healthy" <<< "$OUT"; then _ok "perfil tls: el aviso final dice que caddy quedó healthy"; else _fail "perfil tls: el aviso final no dice que caddy quedó healthy"; fi
mk_repo; d -- $(buenos)
assert_lacks "sin perfil tls: la sonda sigue siendo curl al puerto publicado" "$(cat "$LOGD")" "web wget"
assert_contains "sin perfil tls: curl al puerto de .env.ops" "$(cat "$R/curl.log" 2> /dev/null || true)" "127.0.0.1:8480/api/v1/health"
assert_eq "sin perfil tls: no consulta a caddy" "" "$(grep -E ' ps .*caddy' "$LOGD" || true)"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" FAKE_DOCKER_CADDY_HEALTH=unhealthy -- $(buenos)
assert_contains "perfil tls con caddy unhealthy: lo dice (caddy no quedó healthy)" "$OUT" "caddy no quedó healthy"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" FAKE_CURL_BODY='{"status":"degraded","db":"ok","migrations":"mismatch"}' -- $(buenos)
assert_eq "perfil tls con salud en mismatch (por wget): sale con 1" 1 "$RC"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=--profile otro" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA con otro perfil: 2" 2 "$RC"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=-f infra/compose.otro.yml --profile tls" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA con otro overlay junto al perfil tls: 2" 2 "$RC"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=-f infra/compose.tls.yml --profile tls;touch x" -- $(buenos)
assert_eq "DEPLOY_COMPOSE_EXTRA con inyección: 2" 2 "$RC"
assert_eq "DEPLOY_COMPOSE_EXTRA con inyección: no se ejecutó nada" "" "$(docker_sin_version)"
mk_repo; d FAKE_DOCKER_WEB_ENV="APEX_TLS_ISSUER=emisor-secreto-web-123" -- $(buenos)
assert_eq "web con APEX_TLS_ISSUER: sale con 1" 1 "$RC"
assert_contains "nombra APEX_TLS_ISSUER" "$OUT" "APEX_TLS_ISSUER"
assert_lacks "no imprime el valor" "$OUT" "emisor-secreto-web-123"
mk_repo; d FAKE_DOCKER_WEB_ENV="APEX_TLS_FUTURA=x" -- $(buenos)
assert_eq "web con cualquier APEX_TLS_*: sale con 1" 1 "$RC"
mk_repo; d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" FAKE_DOCKER_CADDY_ENV="APEX_DOMAIN=apex.ejemplo.test APEX_TLS_ISSUER=internal APEX_ACME_EMAIL= APEX_ACME_CA= APEX_HSTS_MAX_AGE=300" -- $(buenos)
assert_eq "caddy con solo sus cinco variables: sale con 0" 0 "$RC"
assert_contains "deploy.sh lee /proc/1/environ de caddy" "$(cat "$LOGD")" "exec -T caddy"
for v in POSTGRES_PASSWORD APEX_API_DB_PASSWORD DATABASE_URL S3_SECRET_ACCESS_KEY OPENBAO_TOKEN_FILE SMTP_PASSWORD TELEGRAM_BOT_TOKEN BACKUP_SIGN_PUBKEY RCLONE_CONFIG_APEX_SECRET_ACCESS_KEY JWT_PRIVATE_KEY_PATH CRYPTO_PROVIDER; do
  mk_repo; d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" FAKE_DOCKER_CADDY_ENV="APEX_DOMAIN=apex.ejemplo.test $v=valor-secreto-caddy-123" -- $(buenos)
  assert_eq "caddy con $v: sale con 1" 1 "$RC"
  assert_contains "caddy con $v: nombra la variable" "$OUT" "$v"
  assert_lacks "caddy con $v: no imprime el valor" "$OUT" "valor-secreto-caddy-123"
done
mk_repo; d FAKE_DOCKER_CADDY_ENV="POSTGRES_PASSWORD=valor-secreto-caddy-123" -- $(buenos)
assert_eq "sin perfil tls no se inspecciona a caddy (no existe): 0" 0 "$RC"

echo "-- S6-D96: APEX_DOMAIN con puerto y TLS_PORT deben coincidir"
mk_repo; set_var .env APEX_DOMAIN apex.localhost:8443; set_var .env.ops TLS_PORT 8443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_DOMAIN con puerto 8443 y TLS_PORT=8443: sale con 0" 0 "$RC"
mk_repo; set_var .env APEX_DOMAIN apex.localhost:8443; set_var .env.ops TLS_PORT 443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_DOMAIN con puerto 8443 y TLS_PORT=443: sale con 2" 2 "$RC"
assert_contains "el mensaje nombra TLS_PORT" "$OUT" "TLS_PORT"
mk_repo; set_var .env APEX_DOMAIN apex.ejemplo.test; set_var .env.ops APEX_TLS_ISSUER admin@ejemplo.test; set_var .env.ops TLS_PORT 443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_DOMAIN sin puerto con correo ACME y TLS_PORT=443: sale con 0" 0 "$RC"
# Revisión de seguridad de W0-4: sin puerto en APEX_DOMAIN, TLS_PORT debe ser 443 (Caddy escucha el 443 dentro).
mk_repo; set_var .env APEX_DOMAIN apex.ejemplo.test; set_var .env.ops APEX_TLS_ISSUER admin@ejemplo.test; set_var .env.ops TLS_PORT 8443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_DOMAIN sin puerto y TLS_PORT=8443: sale con 2" 2 "$RC"
assert_contains "el mensaje nombra TLS_PORT y 443" "$OUT" "443"
# Revisión de seguridad de W0-4: internal solo con *.localhost.
mk_repo; set_var .env APEX_DOMAIN apex.ejemplo.test; set_var .env.ops APEX_TLS_ISSUER internal; set_var .env.ops TLS_PORT 443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_TLS_ISSUER=internal con dominio real: sale con 2" 2 "$RC"
assert_contains "el mensaje nombra APEX_TLS_ISSUER" "$OUT" "APEX_TLS_ISSUER"
assert_lacks "el mensaje no imprime el correo" "$OUT" "admin@ejemplo.test"
mk_repo; set_var .env APEX_DOMAIN apex.localhost:8443; set_var .env.ops APEX_TLS_ISSUER internal; set_var .env.ops TLS_PORT 8443
d "DEPLOY_COMPOSE_EXTRA=$TLS_EXTRA" -- $(buenos)
assert_eq "APEX_TLS_ISSUER=internal con apex.localhost: sale con 0" 0 "$RC"
mk_repo; set_var .env APEX_DOMAIN apex.ejemplo.test; set_var .env.ops APEX_TLS_ISSUER internal
d -- $(buenos)
assert_eq "sin el overlay tls, internal con dominio real no se revisa: sale con 0" 0 "$RC"

echo "-- Rojo S6-W0-4 (S6-D82, E11, O5): real-ip.conf renderizado fuera del árbol"
# Con APEX_CADDY_IP distinta de 172.30.0.11 (en .env.ops), deploy.sh renderiza
# infra/nginx/snippets/real-ip.conf.in con sed a ${DEPLOY_STATE_DIR}/real-ip.conf (modo 644, idempotente) y
# pasa APEX_REAL_IP_CONF a `compose ... up`. Con la IP por defecto no escribe nada ni exporta la variable.
# Nunca toca infra/ (los chequeos de árbol limpio de deploy.sh siguen pasando): el árbol de la copia de
# prueba no cambia. El modo 644 no se prueba aquí (el `stat` es falso y el sistema de archivos del equipo no
# guarda modos): lo comprueba el ensayo y deploy_e2e.sh en Linux.
arbol_infra() { (cd "$R" && find infra -type f -print0 | sort -z | xargs -0 cksum); }
# Revisión de seguridad de W0-4: octetos con ceros a la izquierda no son una IP limpia para el sed.
mk_repo; set_var .env.ops APEX_CADDY_IP 172.030.0.11
caso_2 "APEX_CADDY_IP con ceros a la izquierda (172.030.0.11)" -- $(buenos)
mk_repo; set_var .env.ops APEX_CADDY_IP 172.31.2.11
antes="$(arbol_infra)"; d -- $(buenos)
assert_eq "APEX_CADDY_IP=172.31.2.11: sale con 0" 0 "$RC"
RIP_OUT="$STATE/real-ip.conf"
if [ -f "$RIP_OUT" ]; then _ok "escribe \${DEPLOY_STATE_DIR}/real-ip.conf"; else _fail "no escribe \${DEPLOY_STATE_DIR}/real-ip.conf"; fi
rip_txt="$(cat "$RIP_OUT" 2> /dev/null || true)"
assert_contains "real-ip.conf: set_real_ip_from con la IP de Caddy y /32" "$rip_txt" "set_real_ip_from 172.31.2.11/32;"
assert_lacks "real-ip.conf: sin el marcador sin sustituir" "$rip_txt" "__APEX_CADDY_IP__"
assert_lacks "real-ip.conf: sin la IP por defecto" "$rip_txt" "172.30.0.11"
if [ -f "$R/infra/nginx/snippets/real-ip.conf.in" ] && [ "$(sed 's/__APEX_CADDY_IP__/172.31.2.11/g' "$R/infra/nginx/snippets/real-ip.conf.in")" = "$rip_txt" ]; then _ok "real-ip.conf es la plantilla .in con la IP sustituida"; else _fail "real-ip.conf no es infra/nginx/snippets/real-ip.conf.in con la IP sustituida (¿falta la plantilla?)"; fi
assert_contains "up -d recibe APEX_REAL_IP_CONF apuntando al archivo renderizado" "$(cat "$R/upenv.log" 2> /dev/null || true)" "APEX_REAL_IP_CONF=$RIP_OUT"
assert_eq "el árbol infra/ de la copia de prueba no cambia (git status --porcelain vacío)" "$antes" "$(arbol_infra)"
cksum_1="$(cksum "$RIP_OUT" 2> /dev/null || true)"
d -- $(buenos)
assert_eq "segunda corrida (idempotente): sale con 0" 0 "$RC"
assert_eq "segunda corrida: el archivo renderizado es el mismo" "$cksum_1" "$(cksum "$RIP_OUT" 2> /dev/null || true)"
mk_repo
d -- $(buenos)
if [ ! -e "$STATE/real-ip.conf" ]; then _ok "con la IP por defecto (sin APEX_CADDY_IP) no escribe real-ip.conf"; else _fail "con la IP por defecto escribe real-ip.conf"; fi
assert_lacks "con la IP por defecto up -d no recibe APEX_REAL_IP_CONF" "$(grep -v 'sin definir' "$R/upenv.log" 2> /dev/null || true)" "APEX_REAL_IP_CONF="
mk_repo; set_var .env.ops APEX_CADDY_IP 172.30.0.11
d -- $(buenos)
if [ ! -e "$STATE/real-ip.conf" ]; then _ok "APEX_CADDY_IP=172.30.0.11 (el valor por defecto) tampoco escribe nada"; else _fail "APEX_CADDY_IP=172.30.0.11 escribe real-ip.conf"; fi
for malo in "172.31.2.11;rm" "no-es-una-ip" "172.31.2.300" "172.31.2.11/32" ""; do
  mk_repo; set_var .env.ops APEX_CADDY_IP "$malo"
  if [ -z "$malo" ]; then
    d -- $(buenos)
    assert_eq "APEX_CADDY_IP vacía = valor por defecto: sale con 0" 0 "$RC"
  else
    caso_2 "APEX_CADDY_IP=$malo (no es una IPv4)" -- $(buenos)
    assert_contains "APEX_CADDY_IP=$malo: el mensaje nombra la variable" "$OUT" "APEX_CADDY_IP"
  fi
done
assert_contains "deploy.sh usa la plantilla real-ip.conf.in" "$(cat "$SRC_DEPLOY")" "real-ip.conf.in"
assert_contains "deploy.sh exporta APEX_REAL_IP_CONF" "$(cat "$SRC_DEPLOY")" "APEX_REAL_IP_CONF"
if grep -nE '(>|tee)[[:space:]]+"?[^ ]*infra/nginx' "$SRC_DEPLOY" > /dev/null; then _fail "deploy.sh escribe dentro de infra/nginx"; else _ok "deploy.sh no escribe dentro de infra/nginx"; fi

echo "-- Rojo S6-W0-4: prod-smoke.sh y compose-smoke.sh aceptan el perfil tls (sonda interna)"
smk_tls="$(cat "$ROOT/scripts/ci/prod-smoke.sh")"
assert_contains "prod-smoke.sh acepta --tls" "$smk_tls" "--tls)"
assert_contains "prod-smoke.sh apila infra/compose.tls.yml" "$smk_tls" "compose.tls.yml"
assert_contains "prod-smoke.sh levanta con --profile tls" "$smk_tls" "--profile tls"
assert_contains "prod-smoke.sh sondea por dentro (exec web wget)" "$smk_tls" "web wget"
assert_contains "prod-smoke.sh fija APEX_CADDY_IP dentro de su subred" "$smk_tls" "APEX_CADDY_IP"
assert_contains "prod-smoke.sh renderiza real-ip.conf en un temporal propio" "$smk_tls" "real-ip.conf.in"
assert_contains "prod-smoke.sh corre tls-smoke.sh con --tls" "$smk_tls" "tls-smoke.sh"
rc=0; salida="$(SMOKE_DIR="$ROOT/docs" bash "$ROOT/scripts/ci/prod-smoke.sh" --tls 2>&1)" || rc=$?
assert_eq "prod-smoke --tls con SMOKE_DIR inválido: sale con 2 (la opción se acepta)" 2 "$rc"
assert_contains "prod-smoke --tls: el 2 es por SMOKE_DIR" "$salida" "SMOKE_DIR"
assert_lacks "prod-smoke --tls: no es una opción desconocida" "$salida" "argumento desconocido"
csmk="$(cat "$ROOT/scripts/ci/compose-smoke.sh")"
assert_contains "compose-smoke.sh acepta el perfil tls" "$csmk" "--profile tls"
assert_contains "compose-smoke.sh sondea por dentro (exec web wget)" "$csmk" "web wget"

echo "  resumen: $PASSES ok, $FAILS fallas"
echo "test_deploy_script: $FAILS fallas"
[ "$FAILS" -eq 0 ]
