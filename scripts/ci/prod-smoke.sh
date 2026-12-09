#!/usr/bin/env bash
# prod-smoke.sh [--no-build] [--provider local|openbao] [--tls]
#
# Humo de producción sobre el proyecto Compose `apex-smoke` (S4B-B4, US-118; S4B-D46, D56, D65, D78,
# D100). Levanta el stack como en producción (migrate y dbsetup, api como apex_api, worker, web y
# backup con identidad de verificación), con contraseñas y llaves aleatorias que viven solo aquí, y
# comprueba de punta a punta: init-keys, seed y seed --demo, respaldo manual, backup_check, /health
# con backup y migrations en ok, roles de base, entorno del api, restauración en una segunda base y
# el despliegue (infra/tests/deploy_e2e.sh).
#
# Solo corre en la CI (job prod-smoke, release.yml) y en el proyecto apex-smoke de este equipo
# (SMOKE_WEB_PORT=8380 bash scripts/ci/prod-smoke.sh --no-build tras construir con buildx).
# Nunca toca el proyecto `apex` ni `apex-ensayo`. El stack solo se baja (con volúmenes) si hay CI o
# SMOKE_DOWN=1, y solo el proyecto apex-smoke.
#
# Variables: SMOKE_WEB_PORT (8380), SMOKE_DIR (por omisión docs/scratch/ensayo/smoke, ignorada por
# git; debe estar dentro del repositorio), GIT_SHA (versión de las imágenes; por omisión `smoke`),
# SMOKE_DOWN=1, CI. --no-build usa las imágenes apex-api:local, apex-web:local y apex-backup:local.
# S9-V3: SMOKE_ADMIN_PASSWORD_FILE (bajo SMOKE_DIR) deja la clave del admin en un archivo 600 para la prueba de rollback.
# S9-V3: tras el cambio de clave del admin corre scripts/ci/athletes-smoke.sh (módulo athletes) y test_db_roles.sh cubre sus grants.
# S5-W0-2: el stack incluye openbao (red custody 172.31.13.0/24) y debe llegar a healthy sin inicializar.
# --provider openbao suma scripts/ci/openbao-smoke.sh (init 5/3, bootstrap, tokens, reinicio sellado y
# desello). Con el api en CRYPTO_PROVIDER=openbao (overlay compose.openbao.yml) comprueba además que
# api y worker no tienen /run/apex/keys/kek.bin (S5-B2, H-2.3); sin overlay lo omite y lo dice.
# S10-X1 (S10-D10, S10-D60): con --provider openbao, tras openbao-smoke.sh migra las llaves (migrate-provider), apila
# infra/compose.openbao.yml para api, worker y tools, retira la KEK local y corre scripts/ci/openbao-api-smoke.sh
# (alta y reveal de una medida con el api en OpenBao, firma del bus del respaldo y comprobaciones del portal).
# --tls (S6-W0-4, S6-D63, D64): apila infra/compose.tls.yml con --profile tls. Caddy publica SMOKE_WEB_PORT:80, web
# no publica nada y todo se sondea por dentro (`exec -T web wget`); APEX_CADDY_IP=172.31.1.11 (en la subred del
# humo, fuera de su ip_range) y el snippet real-ip.conf se renderiza desde real-ip.conf.in en SMOKE_DIR (nunca
# en el árbol). Al final corre scripts/ci/tls-smoke.sh con el mismo stack. deploy_e2e.sh no corre con --tls
# (su despliegue publica WEB_PORT en web y chocaría con Caddy): lo cubren test_deploy_script.sh y el ensayo.
# El cambio de clave del admin (S6-D117) y la sección 5 de restore_e2e.sh sí corren con --tls: entran por
# https://apex.localhost con la raíz de la CA interna de Caddy (S6-D127 bis).
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

NO_BUILD=0
TLS=0
PROVIDER=local
while [ "$#" -gt 0 ]; do
  case "$1" in
    --no-build) NO_BUILD=1; shift ;;
    --tls) TLS=1; shift ;;
    --provider)
      [ "$#" -ge 2 ] || { echo "prod-smoke: --provider necesita local u openbao" >&2; exit 2; }
      case "$2" in local|openbao) PROVIDER="$2" ;; *) echo "prod-smoke: --provider debe ser local u openbao" >&2; exit 2 ;; esac
      shift 2 ;;
    *) echo "prod-smoke: argumento desconocido: $1" >&2; exit 2 ;;
  esac
done

PROJECT=apex-smoke
SUBNET=172.31.1.0/24
IP_RANGE=172.31.1.128/25
WEB_IP=172.31.1.10
CADDY_IP=172.31.1.11
CUSTODY_SUBNET=172.31.13.0/24
WEB_PORT="${SMOKE_WEB_PORT:-8380}"
SMOKE_DIR="${SMOKE_DIR:-$ROOT/docs/scratch/ensayo/smoke}"
export GIT_SHA="${GIT_SHA:-smoke}"
ADMIN_EMAIL=admin@smoke.apex.local
BACKUP_IMG=apex-backup:local

