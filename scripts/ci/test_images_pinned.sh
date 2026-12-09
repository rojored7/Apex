#!/usr/bin/env bash
# test_images_pinned.sh [raíz]
#
# Imágenes base por digest (S3-D62; deuda L3 de la revisión de Fase 4 del Sprint 2).
# Grep puro, sin Docker. Falla si alguna de estas referencias no va como
# `imagen:tag@sha256:<64 hex>` o si no lleva, en el bloque de comentarios justo encima,
# la fecha de la consulta (AAAA-MM-DD) y el comando de renovación
# (`docker buildx imagetools inspect`):
#   - cada `FROM` de api/Dockerfile y web/Dockerfile;
#   - cada `image:` de infra/compose.yml e infra/compose.dev.yml, salvo las imágenes
#     propias `apex-*:local`;
#   - la imagen de Nginx de scripts/ci/test_nginx_conf.sh (toda mención `nginx:<tag>`);
#   - cada `image:` de .github/workflows/ci.yml (L2 de la revisión de Fase 4 del Sprint 3),
#     y el digest de `postgres:16` de ese archivo debe ser el de infra/compose.yml.
# Rojo S6-W0-4: caddy (compose.yml y CI) y alpine (tls-smoke.sh y CI) por digest con fecha (bloque al final).
# Renovación: docs/RUNBOOK.md, sección 7. Con un argumento, revisa esa raíz en lugar del
# repositorio (para probar el script sobre una copia).
set -euo pipefail

usage() {
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
}
case "${1:-}" in
  -h|--help) usage; exit 0 ;;
esac

ROOT="${1:-$(git rev-parse --show-toplevel)}"
fallas=0
archivos_con_falla=""
ok() { echo "  ok   $1"; }
falla() {
  echo "  FALLA $2"
  fallas=$((fallas + 1))
  case " $archivos_con_falla " in
    *" $1 "*) ;;
    *) archivos_con_falla="$archivos_con_falla $1" ;;
  esac
}

DIGEST_RE='@sha256:[0-9a-f]{64}([^0-9a-f]|$)'
FECHA_RE='20[0-9][0-9]-[01][0-9]-[0-3][0-9]'

# comentario_con_fecha <archivo> <número de línea>: el bloque de líneas de comentario
# contiguas justo encima de la línea lleva una fecha y el comando de renovación.
comentario_con_fecha() {
  local archivo="$1" linea="$2" bloque
  bloque="$(awk -v n="$linea" '
    NR < n { if ($0 ~ /^[[:space:]]*#/) { b = b $0 "\n" } else { b = "" } }
    NR == n { printf "%s", b; exit }
  ' "$archivo")"
  printf '%s' "$bloque" | grep -Eq "$FECHA_RE" && printf '%s' "$bloque" | grep -q 'imagetools inspect'
}

# revisa <archivo relativo> <número de línea> <referencia>
revisa() {
  local rel="$1" n="$2" ref="$3"
  if ! printf '%s' "$ref" | grep -Eq "$DIGEST_RE"; then
    falla "$rel" "$rel:$n $ref sin @sha256:<digest>"
  elif ! comentario_con_fecha "$ROOT/$rel" "$n"; then
    falla "$rel" "$rel:$n $ref sin comentario con fecha y comando de renovación encima"
  else
    ok "$rel:$n ${ref%%@*} por digest con fecha"
  fi
}

existe() {
  if [ -f "$ROOT/$1" ]; then return 0; fi
  falla "$1" "no existe $1"
  return 1
}

for rel in api/Dockerfile web/Dockerfile infra/backup/Dockerfile; do
  existe "$rel" || continue
  vistos=0
  while IFS=: read -r n resto; do
    ref="$(printf '%s' "$resto" | awk '{print $2}')"
    vistos=$((vistos + 1))
    revisa "$rel" "$n" "$ref"
  done < <(grep -nE '^[[:space:]]*FROM[[:space:]]' "$ROOT/$rel" || true)
  [ "$vistos" -gt 0 ] || falla "$rel" "$rel sin ningún FROM"
done

for rel in infra/compose.yml infra/compose.dev.yml infra/compose.e2e.yml .github/workflows/ci.yml; do
  existe "$rel" || continue
  while IFS=: read -r n resto; do
    ref="$(printf '%s' "$resto" | sed -E 's/^[[:space:]]*image:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^["'\'']//; s/["'\'']$//')"
    case "$ref" in
      apex-*:local) continue ;;
    esac
    revisa "$rel" "$n" "$ref"
  done < <(grep -nE '^[[:space:]]*image:' "$ROOT/$rel" || true)
done