if [[ "/$SMOKE_DIR/" == */../* ]]; then
  echo "prod-smoke: SMOKE_DIR no puede tener componentes .." >&2; exit 2
fi
case "$SMOKE_DIR" in
  "$ROOT"/docs/scratch/?*) ;;
  *) echo "prod-smoke: SMOKE_DIR debe estar bajo $ROOT/docs/scratch/ (carpeta ignorada por git)" >&2; exit 2 ;;
esac
[[ "$WEB_PORT" =~ ^[0-9]{2,5}$ ]] || { echo "prod-smoke: SMOKE_WEB_PORT inválido" >&2; exit 2; }

fallas=0
paso() { printf 'prod-smoke: %s\n' "$*"; }
ok() { printf '  ok   %s\n' "$1"; }
falla() { printf '  FALLA %s\n' "$1" >&2; fallas=$((fallas + 1)); }
muere() { printf 'prod-smoke: ERROR %s\n' "$1" >&2; exit 1; }
nativa() { if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
mascara() { if [ -n "${CI:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::add-mask::%s\n' "$1"; fi; }
aleatorio() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# --- bajar solo apex-smoke, solo con CI o SMOKE_DOWN=1 ----------------------------------------------
DC=(docker compose -p "$PROJECT" --env-file "$SMOKE_DIR/.env" --env-file "$SMOKE_DIR/.env.ops" -f infra/compose.yml -f infra/compose.verify.yml)
if [ "$TLS" -eq 1 ]; then DC+=(-f infra/compose.tls.yml --profile tls); fi
# Salud del api: por el puerto publicado, o por dentro de web con el perfil tls (web no publica nada).
cuerpo_salud() {
  if [ "$TLS" -eq 1 ]; then
    "${DC[@]}" exec -T web wget -qO- http://127.0.0.1/api/v1/health 2> /dev/null | tr -d '\r' || true
  else
    curl -fsS --max-time 5 "http://127.0.0.1:$WEB_PORT/api/v1/health" 2> /dev/null | tr -d '\r' || true
  fi
}
bajar() {
  [ "${PROJECT}" = "apex-smoke" ] || muere "el proyecto a bajar no es apex-smoke"
  if [ -n "${CI:-}" ] || [ "${SMOKE_DOWN:-0}" = "1" ]; then
    docker compose -p apex-smoke down -v --remove-orphans > /dev/null 2>&1 || true
  fi
}
limpiar() {
  local rc=$?
  bajar
  docker volume rm "$PROJECT-kek-out" > /dev/null 2>&1 || true
  rm -f "$SMOKE_DIR/.env.seed"
  # En la CI el runner es desechable: se borra todo el entorno del humo (contraseñas y llaves).
  if [ -n "${CI:-}" ]; then rm -rf "${SMOKE_DIR:?}"; fi
  exit "$rc"
}
trap limpiar EXIT

if [ -n "$(docker ps -a -q --filter "label=com.docker.compose.project=$PROJECT" 2> /dev/null)" ] \
  || [ -n "$(docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT" 2> /dev/null)" ]; then
  if [ -n "${CI:-}" ] || [ "${SMOKE_DOWN:-0}" = "1" ]; then
    paso "quedan restos de $PROJECT: se bajan con sus volúmenes"
    docker compose -p apex-smoke down -v --remove-orphans > /dev/null 2>&1 || true
  else
    muere "ya existe el proyecto $PROJECT; bájelo (docker compose -p apex-smoke down -v) o use SMOKE_DOWN=1"
  fi
fi

# --- entorno efímero: .env y .env.ops desde los ejemplos, contraseñas aleatorias y enmascaradas ---------
umask 077
rm -rf "$SMOKE_DIR"
mkdir -p "$SMOKE_DIR/keys"
cp .env.example "$SMOKE_DIR/.env"
cp .env.ops.example "$SMOKE_DIR/.env.ops"
chmod 700 "$SMOKE_DIR"

fijar() { # <archivo> <CLAVE> <valor>: reemplaza CLAVE=...
  local f="$SMOKE_DIR/$1"
  grep -q "^$2=" "$f" || muere "$f no tiene $2"
  sed -i "s|^$2=.*|$2=$3|" "$f"
}
for var in POSTGRES_PASSWORD APEX_API_DB_PASSWORD APEX_WORKER_DB_PASSWORD APEX_BACKUP_DB_PASSWORD APEX_OWNER_DB_PASSWORD; do
  valor="$(aleatorio 24)"
  mascara "$valor"
  fijar .env.ops "$var" "$valor"
  if [ "$var" = POSTGRES_PASSWORD ]; then
    fijar .env.ops DATABASE_URL "postgresql+asyncpg://apex:$valor@db:5432/apex_smoke"
  fi
done
fijar .env.ops POSTGRES_DB apex_smoke
# S5-D145: pila nueva; MIGRATE_DB_USER y TOOLS_DB_USER quedan en apex_owner (del ejemplo) y el script
# de initdb lo crea; migrate y tools usan APEX_OWNER_DB_PASSWORD (MIGRATE/TOOLS_DB_PASSWORD sin definir).
fijar .env.ops WEB_PORT "$WEB_PORT"
fijar .env.ops APEX_SUBNET "$SUBNET"
fijar .env.ops APEX_IP_RANGE "$IP_RANGE"
fijar .env.ops APEX_WEB_IP "$WEB_IP"
fijar .env.ops APEX_CUSTODY_SUBNET "$CUSTODY_SUBNET"
fijar .env.ops DEPLOY_HEALTH_TIMEOUT 150
fijar .env ENV production
fijar .env TRUSTED_PROXIES "$WEB_IP/32"
fijar .env ALLOW_INSECURE_COOKIE true
fijar .env FRONT_BASE_URL "http://localhost:$WEB_PORT"
if [ "$TLS" -eq 1 ]; then
  # Modo dominio (host *.localhost sin puerto: Caddy escucha el 443 interno) con la CA interna.
  fijar .env APEX_DOMAIN apex.localhost
  fijar .env FRONT_BASE_URL https://apex.localhost
  fijar .env COOKIE_SECURE true
  fijar .env ALLOW_INSECURE_COOKIE false
  fijar .env.ops APEX_TLS_ISSUER internal
  fijar .env.ops APEX_CADDY_IP "$CADDY_IP"
  # real-ip.conf renderizado en un temporal propio (S6-D82): la IP del humo no es la de fábrica.
  mkdir -p "$SMOKE_DIR/nginx"
  sed "s/__APEX_CADDY_IP__/$CADDY_IP/g" infra/nginx/snippets/real-ip.conf.in > "$SMOKE_DIR/nginx/real-ip.conf"
  chmod 644 "$SMOKE_DIR/nginx/real-ip.conf"
  fijar .env.ops APEX_REAL_IP_CONF "$(nativa "$SMOKE_DIR/nginx/real-ip.conf")"
fi
# Los comentarios de cabecera de los ejemplos nombran 'cambiar-esto': solo cuentan las lineas que no son comentario.
[ "$(cat "$SMOKE_DIR/.env.ops" "$SMOKE_DIR/.env" | grep -v '^[[:space:]]*#' | grep -c 'cambiar-esto' || true)" = "0" ] || muere "quedó cambiar-esto en el entorno del humo"

# --- imágenes ------------------------------------------------------------------------------------
export APEX_ENV_DIR="../${SMOKE_DIR#"$ROOT"/}"
if [ "$NO_BUILD" -eq 0 ]; then
  paso "construcción de las imágenes (GIT_SHA=$GIT_SHA)"
  # build solo necesita que existan los env_file; el archivo de verificación se exige al levantar.
  : > "$SMOKE_DIR/keys/verify-placeholder"
  BACKUP_VERIFY_IDENTITY_FILE="$(nativa "$SMOKE_DIR/keys/verify-placeholder")" "${DC[@]}" build
else
  for img in apex-api:local apex-web:local "$BACKUP_IMG"; do
    docker image inspect "$img" > /dev/null 2>&1 || muere "falta la imagen $img (--no-build)"
  done
fi

# --- llaves efímeras: dos identidades age (restauración y verificación) y llave de firma -------------
KEYS="$SMOKE_DIR/keys"
chmod 777 "$KEYS"
MSYS_NO_PATHCONV=1 docker run --rm -v "$(nativa "$KEYS"):/k" --entrypoint sh "$BACKUP_IMG" -c '
  age-keygen -o /k/id.txt 2> /dev/null
  age-keygen -o /k/verify-id.txt 2> /dev/null
  grep "^# public key:" /k/id.txt | sed "s/^# public key: //" > /k/age.pub
  grep "^# public key:" /k/verify-id.txt | sed "s/^# public key: //" > /k/verify.pub
  minisign -G -W -f -p /k/sign.pub -s /k/sign.key > /dev/null
  chmod 644 /k/*' || muere "no se pudieron generar las llaves efímeras"
# Copia REAL de la KEK para deploy.sh --kek-file: 32 bytes aleatorios cifrados con `age -p` y una
# frase efímera enmascarada que no se guarda (age solo lee la frase de una terminal: pty en la imagen del api).
KEK_FRASE="$(aleatorio 16)"
mascara "$KEK_FRASE"
MSYS_NO_PATHCONV=1 docker run --rm -v "$(nativa "$KEYS"):/k" -v "$(nativa "$ROOT/scripts/ci/prod-smoke-pty.py"):/t/ptyrun.py:ro" \
  -e PTY_FRASE="$KEK_FRASE" \
  -e PTY_ARGV='["sh","-c","head -c 32 /dev/urandom > /tmp/kek.plano && age -p -o /k/kek-copy.age /tmp/kek.plano && rm -f /tmp/kek.plano"]' \
  --entrypoint python apex-api:local /t/ptyrun.py || muere "no se pudo fabricar la copia de la KEK con age -p"
unset KEK_FRASE
head -n 1 "$KEYS/kek-copy.age" | tr -d '\r' | grep -aqx 'age-encryption.org/v1' || muere "kek-copy.age no es un archivo de age"
chmod 755 "$KEYS"
if [ -n "${CI:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  for idf in id.txt verify-id.txt; do
    echo "::add-mask::$(grep '^AGE-SECRET-KEY-' "$KEYS/$idf" | tr -d '\r\n')"
  done
  echo "::add-mask::$(sed -n 2p "$KEYS/sign.key" | tr -d '\r\n')"
fi
fijar .env.ops BACKUP_AGE_RECIPIENT "$(tr -d '\r\n' < "$KEYS/age.pub")"
fijar .env.ops BACKUP_AGE_VERIFY_RECIPIENT "$(tr -d '\r\n' < "$KEYS/verify.pub")"
fijar .env.ops BACKUP_SIGN_PUBKEY "$(sed -n 2p "$KEYS/sign.pub" | tr -d '\r\n')"
fijar .env.ops BACKUP_SIGN_KEY_FILE "$(nativa "$KEYS/sign.key")"
fijar .env.ops BACKUP_VERIFY_IDENTITY_FILE "$(nativa "$KEYS/verify-id.txt")"

# --- arranque como en producción ---------------------------------------------------------------------
esperar_servicio() { # <servicio> <healthy|exited0> <segundos>
  local svc="$1" modo="$2" limite="$3" t=0 id estado
  while [ "$t" -lt "$limite" ]; do
    id="$("${DC[@]}" ps -a -q "$svc" 2> /dev/null | head -1 | tr -d '\r')"
    if [ -n "$id" ]; then
      if [ "$modo" = healthy ]; then
        estado="$(docker inspect -f '{{.State.Health.Status}}' "$id" 2> /dev/null | tr -d '\r' || true)"
        [ "$estado" = healthy ] && return 0
      else
        estado="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$id" 2> /dev/null | tr -d '\r' || true)"
        [ "$estado" = "exited 0" ] && return 0
        case "$estado" in "exited "[1-9]*) "${DC[@]}" logs --tail 60 "$svc" >&2 || true; return 1 ;; esac
      fi
    fi
    sleep 3
    t=$((t + 3))
  done
  "${DC[@]}" logs --tail 60 "$svc" >&2 || true
  return 1
}

paso "base de datos y llaves"
"${DC[@]}" up -d db
esperar_servicio db healthy 120 || muere "db no llegó a healthy"
"${DC[@]}" --profile tools run --rm -T tools init-keys || muere "init-keys falló"
paso "levantar el stack"
"${DC[@]}" up -d || muere "docker compose up -d falló"
for svc in migrate dbsetup; do
  if esperar_servicio "$svc" exited0 180; then ok "$svc completado"; else muere "$svc no terminó con 0"; fi
done
SERVICIOS_SANOS="openbao api worker web backup"
if [ "$TLS" -eq 1 ]; then SERVICIOS_SANOS="$SERVICIOS_SANOS caddy"; fi
for svc in $SERVICIOS_SANOS; do
  if esperar_servicio "$svc" healthy 240; then ok "$svc healthy"; else muere "$svc no llegó a healthy"; fi
done

# --- versiones de Docker y layout del volumen keys (S6-D58, S6-D78) ---------------------------------------
# Las versiones quedan en el log del smoke (el mínimo es Engine 26 / API 1.45 / Compose 2.26).
paso "versiones: Docker API $(docker version --format '{{.Server.APIVersion}}' 2> /dev/null | tr -d '\r' || echo ilegible), Compose $(docker compose version --short 2> /dev/null | tr -d '\r' || echo ilegible)"
# check-key-files.sh no va en la imagen: se pasa por stdin al bash del contenedor (solo lee modos y nombres).
if "${DC[@]}" exec -T api bash -s -- --layout /run/apex/keys --provider "$PROVIDER" --only api < scripts/ci/check-key-files.sh; then
  ok "api: volumen keys con custody/ y jwt/ (modo 600, dueño 10001), sin sign/ (S7-D4)"
else
  falla "api: layout del volumen keys incorrecto (/run/apex/keys/custody y /run/apex/keys/jwt, sin sign/)"
fi
# S7-D4, M-4: la llave de firma no está al alcance del api (ni en sign/, ni en custody/, ni plana).
if "${DC[@]}" exec -T api sh -c 'test ! -e /run/apex/keys/sign && test ! -e /run/apex/keys/custody/sign-ed25519.key && test ! -e /run/apex/keys/sign-ed25519.key' > /dev/null; then
  ok "api: no ve sign/ ni sign-ed25519.key"
else
  falla "api: ve la llave de firma bajo /run/apex/keys (S7-D4)"
fi
if [ "$PROVIDER" = "local" ]; then
  if "${DC[@]}" exec -T worker bash -s -- --layout /run/apex/keys --only custody < scripts/ci/check-key-files.sh; then
    ok "worker: solo ve /run/apex/keys/custody y /run/apex/keys/sign (sin jwt/)"
  else
    falla "worker: el volumen keys no es custody+sign (subpaths) o tiene un modo o dueño incorrecto"
  fi
fi
# Migración desde un volumen plano (un volumen de prueba aparte; nunca el real): coloca los cuatro
# archivos en la raíz, corre `init-keys --migrate-layout` dos veces y comprueba el resultado.
# El volumen nuevo nace root:root y tools escribe como 10001: se cede el dueño primero (hallazgo del
# smoke de S6-W0-2). tools corre con cap_drop ALL, así que ni root puede chown sin CAP_CHOWN: se
# añade solo esa capacidad y solo a este contenedor desechable.
if ! "${DC[@]}" --profile tools run --rm -T --no-deps --user root --cap-add CHOWN -v "$PROJECT-flat-keys:/flat" --entrypoint sh tools -c 'chown 10001:10001 /flat' > /dev/null 2>&1; then
  falla "no se pudo ceder el volumen plano de prueba a 10001 (chown con CAP_CHOWN)"
fi
if "${DC[@]}" --profile tools run --rm -T --no-deps -v "$PROJECT-flat-keys:/flat" --entrypoint sh tools -c '
  set -e
  for f in kek.bin sign-ed25519.key jwt_ed25519.pem jwt_ed25519.pub; do printf x > /flat/$f; chmod 600 /flat/$f; done
  python -m app.cli init-keys --migrate-layout --dir /flat
  test -f /flat/custody/kek.bin && test -f /flat/sign/sign-ed25519.key
  test -f /flat/jwt/jwt_ed25519.pem && test -f /flat/jwt/jwt_ed25519.pub
  test ! -e /flat/kek.bin && test ! -e /flat/jwt_ed25519.pem && test ! -e /flat/custody/sign-ed25519.key
  python -m app.cli init-keys --migrate-layout --dir /flat | grep -q "nada que migrar"
  python -m app.cli init-keys --migrate-layout --reverse --dir /flat
  test -f /flat/custody/sign-ed25519.key && test ! -e /flat/sign/sign-ed25519.key
  python -m app.cli init-keys --migrate-layout --dir /flat
  test -f /flat/sign/sign-ed25519.key
' > /dev/null; then
  ok "init-keys --migrate-layout: plano -> custody/, sign/ y jwt/; segunda corrida sin cambios; --reverse y de vuelta"
else
  falla "init-keys --migrate-layout sobre un volumen plano"
fi
docker volume rm "$PROJECT-flat-keys" > /dev/null 2>&1 || true

# --- seed del primer admin y datos de demostración (la base termina en _smoke, S4B-D65) ---------------
clave="$(aleatorio 16)"
mascara "$clave"
{
  printf 'ADMIN_EMAIL=%s\n' "$ADMIN_EMAIL"
  printf 'ADMIN_INITIAL_PASSWORD=%s\n' "$clave"
} > "$SMOKE_DIR/.env.seed"
"${DC[@]}" --profile tools run --rm -T tools seed > /dev/null || muere "seed falló"
"${DC[@]}" --profile tools run --rm -T tools seed --demo --as "$ADMIN_EMAIL" --allow-production > /dev/null || muere "seed --demo falló"
rm -f "$SMOKE_DIR/.env.seed"
ok "seed y seed --demo (base apex_smoke)"

# --- respaldo manual y backup_check ----------------------------------------------------------------------
salida="$("${DC[@]}" run --rm -T backup /opt/backup/run.sh < /dev/null 2>&1 | tr -d '\r')" || { printf '%s\n' "$salida" | tail -20 >&2; muere "run.sh falló"; }
case "$salida" in *"listo apex-"*) ok "respaldo manual (run.sh)" ;; *) printf '%s\n' "$salida" | tail -20 >&2; muere "run.sh no terminó con 'listo'" ;; esac
worker_cli() { "${DC[@]}" run --rm -T worker python -m app.worker.main "$@"; }
worker_cli --run-once backup_check > /dev/null && ok "--run-once backup_check sale con 0" || falla "--run-once backup_check no salió con 0"
estado_bc="$(worker_cli --status backup_check 2> /dev/null | tr -d '\r' | grep '^{"details": ' | tail -1 || true)"
case "$estado_bc" in *'"result": "ok"'*) ok "backup_check result ok" ;; *) falla "backup_check no dio ok: $(printf '%s' "$estado_bc" | cut -c1-200)" ;; esac

# --- el worker firma la cadena sin que el api vea la llave (S7-D4) --------------------------------------------
if "${DC[@]}" --profile tools run --rm -T tools init-keys --data-class audit.signature --as "$ADMIN_EMAIL" > /dev/null; then
  ok "init-keys --data-class audit.signature (fila de firma)"
else
  falla "init-keys --data-class audit.signature falló"
fi
worker_cli --run-once sign_audit > /dev/null && ok "--run-once sign_audit sale con 0" || falla "--run-once sign_audit no salió con 0"
estado_sa="$(worker_cli --status sign_audit 2> /dev/null | tr -d '\r' | grep '^{"details": ' | tail -1 || true)"
case "$estado_sa" in *'"result": "ok"'*) ok "sign_audit result ok (el worker firma con la llave de sign/)" ;; *) falla "sign_audit no dio ok: $(printf '%s' "$estado_sa" | cut -c1-200)" ;; esac

# --- /health: backup y migrations en ok (el caché de backup dura 30 s) ---------------------------------------
cuerpo=""
for _ in $(seq 1 20); do
  cuerpo="$(cuerpo_salud)"
  if printf '%s' "$cuerpo" | grep -Eq '"backup": ?"ok"' && printf '%s' "$cuerpo" | grep -Eq '"migrations": ?"ok"'; then break; fi
  sleep 3
done
if printf '%s' "$cuerpo" | grep -Eq '"backup": ?"ok"' && printf '%s' "$cuerpo" | grep -Eq '"migrations": ?"ok"'; then
  ok "/health con backup ok y migrations ok"
else
  falla "/health sin backup ok y migrations ok: $(printf '%s' "$cuerpo" | cut -c1-200)"
fi

# --- roles de base y entorno por servicio (S4B-D56, D100) -------------------------------------------------------
DC_STR="docker compose -p $PROJECT --env-file $SMOKE_DIR/.env --env-file $SMOKE_DIR/.env.ops -f infra/compose.yml -f infra/compose.verify.yml"
if [ "$TLS" -eq 1 ]; then DC_STR="$DC_STR -f infra/compose.tls.yml --profile tls"; fi
if DC="$DC_STR" OPS_ENV_FILE="$SMOKE_DIR/.env.ops" bash scripts/ci/test_db_roles.sh; then ok "test_db_roles.sh"; else falla "test_db_roles.sh"; fi
if DC="$DC_STR" OPS_ENV_FILE="$SMOKE_DIR/.env.ops" bash scripts/ci/test_env_isolation.sh; then ok "test_env_isolation.sh (/proc/1/environ de api, worker y backup)"; else falla "test_env_isolation.sh"; fi

# --- despliegue de punta a punta (conserva su propio respaldo; antes de la restauración, que limpia el volumen) ----
if [ "$TLS" -eq 1 ]; then
  echo "  omitida: deploy_e2e.sh con --tls (su despliegue publica WEB_PORT en web y chocaría con Caddy); lo cubren test_deploy_script.sh y el ensayo"
elif E2E_PROJECT="$PROJECT" E2E_ENV_DIR="$SMOKE_DIR" E2E_KEK_FILE="$KEYS/kek-copy.age" bash infra/tests/deploy_e2e.sh; then
  ok "deploy_e2e.sh"
else
  falla "deploy_e2e.sh"
fi

# --- primer inicio de sesión del admin: cambio obligatorio de contraseña (US-046, S6-D117) -------------------------
# El seed deja al admin con must_change_password: las escrituras con rol (las subidas de adjuntos de restore_e2e.sh)
# responden 403 password_change_required hasta que la cambie. El smoke lo hace una sola vez, como una persona en su
# primer acceso, y la clave nueva viaja a las pruebas siguientes (restore_e2e.sh, openbao-smoke.sh). En modo LAN entra
# por http://127.0.0.1:WEB_PORT; con --tls web no publica puertos: entra por Caddy (https://apex.localhost, puerto 443
# publicado) con la raíz de la CA interna copiada del contenedor y Origin https://apex.localhost (S6-D127 bis).
API_BASE="http://127.0.0.1:$WEB_PORT"
API_ORIGIN="http://localhost:$WEB_PORT"
CA_FILE=""
CURL_CA=()
if [ "$TLS" -eq 1 ]; then
  TLS_HOST_PORT=443
  API_BASE="https://apex.localhost"
  API_ORIGIN="https://apex.localhost"
  if [ "$TLS_HOST_PORT" != "443" ]; then API_BASE="$API_BASE:$TLS_HOST_PORT"; API_ORIGIN="$API_ORIGIN:$TLS_HOST_PORT"; fi
  CA_FILE="$SMOKE_DIR/caddy-root.crt"
  CADDY_CID="$("${DC[@]}" ps -q caddy | head -1 | tr -d '\r')"
  [ -n "$CADDY_CID" ] || { falla "caddy no está en marcha: sin la CA interna no hay login por HTTPS"; exit 1; }
  rm -f "$CA_FILE"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    MSYS_NO_PATHCONV=1 docker cp "$CADDY_CID:/data/caddy/pki/authorities/local/root.crt" "$(nativa "$CA_FILE")" > /dev/null 2>&1 && break
    sleep 2
  done
  if [ ! -s "$CA_FILE" ]; then falla "no se pudo copiar la raíz de la CA interna de Caddy"; exit 1; fi
  chmod 644 "$CA_FILE"
  CURL_CA=(--cacert "$(nativa "$CA_FILE")")
fi
nueva="$(aleatorio 16)"
mascara "$nueva"
cuerpo_login="$SMOKE_DIR/login.json"
( umask 077; printf '{"email":"%s","password":"%s"}' "$ADMIN_EMAIL" "$clave" > "$cuerpo_login" )
token_pendiente="$(curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -X POST -H "Origin: $API_ORIGIN" -H 'Content-Type: application/json' \
  --data-binary "@$cuerpo_login" "$API_BASE/api/v1/auth/login" | tr -d '\r' \
  | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')" || true
rm -f "$cuerpo_login"
if [ -z "$token_pendiente" ]; then
  falla "login del admin recién sembrado (sin access_token)"
else
  ( umask 077; printf '{"current_password":"%s","new_password":"%s"}' "$clave" "$nueva" > "$cuerpo_login" )
  respuesta_clave="$(printf 'Authorization: Bearer %s\n' "$token_pendiente" | curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -X POST -H @- \
    -H "Origin: $API_ORIGIN" -H 'Content-Type: application/json' --data-binary "@$cuerpo_login" \
    "$API_BASE/api/v1/auth/me/password" | tr -d '\r')" || true
  rm -f "$cuerpo_login"
  case "$respuesta_clave" in
    *'"access_token"'*) clave="$nueva"; ok "primer inicio de sesión del admin: contraseña cambiada (must_change_password en falso)" ;;
    *) falla "cambio de contraseña del admin: $(printf '%s' "$respuesta_clave" | cut -c1-160)" ;;
  esac
fi
unset nueva token_pendiente respuesta_clave
# S9-V3: solo para la prueba de rollback (SMOKE_DOWN=0): deja la clave ya cambiada del admin en un archivo 600 dentro de
# SMOKE_DIR, para que un paso posterior inicie sesión sin imprimirla. Sin la variable no se escribe nada.
if [ -n "${SMOKE_ADMIN_PASSWORD_FILE:-}" ]; then
  case "$SMOKE_ADMIN_PASSWORD_FILE" in
    "$SMOKE_DIR"/?*) ( umask 077; printf '%s' "$clave" > "$SMOKE_ADMIN_PASSWORD_FILE" ) ;;
    *) muere "SMOKE_ADMIN_PASSWORD_FILE debe estar bajo SMOKE_DIR" ;;
  esac
fi

# --- TV por token de dispositivo (S8-C2, V3): 200 con token, 401 sin él y el token nunca en el log de Nginx --------
# El token viaja por un archivo 600 y por `-H @-`: nunca en la línea de comandos ni en la salida.
login_tv="$SMOKE_DIR/login-tv.json"
( umask 077; printf '{"email":"%s","password":"%s"}' "$ADMIN_EMAIL" "$clave" > "$login_tv" )
acceso_tv="$(curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -X POST -H "Origin: $API_ORIGIN" -H 'Content-Type: application/json' \
  --data-binary "@$login_tv" "$API_BASE/api/v1/auth/login" | tr -d '\r' | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')" || true
rm -f "$login_tv"
archivo_tv="$SMOKE_DIR/tv-token.txt"
if [ -z "$acceso_tv" ]; then
  falla "TV: login del admin sin access_token"
else
  ( umask 077
    printf 'Authorization: Bearer %s\n' "$acceso_tv" | curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -X POST -H @- \
      -H "Origin: $API_ORIGIN" "$API_BASE/api/v1/settings/tv/regenerate-token" | tr -d '\r' \
      | sed -n 's/.*"token" *: *"\([^"]*\)".*/\1/p' > "$archivo_tv" ) || true
  if [ -s "$archivo_tv" ]; then
    mascara "$(cat "$archivo_tv")"
    codigo_tv="$(printf 'X-Device-Token: %s\n' "$(cat "$archivo_tv")" | curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -o /dev/null -w '%{http_code}' -H @- "$API_BASE/api/v1/tv/today")" || true
    [ "$codigo_tv" = "200" ] && ok "GET /tv/today con X-Device-Token responde 200" || falla "GET /tv/today con token respondió '$codigo_tv'"
    sin_tv="$(curl -sS ${CURL_CA[@]+"${CURL_CA[@]}"} --max-time 30 -o /dev/null -w '%{http_code}' "$API_BASE/api/v1/tv/today")" || true
    [ "$sin_tv" = "401" ] && ok "GET /tv/today sin token responde 401" || falla "GET /tv/today sin token respondió '$sin_tv'"
    en_log="$("${DC[@]}" logs web api 2>&1 | grep -c -F -f "$archivo_tv" || true)"
    [ "$en_log" = "0" ] && ok "el token de la TV no aparece en los logs de web ni api" || falla "el token de la TV aparece $en_log veces en los logs"
  else
    falla "TV: regenerate-token no devolvió token"
  fi
fi
rm -f "$archivo_tv"; unset acceso_tv codigo_tv sin_tv en_log

# --- módulo athletes (S9-V3): llave athlete.metric sin init-keys, 409 sin autorización, reveal, blobs apx1 y rotate-key ----
if DC="$DC_STR" OPS_ENV_FILE="$SMOKE_DIR/.env.ops" ATHLETES_SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" ATHLETES_SMOKE_ADMIN_PASSWORD="$clave" \
  ATHLETES_SMOKE_BASE="$API_BASE" ATHLETES_SMOKE_ORIGIN="$API_ORIGIN" ATHLETES_SMOKE_CA="$CA_FILE" bash scripts/ci/athletes-smoke.sh; then
  ok "athletes-smoke.sh (llave athlete.metric, consent_required, reveal, apx1, rotate-key)"
else
  falla "athletes-smoke.sh"
fi

# --- restauración en una segunda base del mismo db (restore.sh con firma e inspección) ------------------------------
# Con --tls la sección 5 entra por Caddy: E2E_BASE_URL, E2E_ORIGIN y E2E_CA_FILE (en LAN quedan vacías y manda el valor por omisión).
if E2E_DC="${DC[*]}" E2E_ENV_DIR="$SMOKE_DIR" E2E_ALLOW_PROJECT="$PROJECT" E2E_ADMIN_EMAIL="$ADMIN_EMAIL" E2E_ADMIN_PASSWORD="$clave" E2E_WEB_PORT="$WEB_PORT" \
  E2E_BASE_URL="$( [ "$TLS" -eq 1 ] && printf '%s' "$API_BASE" || true )" E2E_ORIGIN="$( [ "$TLS" -eq 1 ] && printf '%s' "$API_ORIGIN" || true )" \
  E2E_CA_FILE="$CA_FILE" bash infra/tests/restore_e2e.sh; then
  ok "restore_e2e.sh (restore.sh en la base apex_restore)"
else
  falla "restore_e2e.sh"
fi

# --- instantánea de OpenBao en pareja con la base (S5-B13, S5-D95): recursos desechables apex-obe2e-* ----------
if bash infra/tests/openbao_restore_e2e.sh; then
  ok "openbao_restore_e2e.sh (instantánea raft cifrada, restauración en pareja y descifrado con las llaves originales)"
else
  falla "openbao_restore_e2e.sh"
fi

KEYS_FD=""
# --- OpenBao (S5-D22, W0-2): init 5/3, bootstrap, tokens, reinicio sellado y desello ----------------------------
if [ "$PROVIDER" = "openbao" ]; then
  # S10-X2 (S10-D95): las llaves de desello viven solo en la memoria de openbao-smoke.sh. Un tubo anónimo (descriptor 7,
  # `exec 7<> <(:)`) las lleva hasta rewrap-smoke.sh sin tocar un archivo, argv ni el log. Git Bash en Windows no hereda ese
  # descriptor: la sonda lo detecta y rewrap-smoke.sh omite el sellado (en la CI es falla).
  if ( exec 7<> <(:) && bash -c 'printf "p\n" >&7' && read -r -t 2 -u 7 sonda && [ "$sonda" = p ] ) 2> /dev/null; then
    exec 7<> <(:)
    KEYS_FD=7
  fi
  if DC="$DC_STR" OPENBAO_SMOKE_EVIDENCE="$SMOKE_DIR/openbao" OPENBAO_SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" OPENBAO_SMOKE_ADMIN_PASSWORD="$clave" OPENBAO_SMOKE_KEYS_FD="$KEYS_FD" bash scripts/ci/openbao-smoke.sh; then ok "openbao-smoke.sh"; else falla "openbao-smoke.sh"; fi
  # --- S10-X1 (S10-D10, S10-D60): el api, el worker y tools pasan a OpenBao -------------------------------------
  # Orden de docs/operacion/openbao.md §11: respaldo con instantánea, copia de la KEK con `age -p` y su verificación
  # (por pty: age solo lee la frase de una terminal; la frase viaja por el entorno y no se imprime), migrate-provider
  # (--dry-run, MIGRAR por --yes, --verify), `.env` a openbao, api y worker recreados con compose.openbao.yml, web
  # reiniciado (Nginx guarda la IP del api), respaldo nuevo y retire-local-kek. Solo en apex-smoke, sin down -v.
  paso "api, worker y tools en OpenBao: migrate-provider, overlay compose.openbao.yml y retire-local-kek"
  KEKOUT="$PROJECT-kek-out"
  # tools_cli <comando del CLI...>: el servicio `tools` va aquí; quien llama pasa solo el comando (S10-D114).
  tools_cli() { "${DC[@]}" --profile tools run --rm -T tools "$@"; }
  respaldo_nuevo() {
    local s
    s="$("${DC[@]}" run --rm -T backup /opt/backup/run.sh < /dev/null 2>&1 | tr -d '\r')" || { printf '%s\n' "$s" | tail -20 >&2; muere "run.sh falló antes de migrar a OpenBao"; }
    case "$s" in *"listo apex-"*) ;; *) printf '%s\n' "$s" | tail -20 >&2; muere "run.sh no terminó con 'listo' antes de migrar a OpenBao" ;; esac
  }
  # pty_tools <argv JSON>: corre el comando del CLI bajo un pty dentro de tools, con el volumen de la copia de la KEK.
  pty_tools() {
    MSYS_NO_PATHCONV=1 "${DC[@]}" --profile tools run --rm -T --no-deps -v "$KEKOUT:/salida" \
      -v "$(nativa "$ROOT/scripts/ci/prod-smoke-pty.py"):/t/ptyrun.py:ro" -e PTY_FRASE -e PTY_ARGV="$1" \
      --entrypoint python tools /t/ptyrun.py
  }
  respaldo_nuevo
  docker volume rm "$KEKOUT" > /dev/null 2>&1 || true
  X1LOG="$SMOKE_DIR/x1.log"
  : > "$X1LOG"
  # x1 <comando...>: salida al registro 600 del humo; si falla, solo las últimas 5 líneas.
  x1() { "$@" >> "$X1LOG" 2>&1 || { tail -5 "$X1LOG" >&2; return 1; }; }
  docker volume create "$KEKOUT" > /dev/null || muere "no se pudo crear el volumen $KEKOUT"
  # El volumen nuevo nace root:root y tools escribe como 10001 (mismo patrón que apex-smoke-flat-keys).
  MSYS_NO_PATHCONV=1 "${DC[@]}" --profile tools run --rm -T --no-deps --user root --cap-add CHOWN -v "$KEKOUT:/salida" --entrypoint sh tools -c 'chown 10001:10001 /salida' > /dev/null 2>&1 \
    || muere "no se pudo ceder $KEKOUT a 10001"
  PTY_FRASE="$(aleatorio 16)"
  mascara "$PTY_FRASE"
  export PTY_FRASE
  if x1 pty_tools "[\"python\",\"-m\",\"app.cli\",\"export-kek\",\"--out\",\"/salida/kek.age\",\"--as\",\"$ADMIN_EMAIL\"]"; then ok "export-kek (copia de la KEK con age -p)"; else muere "export-kek falló"; fi
  if x1 pty_tools "[\"python\",\"-m\",\"app.cli\",\"verify-kek-backup\",\"/salida/kek.age\",\"--as\",\"$ADMIN_EMAIL\"]"; then ok "verify-kek-backup"; else muere "verify-kek-backup falló"; fi
  unset PTY_FRASE
  x1 tools_cli migrate-provider --dry-run --as "$ADMIN_EMAIL" || muere "migrate-provider --dry-run falló"
  if x1 tools_cli migrate-provider --yes --as "$ADMIN_EMAIL"; then ok "migrate-provider local -> openbao"; else muere "migrate-provider falló"; fi
  if x1 tools_cli migrate-provider --verify --as "$ADMIN_EMAIL"; then ok "migrate-provider --verify"; else muere "migrate-provider --verify falló"; fi
  fijar .env CRYPTO_PROVIDER openbao
  DC+=(-f infra/compose.openbao.yml)
  DC_STR="$DC_STR -f infra/compose.openbao.yml"
  "${DC[@]}" up -d api worker || muere "up -d api worker con compose.openbao.yml falló"
  # Recrear, no reiniciar (S10-D115): deploy_e2e.sh deja `web` montando real-ip.conf desde su árbol temporal, que borra
  # al salir; un `restart` no puede volver a montarlo. Recreado desde este árbol, Nginx toma además la IP nueva del api.
  "${DC[@]}" up -d --no-deps --force-recreate web > /dev/null || muere "recrear web falló"
  for svc in api worker web; do
    if esperar_servicio "$svc" healthy 240; then ok "$svc healthy con el api en OpenBao"; else muere "$svc no llegó a healthy con el api en OpenBao"; fi
  done
  respaldo_nuevo
  if x1 tools_cli retire-local-kek --yes --as "$ADMIN_EMAIL"; then ok "retire-local-kek"; else muere "retire-local-kek falló"; fi
  docker volume rm "$KEKOUT" > /dev/null 2>&1 || true
  # S5-B2 (H-2.3): con el api en CRYPTO_PROVIDER=openbao (compose.openbao.yml) no debe existir kek.bin.
  if [ "$("${DC[@]}" exec -T api printenv CRYPTO_PROVIDER 2>/dev/null | tr -d '\r')" = "openbao" ]; then
    for SVC in api worker; do
      if "${DC[@]}" exec -T "$SVC" test ! -e /run/apex/keys/kek.bin -a ! -e /run/apex/keys/custody/kek.bin; then ok "$SVC sin kek.bin (openbao)"; else falla "$SVC conserva kek.bin con CRYPTO_PROVIDER=openbao"; fi
    done
  else
    echo "  omitida: el api sigue en CRYPTO_PROVIDER=local (sin overlay de openbao); kek.bin se comprueba con él"
  fi
  if DC="$DC_STR" OPS_ENV_FILE="$SMOKE_DIR/.env.ops" OPENBAO_API_SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" OPENBAO_API_SMOKE_ADMIN_PASSWORD="$clave" \
    OPENBAO_API_SMOKE_BASE="$API_BASE" OPENBAO_API_SMOKE_ORIGIN="$API_ORIGIN" OPENBAO_API_SMOKE_CA="$CA_FILE" bash scripts/ci/openbao-api-smoke.sh; then
    ok "openbao-api-smoke.sh (api en OpenBao: alta y reveal de una medida, firma del bus del respaldo y portal)"
  else
    falla "openbao-api-smoke.sh"
  fi