rel=scripts/ci/test_nginx_conf.sh
if existe "$rel"; then
  menciones=0
  while IFS=: read -r n resto; do
    sin_sangria="${resto#"${resto%%[![:space:]]*}"}"
    case "$sin_sangria" in
      '#'*) continue ;;
    esac
    while read -r ref; do
      [ -n "$ref" ] || continue
      menciones=$((menciones + 1))
      revisa "$rel" "$n" "$ref"
    done < <(printf '%s\n' "$resto" | grep -oE 'nginx:[A-Za-z0-9._-]+(@sha256:[0-9a-f]+)?' || true)
  done < <(grep -nE 'nginx:[A-Za-z0-9._-]+' "$ROOT/$rel" || true)
  [ "$menciones" -gt 0 ] || falla "$rel" "$rel sin imagen de Nginx"
fi

# digest_postgres <archivo relativo>: el digest de la primera `image: postgres:16@sha256:...`.
digest_postgres() {
  grep -oE 'image:[[:space:]]*postgres:16@sha256:[0-9a-f]{64}' "$ROOT/$1" | head -n 1 | sed 's/.*@//' || true
}

rel=.github/workflows/ci.yml
if [ -f "$ROOT/$rel" ] && [ -f "$ROOT/infra/compose.yml" ]; then
  del_ci="$(digest_postgres "$rel")"
  del_compose="$(digest_postgres infra/compose.yml)"
  if [ -n "$del_ci" ] && [ "$del_ci" = "$del_compose" ]; then
    ok "$rel postgres:16 con el mismo digest de infra/compose.yml"
  else
    falla "$rel" "$rel postgres:16 con un digest distinto del de infra/compose.yml"
  fi
fi

# S5-W0-2 (S5-D10): la imagen de OpenBao va por el digest del índice de openbao/openbao:2.7.2
# (consulta del 2026-11-04, cuaderno de W0-1) en compose.yml y en ci.yml, con fecha y comando de
# renovación encima de cada `image:`. Toda mención de openbao/openbao: lleva ese mismo digest.
OPENBAO_REF='openbao/openbao:2.7.2@sha256:5046911075e137e154ce49ab051502f4ec7cf367d484ae4a4dce665d9b90561f'
for rel in infra/compose.yml .github/workflows/ci.yml; do
  existe "$rel" || continue
  if grep -qF "$OPENBAO_REF" "$ROOT/$rel"; then
    ok "$rel trae $OPENBAO_REF"
  else
    falla "$rel" "$rel sin la imagen $OPENBAO_REF"
  fi
  sueltas="$(grep -n 'openbao/openbao:' "$ROOT/$rel" | grep -vF "$OPENBAO_REF" || true)"
  if [ -z "$sueltas" ]; then
    ok "$rel: toda mención de openbao/openbao: lleva el digest fijado"
  else
    falla "$rel" "$rel con openbao/openbao: sin el digest fijado: $sueltas"
  fi
done
if grep -qE 'docker pull[^#]*openbao/openbao:2\.7\.2@sha256:' "$ROOT/.github/workflows/ci.yml" 2> /dev/null; then
  ok ".github/workflows/ci.yml descarga OpenBao por digest (docker pull)"
else
  falla .github/workflows/ci.yml ".github/workflows/ci.yml sin docker pull de OpenBao por digest"
fi
if grep -qE '^[[:space:]]*image:[[:space:]]*openbao/openbao:2\.7\.2@sha256:' "$ROOT/.github/workflows/ci.yml" 2> /dev/null; then
  ok ".github/workflows/ci.yml con services.openbao.image por digest (S5-D85)"
else
  falla .github/workflows/ci.yml ".github/workflows/ci.yml sin services.openbao.image por digest"
fi

# S5-B4 (S5-D78): Mailpit y el Telegram falso de desarrollo, por digest y solo en compose.dev.yml.
# Su fecha y el comando de renovacion los revisa el bucle de `image:` de arriba.
rel=infra/compose.dev.yml
if [ -f "$ROOT/$rel" ]; then
  if grep -qE '^[[:space:]]*image:[[:space:]]*axllent/mailpit:v?[0-9][^@[:space:]]*@sha256:[0-9a-f]{64}' "$ROOT/$rel"; then
    ok "$rel trae axllent/mailpit por digest"
  else
    falla "$rel" "$rel sin image: axllent/mailpit:<version>@sha256:<digest>"
  fi
  if grep -qE '^[[:space:]]*image:[[:space:]]*python:3\.12-alpine@sha256:[0-9a-f]{64}' "$ROOT/$rel"; then
    ok "$rel trae python:3.12-alpine por digest (telegram-fake)"
  else
    falla "$rel" "$rel sin image: python:3.12-alpine@sha256:<digest> (telegram-fake)"
  fi
fi
for rel in infra/compose.yml infra/compose.openbao.yml; do
  if [ -f "$ROOT/$rel" ] && grep -qE 'mailpit|telegram-fake' "$ROOT/$rel"; then
    falla "$rel" "$rel nombra mailpit o telegram-fake (solo desarrollo)"
  else
    ok "$rel no nombra mailpit ni telegram-fake"
  fi
done


# Rojo S6-W0-4 (S6-D63, D64, D83; paso 27): Caddy y alpine por digest con fecha (consulta del 2026-11-11,
# cuaderno de W0-1). `caddy` va en infra/compose.yml (el bucle de `image:` de arriba ya le exige fecha y
# comando de renovación) y en la CI por `docker pull`; `alpine:3.22` solo en scripts/ci/tls-smoke.sh y en la CI.
CADDY_REF='caddy:2.11.3@sha256:ec18ee54aab3315c22e25f3b2babda73ff8007d39b13b3bd1bfffa2f0444c7d9'
ALPINE_REF='alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f'
rel=infra/compose.yml
if [ -f "$ROOT/$rel" ] && grep -qE "^[[:space:]]*image:[[:space:]]*$CADDY_REF" "$ROOT/$rel"; then
  ok "$rel trae $CADDY_REF"
else
  falla "$rel" "$rel sin image: $CADDY_REF"
fi
for rel in infra/compose.yml infra/compose.dev.yml infra/compose.tls.yml .github/workflows/ci.yml scripts/ci/tls-smoke.sh; do
  [ -f "$ROOT/$rel" ] || continue
  sueltas="$(grep -nE '(^|[^A-Za-z0-9/_-])caddy:[0-9A-Za-z._-]+' "$ROOT/$rel" | grep -vE '^[0-9]+:[[:space:]]*#' | grep -vF "$CADDY_REF" | grep -vE 'caddy:[a-z_]+$' || true)"
  if [ -z "$sueltas" ]; then ok "$rel: toda mención de caddy:<tag> lleva el digest fijado"; else falla "$rel" "$rel con caddy:<tag> sin el digest fijado: $sueltas"; fi
done
rel=scripts/ci/tls-smoke.sh
if existe "$rel"; then
  menciones=0
  while IFS=: read -r n resto; do
    sin_sangria="${resto#"${resto%%[![:space:]]*}"}"
    case "$sin_sangria" in
      '#'*) continue ;;
    esac
    while read -r ref; do
      [ -n "$ref" ] || continue
      menciones=$((menciones + 1))
      if [ "$ref" = "$ALPINE_REF" ]; then revisa "$rel" "$n" "$ref"; else falla "$rel" "$rel:$n $ref no es $ALPINE_REF"; fi
    done < <(printf '%s\n' "$resto" | grep -oE 'alpine:[A-Za-z0-9._-]+(@sha256:[0-9a-f]+)?' || true)
  done < <(grep -nE 'alpine:[A-Za-z0-9._-]+' "$ROOT/$rel" || true)
  [ "$menciones" -gt 0 ] || falla "$rel" "$rel sin imagen alpine:3.22 por digest (S6-D63)"
  if grep -Eq 'openssl=3\.5\.10-r0' "$ROOT/$rel"; then ok "$rel fija openssl=3.5.10-r0 (S6-D83, S10-D124)"; else falla "$rel" "$rel sin apk add openssl=3.5.10-r0 (S6-D83, S10-D124)"; fi
fi
rel=.github/workflows/ci.yml
for par in "caddy:$CADDY_REF" "alpine:$ALPINE_REF"; do
  nombre="${par%%:*}"; ref="${par#*:}"
  if grep -qE "docker pull[^#]*$ref" "$ROOT/$rel" 2> /dev/null; then
    ok "$rel descarga $nombre por digest (docker pull)"
  else
    falla "$rel" "$rel sin docker pull de $ref"
  fi
done
# El job `images` corre tls-smoke.sh con el stack de la CI y con el modo LAN (S6-D63, paso 29).
if grep -qE 'bash scripts/ci/tls-smoke\.sh' "$ROOT/$rel" 2> /dev/null; then ok "$rel corre scripts/ci/tls-smoke.sh"; else falla "$rel" "$rel no corre scripts/ci/tls-smoke.sh"; fi
if grep -qE 'bash scripts/ci/tls-smoke\.sh[^#]*--lan' "$ROOT/$rel" 2> /dev/null; then ok "$rel corre tls-smoke.sh --lan"; else falla "$rel" "$rel no corre tls-smoke.sh --lan"; fi
if grep -qE 'bash infra/caddy/tests/test_caddyfile\.sh' "$ROOT/$rel" 2> /dev/null; then ok "$rel corre infra/caddy/tests/test_caddyfile.sh"; else falla "$rel" "$rel no corre infra/caddy/tests/test_caddyfile.sh"; fi

if [ "$fallas" -gt 0 ]; then
  echo "test_images_pinned: $fallas fallas en$archivos_con_falla"
else
  echo "test_images_pinned: 0 fallas"
fi
[ "$fallas" -eq 0 ]