fi

# --- S10-X2 (S10-D3, S10-D54, S10-D95): ensayo de la re-envoltura a ML-KEM-768, en las dos variantes de proveedor ---------------
# Solo apex-smoke y su base *_smoke (rewrap-smoke.sh lo comprueba antes de cualquier rewrap-keys). Con OpenBao recibe por el
# descriptor 7 las llaves de desello para sellar a mitad; nunca pasa la bandera de base real.
if DC="$DC_STR" OPS_ENV_FILE="$SMOKE_DIR/.env.ops" REWRAP_SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" REWRAP_SMOKE_ADMIN_PASSWORD="$clave" \
  REWRAP_SMOKE_BASE="$API_BASE" REWRAP_SMOKE_ORIGIN="$API_ORIGIN" REWRAP_SMOKE_CA="$CA_FILE" REWRAP_SMOKE_KEYS_FD="$KEYS_FD" \
  bash scripts/ci/rewrap-smoke.sh --provider "$PROVIDER"; then
  ok "rewrap-smoke.sh ($PROVIDER: re-envoltura a ML-KEM-768 y vuelta, lecturas, custodia, CBOM y muerte del proceso)"
else
  falla "rewrap-smoke.sh"
fi
# Las llaves de desello ya no hacen falta: se cierra el descriptor para que no lo hereden los procesos siguientes.
exec 7>&- 2> /dev/null || true

# --- TLS híbrido con la CA interna de Caddy (S6-D63, P-TLS) ------------------------------------------------------
if [ "$TLS" -eq 1 ]; then
  # S6-E1: cookie y CORS con el login real (la clave ya cambiada por S6-D117) vía un archivo 600 temporal.
  pw_tls="$(mktemp)"; chmod 600 "$pw_tls"; printf '%s\n' "$clave" > "$pw_tls"
  if TLS_SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" TLS_SMOKE_ADMIN_PASSWORD_FILE="$pw_tls" bash scripts/ci/tls-smoke.sh --dc "${DC[*]}"; then ok "tls-smoke.sh (X25519MLKEM768, HSTS, 308, salud de Caddy, cookie Secure y CORS)"; else falla "tls-smoke.sh"; fi
  rm -f "$pw_tls"; unset pw_tls
fi

if [ "$fallas" -ne 0 ]; then
  echo "prod-smoke: $fallas fallas" >&2
  "${DC[@]}" logs --tail 80 api >&2 || true
  exit 1
fi
echo "prod-smoke: todo en verde"
