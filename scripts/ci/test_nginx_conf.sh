#!/usr/bin/env bash
# test_nginx_conf.sh
#
# Prueba de infra/nginx/ (US-006 T1, US-038 T9, S2-W0-1): `nginx -t` dentro de la imagen
# oficial (default.conf y snippets/ entran por un tar en stdin para no depender de bind
# mounts en Git Bash) y presencia de las directivas que fijan el contrato: 5 MB de
# cuerpo, server_tokens off, X-Forwarded-For sobrescrito con $remote_addr, proxy a
# api:8000 sin URI, fallback del SPA, log sin query strings, cabeceras de seguridad en
# cada location, CSP con nonce y sin unsafe-*, sub_filter del marcador y no-store.
# S2-W0-1: limit_req en /api/v1/auth/ con 429 en envelope, 16k de cuerpo en auth,
# no-store y Pragma en /api/, form-action en las dos CSP, Referrer-Policy por location
# (fuera del snippet común) y una prueba funcional con Nginx real: el access log de
# /restablecer/<token> y de ?q= no contiene el token ni la búsqueda. Fase 4 del Sprint 3 (M3):
# proxy_hide_header de Cache-Control y Pragma y un upstream falso que las manda: una de cada una.
# V10 del Sprint 3 (L-A, S3-D101): 64k de cuerpo en /api/ y en /api/v1/tv/, 128k solo en
# = /api/v1/settings/privacy (policy_text de 20.000 caracteres) y 5m en el server para los
# adjuntos de v0.3; funcional: 60 KB pasan por /api/ y 70 KB dan 413; 100 KB pasan por la
# política de privacidad y 140 KB dan 413.
# S6-W0-2 (S6-D59, D73, D84, E13, E14): location de subida de adjuntos con 6m, @too_large (413 JSON),
# server en 64k y CSP con blob: (bloque «Rojo S6-W0-2» al final).
# Rojo S6-W0-4 (S6-D48, D64, D82, O5, E11): real_ip desde Caddy, map del protocolo, real-ip.conf.in y real-ip.conf,
# sin HSTS en Nginx y funcional con la IP de Caddy y con otra IP (bloque «Rojo S6-W0-4» al final).
# Rojo S8-W0-2 (S8-D18, S8-D32): /tv sin location propio, comentario en location /, log sin consulta y funcional de /tv (bloque «Rojo S8-W0-2» al final).
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
DIR="$ROOT/infra/nginx"
CONF="$DIR/default.conf"
SNIP="$DIR/snippets"
# Imagen de Nginx por digest (2026-10-22, S3-D62; la misma de web/Dockerfile); renovar
# (docs/RUNBOOK.md §7): docker buildx imagetools inspect nginx:stable-alpine --format '{{json .Manifest.Digest}}'
NGINX_IMAGE="nginx:stable-alpine@sha256:47928bf67eb62a1863cb08d9ecb52d3e704304ba614eaee17884204677702951"
fallas=0
ok() { echo "  ok   $1"; }
falla() { echo "  FALLA $1"; fallas=$((fallas + 1)); }

[ -f "$CONF" ] || { echo "  FALLA no existe infra/nginx/default.conf"; exit 1; }
[ -d "$SNIP" ] || { echo "  FALLA no existe infra/nginx/snippets/"; exit 1; }

PREPARA='mkdir -p /tmp/n && tar -x -C /tmp/n && cp /tmp/n/default.conf /etc/nginx/conf.d/default.conf && cp -r /tmp/n/snippets /etc/nginx/snippets'
NGINX_T="$PREPARA && nginx -t"
if tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$NGINX_T" > /dev/null 2>&1; then
  ok "nginx -t acepta la configuración"
else
  falla "nginx -t rechaza la configuración"
  tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$NGINX_T" 2>&1 | tail -5 || true
fi

directiva() { # patrón descripción (busca en default.conf y en los snippets)
  if grep -Eqh "$1" "$CONF" "$SNIP"/*.conf; then ok "$2"; else falla "$2"; fi
}
bloque() { # imprime el cuerpo de "location <arg> {" en default.conf
  awk -v cab="location $1 {" 'index($0, cab) { d=1; next } d && /^\s*}/ { d=0 } d' "$CONF"
}
# S6-W0-2: el tope de 5m del server pasó a 64k y 6m vive solo en el location de la subida (abajo).
directiva '^\s*server_tokens\s+off;' "server_tokens off"
directiva '^\s*proxy_set_header\s+X-Forwarded-For\s+\$remote_addr;' "X-Forwarded-For sobrescrito con \$remote_addr"
directiva '^\s*proxy_set_header\s+X-Request-ID\s+\$request_id;' "X-Request-ID propagado"
directiva '^\s*proxy_pass\s+http://api:8000;' "proxy_pass a api:8000 sin URI (conserva /api/v1/...)"
directiva 'try_files\s+\$uri\s+\$uri/\s+/index\.html;' "fallback del SPA a index.html"
directiva '^\s*log_format\s+apex' "log_format apex propio"
directiva '"uri":"\$uri"' "log_format apex registra \$uri (sin query string)"
if grep -Eqh '\$args|\$request_uri|\$query_string|\$arg_|\$request\b|\$http_authorization|\$http_cookie|\$http_referer' "$CONF" "$SNIP"/*.conf; then falla "el log no debe incluir query strings, Referer ni cabeceras con tokens"; else ok "log sin query strings ni cabeceras sensibles"; fi
if grep -Eqh 'proxy_add_x_forwarded_for' "$CONF" "$SNIP"/*.conf; then falla "proxy_add_x_forwarded_for concatenaría la IP del cliente"; else ok "sin proxy_add_x_forwarded_for"; fi
if grep -Eq '^\s*location[^{]*restablecer' "$CONF"; then falla "no debe existir un location de /restablecer/ (M-3: responde = /index.html)"; else ok "sin location especial de /restablecer/"; fi

# US-038: cabeceras de seguridad comunes. Referrer-Policy sale del snippet (E9).
for h in 'X-Content-Type-Options "nosniff" always' 'X-Frame-Options "DENY" always' 'Permissions-Policy "camera=\(\), microphone=\(\), geolocation=\(\)" always'; do
  if grep -Eq "^\s*add_header\s+$h;" "$SNIP/security-headers.conf"; then ok "snippet: add_header $h"; else falla "snippet sin add_header $h"; fi
done
if grep -Eq '^\s*add_header\s+Referrer-Policy' "$SNIP/security-headers.conf"; then falla "Referrer-Policy debe salir de security-headers.conf (cada location pone la suya)"; else ok "security-headers.conf sin Referrer-Policy"; fi
# Cada location de default.conf incluye el snippet de cabeceras (directo o vía proxy-api).
sin_include="$(awk '
  /^\s*location\b/ { loc=$0; inc=0; next }
  loc && /include\s+snippets\/(security-headers|proxy-api)\.conf;/ { inc=1 }
  loc && /^\s*}/ { if (!inc) print loc; loc="" }
' "$CONF")"
if [ -z "$sin_include" ]; then ok "todos los location incluyen snippets/security-headers.conf"; else falla "location sin cabeceras de seguridad:$sin_include"; fi
grep -q 'include snippets/security-headers.conf;' "$SNIP/proxy-api.conf" && ok "proxy-api.conf incluye las cabeceras" || falla "proxy-api.conf no incluye security-headers.conf"

# Referrer-Policy por location (E4/E9): toda location la declara o incluye proxy-api.conf.
sin_referrer="$(awk '
  /^\s*location\b/ { loc=$0; rp=0; next }
  loc && (/add_header\s+Referrer-Policy/ || /include\s+snippets\/proxy-api\.conf;/) { rp=1 }
  loc && /^\s*}/ { if (!rp) print loc; loc="" }
' "$CONF")"
if [ -z "$sin_referrer" ]; then ok "todos los location declaran Referrer-Policy"; else falla "location sin Referrer-Policy:$sin_referrer"; fi
politica() { # location política
  local p
  p="$(bloque "$1" | sed -n 's/^\s*add_header\s\+Referrer-Policy\s\+"\([^"]*\)".*/\1/p' | head -1)"
  if [ "$p" = "$2" ]; then ok "location $1: Referrer-Policy $2"; else falla "location $1: Referrer-Policy '${p:-<ausente>}' (se esperaba '$2')"; fi
}
politica "= /index.html" "no-referrer"
politica "/" "no-referrer"
politica "/assets/" "strict-origin-when-cross-origin"
politica "/fonts/" "strict-origin-when-cross-origin"
politica "/brand/" "strict-origin-when-cross-origin"
politica "@rate_limited" "strict-origin-when-cross-origin"
if grep -Eq '^\s*add_header\s+Referrer-Policy\s+"strict-origin-when-cross-origin"\s+always;' "$SNIP/proxy-api.conf"; then ok "proxy-api.conf: Referrer-Policy strict-origin-when-cross-origin"; else falla "proxy-api.conf sin Referrer-Policy strict-origin-when-cross-origin"; fi

# S6-W0-2: la CSP del documento (con img-src ... blob:) se comprueba en el bloque de adjuntos, abajo.
directiva "add_header Content-Security-Policy \"default-src 'none'; frame-ancestors 'none'; form-action 'none'\" always;" "CSP mínima en /api/ con form-action 'none'"
if grep -Eqh "unsafe-inline|unsafe-eval" "$CONF" "$SNIP"/*.conf; then falla "la CSP no debe contener unsafe-inline ni unsafe-eval"; else ok "sin unsafe-inline ni unsafe-eval"; fi
directiva "^\s*sub_filter\s+'__CSP_NONCE__'\s+'\\\$request_id';" "sub_filter del marcador __CSP_NONCE__"
directiva '^\s*sub_filter_once\s+off;' "sub_filter_once off"
directiva 'add_header Cache-Control "no-store" always;' "index.html con Cache-Control no-store"
if grep -Eq 'gzip_static\s+on' "$CONF"; then falla "gzip_static on rompería sub_filter"; else ok "sin gzip_static"; fi
if grep -q 'location /api/v1/tv/' "$CONF"; then ok "location /api/v1/tv/ preparado (N-44)"; else falla "falta location /api/v1/tv/ (N-44)"; fi
if grep -q 'COPY infra/nginx/snippets/' "$ROOT/web/Dockerfile"; then ok "web/Dockerfile copia los snippets"; else falla "web/Dockerfile no copia infra/nginx/snippets/"; fi

# L-1: las respuestas del api no se guardan en caché.
if grep -Eq '^\s*add_header\s+Cache-Control\s+"no-store"\s+always;' "$SNIP/proxy-api.conf"; then ok "proxy-api.conf: Cache-Control no-store"; else falla "proxy-api.conf sin Cache-Control no-store"; fi
if grep -Eq '^\s*add_header\s+Pragma\s+"no-cache"\s+always;' "$SNIP/proxy-api.conf"; then ok "proxy-api.conf: Pragma no-cache"; else falla "proxy-api.conf sin Pragma no-cache"; fi

# M-3 / E5: limit_req en /api/v1/auth/ a 60r/m con burst 30 nodelay y 429 en envelope.
directiva '^\s*limit_req_zone\s+\$binary_remote_addr\s+zone=apex_auth:10m\s+rate=60r/m;' "limit_req_zone apex_auth a 60r/m por IP"
auth_loc="$(bloque /api/v1/auth/)"
if grep -Eq '^\s*limit_req\s+zone=apex_auth\s+burst=30\s+nodelay;' <<< "$auth_loc"; then ok "/api/v1/auth/: limit_req burst=30 nodelay"; else falla "/api/v1/auth/ sin limit_req zone=apex_auth burst=30 nodelay"; fi
if grep -Eq '^\s*client_max_body_size\s+16k;' <<< "$auth_loc"; then ok "/api/v1/auth/: client_max_body_size 16k (L-12)"; else falla "/api/v1/auth/ sin client_max_body_size 16k"; fi
if grep -Eq '^\s*error_page\s+429\s+=\s+@rate_limited;' <<< "$auth_loc"; then ok "/api/v1/auth/: error_page 429 = @rate_limited"; else falla "/api/v1/auth/ sin error_page 429 = @rate_limited"; fi
if grep -q 'include snippets/proxy-api.conf;' <<< "$auth_loc"; then ok "/api/v1/auth/ hace proxy al api"; else falla "/api/v1/auth/ no incluye proxy-api.conf"; fi

# L-A de V10 (S3-D101): tope de cuerpo por location del api.
cuerpo_max() { # location tope
  if grep -Eq "^\s*client_max_body_size\s+$2;" <<< "$(bloque "$1")"; then ok "location $1: client_max_body_size $2"; else falla "location $1 sin client_max_body_size $2"; fi
}
cuerpo_max /api/ 64k
cuerpo_max /api/v1/tv/ 64k
cuerpo_max "= /api/v1/settings/privacy" 128k
if grep -q 'include snippets/proxy-api.conf;' <<< "$(bloque "= /api/v1/settings/privacy")"; then ok "= /api/v1/settings/privacy hace proxy al api"; else falla "= /api/v1/settings/privacy no incluye proxy-api.conf"; fi
n_grandes="$(grep -Ec '^\s*client_max_body_size\s+128k;' "$CONF" || true)"
if [ "$n_grandes" = "1" ]; then ok "128k solo en un location"; else falla "client_max_body_size 128k aparece $n_grandes veces (solo la política de privacidad)"; fi
directiva '^\s*limit_req_status\s+429;' "limit_req_status 429"
directiva '^\s*limit_req_log_level\s+warn;' "limit_req_log_level warn (el error_log no registra la línea con query)"
lim_loc="$(bloque @rate_limited)"
if grep -Fq "return 429 '{\"error\":{\"code\":\"rate_limited\",\"message\":\"Demasiados intentos. Espera un momento.\"}}';" <<< "$lim_loc"; then ok "@rate_limited devuelve el envelope rate_limited"; else falla "@rate_limited sin el envelope de error"; fi
if grep -Eq '^\s*add_header\s+Retry-After\s+"60"\s+always;' <<< "$lim_loc"; then ok "@rate_limited con Retry-After 60"; else falla "@rate_limited sin Retry-After 60"; fi
if grep -Eq '^\s*default_type\s+application/json;' <<< "$lim_loc"; then ok "@rate_limited con application/json"; else falla "@rate_limited sin default_type application/json"; fi

# S4B-W0-3 (S4B-D60, M-2): /api/v1/health tiene su propia zona (30r/m por IP, burst 10 nodelay) y el
# 429 sale en el envelope; la zona vive en un snippet (default.conf no define zonas) y NO es apex_auth.
directiva '^\s*limit_req_zone\s+\$binary_remote_addr\s+zone=apex_health:1m\s+rate=30r/m;' "limit_req_zone apex_health a 30r/m por IP (S4B-D60)"
health_loc="$(bloque '= /api/v1/health')"
if [ -n "$health_loc" ]; then ok "existe location = /api/v1/health"; else falla "falta location = /api/v1/health"; fi
if grep -Eq '^\s*limit_req\s+zone=apex_health\s+burst=10\s+nodelay;' <<< "$health_loc"; then ok "/api/v1/health: limit_req zone=apex_health burst=10 nodelay"; else falla "/api/v1/health sin limit_req zone=apex_health burst=10 nodelay"; fi
if grep -Eq '^\s*error_page\s+429\s+=\s+@rate_limited;' <<< "$health_loc"; then ok "/api/v1/health: error_page 429 = @rate_limited (envelope)"; else falla "/api/v1/health sin error_page 429 = @rate_limited"; fi
if grep -q 'include snippets/proxy-api.conf;' <<< "$health_loc"; then ok "/api/v1/health hace proxy al api con las cabeceras comunes"; else falla "/api/v1/health no incluye proxy-api.conf"; fi
if grep -q 'apex_auth' <<< "$health_loc"; then falla "/api/v1/health no debe usar la zona apex_auth"; else ok "/api/v1/health sin limit_req de apex_auth"; fi
cuerpo_max "= /api/v1/health" 64k
n_zonas_health="$(cat "$CONF" "$SNIP"/*.conf | grep -c 'zone=apex_health:' || true)"
if [ "$n_zonas_health" = "1" ]; then ok "la zona apex_health se declara una sola vez"; else falla "la zona apex_health se declara $n_zonas_health veces (se esperaba 1)"; fi
if [ -f "$SNIP/health-zone.conf" ] || grep -Eq 'zone=apex_health:' "$SNIP"/*.conf; then ok "la zona apex_health vive en snippets/ (default.conf no define zonas)"; else falla "la zona apex_health debe vivir en un snippet de snippets/"; fi

# V4 del Sprint 2 (perfil E2E del borde): la zona de limit_req vive en snippets/auth-zone.conf,
# incluida en el contexto http por default.conf; la imagen lleva la de producción (60r/m) y
# solo infra/compose.e2e.yml monta encima infra/nginx/e2e/auth-zone.conf (fuera de snippets/,
# así que nunca entra en la imagen) con un tope alto para las specs del proyecto stack.
E2E_ZONE="$DIR/e2e/auth-zone.conf"
if grep -Eq '^include\s+snippets/auth-zone\.conf;' "$CONF"; then ok "default.conf incluye snippets/auth-zone.conf en el contexto http"; else falla "default.conf no incluye snippets/auth-zone.conf fuera de server"; fi
if grep -Eq '^\s*limit_req_zone\s+\$binary_remote_addr\s+zone=apex_auth:10m\s+rate=60r/m;' "$SNIP/auth-zone.conf" 2>/dev/null; then ok "snippets/auth-zone.conf: apex_auth a 60r/m (producción)"; else falla "snippets/auth-zone.conf sin limit_req_zone apex_auth a 60r/m"; fi
if grep -Eq 'limit_req_zone' "$CONF"; then falla "default.conf repite limit_req_zone (debe vivir solo en snippets/auth-zone.conf)"; else ok "default.conf sin limit_req_zone propia"; fi
if [ -f "$E2E_ZONE" ] && grep -Eq '^\s*limit_req_zone\s+\$binary_remote_addr\s+zone=apex_auth:10m\s+rate=[0-9]+r/m;' "$E2E_ZONE" && ! grep -Eq 'rate=60r/m' "$E2E_ZONE"; then ok "e2e/auth-zone.conf: misma zona apex_auth con otro tope"; else falla "infra/nginx/e2e/auth-zone.conf ausente o sin la zona apex_auth con un tope distinto de 60r/m"; fi
if grep -q 'infra/nginx/e2e' "$ROOT/web/Dockerfile"; then falla "web/Dockerfile copia infra/nginx/e2e (el perfil E2E no puede entrar en la imagen)"; else ok "web/Dockerfile no copia infra/nginx/e2e"; fi
NGINX_T_E2E="$PREPARA && cp /tmp/n/e2e/auth-zone.conf /etc/nginx/snippets/auth-zone.conf && nginx -t"
if [ -f "$E2E_ZONE" ] && tar -C "$DIR" -c default.conf snippets e2e | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$NGINX_T_E2E" > /dev/null 2>&1; then ok "nginx -t acepta la configuración con el perfil E2E del borde"; else falla "nginx -t rechaza la configuración con e2e/auth-zone.conf"; fi

# Prueba funcional con Nginx real (el api resuelve a 127.0.0.1:8000, cerrado: el proxy da
# 502, lo que basta para el log y el limitador). El token y la búsqueda no llegan al log.
TOKEN="TOKENPRUEBA${RANDOM}$$"
BUSQUEDA="BUSCADO${RANDOM}$$"
FUNCIONAL="$PREPARA && nginx && sleep 0.3"
FUNCIONAL+=" && curl -s -D - -o /dev/null http://127.0.0.1/restablecer/$TOKEN | sed 's/^/HDR /'"
FUNCIONAL+=" && curl -s -o /dev/null http://127.0.0.1/socios?q=$BUSQUEDA"
FUNCIONAL+=" && curl -s -o /dev/null http://127.0.0.1/api/v1/members?q=$BUSQUEDA"
FUNCIONAL+=" && head -c 20000 /dev/zero | curl -s -o /dev/null -w 'BIG %{http_code}\n' -X POST --data-binary @- http://127.0.0.1/api/v1/auth/forgot"
FUNCIONAL+=" && head -c 60000 /dev/zero | curl -s -o /dev/null -w 'API60 %{http_code}\n' -X POST --data-binary @- http://127.0.0.1/api/v1/members"
FUNCIONAL+=" && head -c 70000 /dev/zero | curl -s -o /dev/null -w 'API70 %{http_code}\n' -X POST --data-binary @- http://127.0.0.1/api/v1/members"
FUNCIONAL+=" && head -c 100000 /dev/zero | curl -s -o /dev/null -w 'PRIV100 %{http_code}\n' -X PATCH --data-binary @- http://127.0.0.1/api/v1/settings/privacy"
FUNCIONAL+=" && head -c 140000 /dev/zero | curl -s -o /dev/null -w 'PRIV140 %{http_code}\n' -X PATCH --data-binary @- http://127.0.0.1/api/v1/settings/privacy"
FUNCIONAL+=" && for i in \$(seq 1 45); do curl -s -o /dev/null -w 'CODE %{http_code}\n' -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1/api/v1/auth/login; done"
FUNCIONAL+=" && curl -s -D - -o /tmp/b429 -X POST -d '{}' http://127.0.0.1/api/v1/auth/login | sed 's/^/H429 /' && sed 's/^/B429 /' /tmp/b429 && echo"
FUNCIONAL+=" && for i in \$(seq 1 45); do curl -s -o /dev/null -w 'HCODE %{http_code}\n' http://127.0.0.1/api/v1/health; done"
FUNCIONAL+=" && curl -s -D - -o /tmp/h429 http://127.0.0.1/api/v1/health | sed 's/^/HH429 /' && sed 's/^/HB429 /' /tmp/h429 && echo"
FUNCIONAL+=" && sleep 0.3 && nginx -s quit; sleep 0.3"
salida="$(tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$FUNCIONAL" 2>&1 | tr -d '\r' || true)"
if grep -q '"uri":"/index.html"' <<< "$salida"; then ok "funcional: /restablecer/<token> queda en el log como /index.html"; else falla "funcional: no apareció la línea de /restablecer/ en el access log"; fi
if grep -q "$TOKEN" <<< "$salida"; then falla "funcional: el token de /restablecer/ aparece en el log"; else ok "funcional: el token de /restablecer/ no aparece en el log"; fi
if grep -q "$BUSQUEDA" <<< "$salida"; then falla "funcional: el parámetro q aparece en el log"; else ok "funcional: el parámetro q no aparece en el log (ni del SPA ni de /api/)"; fi
if grep -qi '^HDR Referrer-Policy: no-referrer$' <<< "$salida"; then ok "funcional: /restablecer/<token> responde con Referrer-Policy no-referrer"; else falla "funcional: /restablecer/<token> sin Referrer-Policy no-referrer"; fi
n429="$(grep -c '^CODE 429$' <<< "$salida" || true)"
npass="$(grep -c '^CODE 502$' <<< "$salida" || true)"
if [ "$n429" -ge 1 ] && [ "$npass" -ge 31 ]; then ok "funcional: 45 POST a /auth/login: $npass pasan (burst 30) y $n429 reciben 429"; else falla "funcional: ráfaga a /auth/login con $npass pasados y $n429 con 429 (se esperaba >= 31 y >= 1)"; fi
if grep -Fq 'B429 {"error":{"code":"rate_limited","message":"Demasiados intentos. Espera un momento."}}' <<< "$salida"; then ok "funcional: el 429 de Nginx lleva el envelope"; else falla "funcional: el 429 de Nginx no lleva el envelope"; fi
if grep -qi '^H429 Retry-After: 60$' <<< "$salida" && grep -qi '^H429 Content-Type: application/json' <<< "$salida"; then ok "funcional: el 429 lleva Retry-After 60 y application/json"; else falla "funcional: el 429 sin Retry-After 60 o sin application/json"; fi
if grep -qi '^H429 Cache-Control: no-store$' <<< "$salida"; then ok "funcional: el 429 lleva Cache-Control no-store"; else falla "funcional: el 429 sin Cache-Control no-store"; fi

# S4B-D60: 45 GET seguidos a /api/v1/health: pasan las ráfagas (502 con el upstream cerrado) y el resto 429.
nh429="$(grep -c '^HCODE 429$' <<< "$salida" || true)"
nhpass="$(grep -c '^HCODE 502$' <<< "$salida" || true)"
if [ "$nh429" -ge 1 ] && [ "$nhpass" -ge 10 ]; then ok "funcional: 45 GET a /api/v1/health: $nhpass pasan (burst 10) y $nh429 reciben 429"; else falla "funcional: ráfaga a /api/v1/health con $nhpass pasados y $nh429 con 429 (se esperaba >= 10 y >= 1)"; fi
if grep -Fq 'HB429 {"error":{"code":"rate_limited","message":"Demasiados intentos. Espera un momento."}}' <<< "$salida"; then ok "funcional: el 429 de /api/v1/health lleva el envelope"; else falla "funcional: el 429 de /api/v1/health no lleva el envelope"; fi
if grep -qi '^HH429 Retry-After: 60$' <<< "$salida" && grep -qi '^HH429 Cache-Control: no-store$' <<< "$salida"; then ok "funcional: el 429 de /api/v1/health lleva Retry-After y no-store"; else falla "funcional: el 429 de /api/v1/health sin Retry-After 60 o sin no-store"; fi

codigo_de() { grep "^$1 " <<< "$salida" | awk '{print $2}' || true; }
for par in "API60 502" "API70 413" "PRIV100 502" "PRIV140 413"; do
  read -r nombre esperado <<< "$par"
  if [ "$(codigo_de "$nombre")" = "$esperado" ]; then ok "funcional: $nombre responde $esperado (L-A de V10)"; else falla "funcional: $nombre respondió '$(codigo_de "$nombre")' (se esperaba $esperado)"; fi
done

if grep -q '^BIG 413$' <<< "$salida"; then ok "funcional: 20 KB a /api/v1/auth/ devuelve 413 sin llegar al api (L-12)"; else falla "funcional: 20 KB a /api/v1/auth/ respondió '$(grep '^BIG' <<< "$salida" || true)' (se esperaba 413)"; fi

# M3 de la revisión de Fase 4 del Sprint 3: el api ya manda `Cache-Control: no-store` y
# `Pragma: no-cache` (core/http.py y el 503 `busy`) y `add_header` agrega, no reemplaza. Con
# `proxy_hide_header` antes de los `add_header`, la respuesta lleva UNA sola de cada una.
# Estático: las dos directivas existen y van antes de sus `add_header` en proxy-api.conf.
orden_hide() { # cabecera
  awk -v h="$1" '
    $0 ~ "^[[:space:]]*proxy_hide_header[[:space:]]+" h ";" && !add { hide=1 }
    $0 ~ "^[[:space:]]*add_header[[:space:]]+" h "[[:space:]]" { add=1 }
    END { exit !(hide && add) }
  ' "$SNIP/proxy-api.conf"
}
for h in Cache-Control Pragma; do
  if orden_hide "$h"; then ok "proxy-api.conf: proxy_hide_header $h antes de su add_header"; else falla "proxy-api.conf sin proxy_hide_header $h antes de add_header $h"; fi
done
# Funcional: un upstream falso en 127.0.0.1:8000 (el `api` de --add-host) que manda las dos
# cabeceras; por /api/ la respuesta debe llevar exactamente una de cada una.
FALSO="$(mktemp -d)"
cat > "$FALSO/upstream-falso.conf" <<'CONF'
server {
    listen 127.0.0.1:8000;
    location / {
        add_header Cache-Control "no-store" always;
        add_header Pragma "no-cache" always;
        default_type application/json;
        return 200 '{}';
    }
}
CONF
CON_FALSO="$PREPARA && cp /tmp/n/upstream-falso.conf /etc/nginx/conf.d/upstream-falso.conf && nginx && sleep 0.3"
CON_FALSO+=" && curl -s -D - -o /dev/null http://127.0.0.1/api/v1/health | sed 's/^/UPS /'"
CON_FALSO+=" && nginx -s quit; sleep 0.3"
salida_falso="$(tar -c -C "$DIR" default.conf snippets -C "$FALSO" upstream-falso.conf | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$CON_FALSO" 2>&1 | tr -d '\r' || true)"
rm -rf "$FALSO"
n_cc="$(grep -ci '^UPS Cache-Control:' <<< "$salida_falso" || true)"
n_pr="$(grep -ci '^UPS Pragma:' <<< "$salida_falso" || true)"
if grep -q '^UPS HTTP/1.1 200' <<< "$salida_falso" && [ "$n_cc" = "1" ] && [ "$n_pr" = "1" ]; then ok "funcional: /api/ con upstream que manda no-store responde una sola Cache-Control y un solo Pragma"; else falla "funcional: /api/ con upstream que manda no-store dio $n_cc Cache-Control y $n_pr Pragma (se esperaba 1 y 1)"; fi

# --- Rojo S6-W0-2 (S6-D59, S6-D73, S6-D84, E13, E14, S3-D101): subida de adjuntos de hasta 6m ---------
# Solo el location de la subida admite 6m; el resto de /api/ sigue en 64k y el server baja de 5m a
# 64k. `@too_large` responde 413 con el envelope del api, sin eco del cuerpo ni de la query. La CSP
# del documento suma `blob:` a img-src (la vista previa de la foto antes de subirla) y nada más.
UUID_RE='[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
UPLOAD_LOC="~ \"^/api/v1/members/${UUID_RE}/attachments$\""
upload_loc="$(bloque "$UPLOAD_LOC")"
if [ -n "$upload_loc" ]; then ok "existe el location regex de la subida de adjuntos (anclado, con UUID en minúsculas)"; else falla "falta location ~ ^/api/v1/members/<uuid>/attachments\$ (anclado)"; fi
linea_subida="$(grep -nF "location $UPLOAD_LOC {" "$CONF" | head -1 | cut -d: -f1 || true)"
linea_api="$(grep -nE '^\s*location /api/ \{' "$CONF" | head -1 | cut -d: -f1 || true)"
if [ -n "$linea_subida" ] && [ -n "$linea_api" ] && [ "$linea_subida" -lt "$linea_api" ]; then ok "el location de la subida va antes de location /api/"; else falla "el location de la subida debe ir antes de location /api/ (líneas '${linea_subida:-<ausente>}' y '${linea_api:-<ausente>}')"; fi
cuerpo_max "$UPLOAD_LOC" 6m
if grep -Eq '^\s*error_page\s+413\s+=\s+@too_large;' <<< "$upload_loc"; then ok "subida: error_page 413 = @too_large"; else falla "subida sin error_page 413 = @too_large"; fi
if grep -Eq '^\s*limit_req\s+zone=[A-Za-z_]+' <<< "$upload_loc"; then ok "subida: limit_req con una zona"; else falla "subida sin limit_req (como el resto de las rutas con tope por IP)"; fi
zona_subida="$(sed -n 's/^\s*limit_req\s\+zone=\([A-Za-z_]*\).*/\1/p' <<< "$upload_loc" | head -1)"
if [ -n "$zona_subida" ] && cat "$CONF" "$SNIP"/*.conf | grep -Eq "^\s*limit_req_zone\s+.*zone=${zona_subida}:"; then ok "subida: la zona $zona_subida está declarada en snippets/"; else falla "subida: la zona de limit_req '${zona_subida:-<ausente>}' no está declarada con limit_req_zone"; fi
if grep -q 'include snippets/proxy-api.conf;' <<< "$upload_loc"; then ok "subida: include snippets/proxy-api.conf"; else falla "subida sin include snippets/proxy-api.conf"; fi
# Revisión de seguridad de S6-W0-2: concurrencia por IP y tiempo máximo del cuerpo en la subida anónima.
if grep -Eq '^\s*limit_conn\s+apex_upload_conn\s+[1-4];' <<< "$upload_loc"; then ok "subida: limit_conn apex_upload_conn (1 a 4 por IP)"; else falla "subida sin limit_conn apex_upload_conn N (N de 1 a 4)"; fi
if grep -Eq '^\s*limit_conn_status\s+429;' <<< "$upload_loc"; then ok "subida: limit_conn_status 429"; else falla "subida sin limit_conn_status 429"; fi
if cat "$SNIP"/*.conf | grep -Eq '^\s*limit_conn_zone\s+\$binary_remote_addr\s+zone=apex_upload_conn:'; then ok "subida: zona apex_upload_conn declarada en snippets/"; else falla "falta limit_conn_zone apex_upload_conn en snippets/"; fi
if grep -Eq '^\s*client_body_timeout\s+(1[0-9]|[1-9]|2[0-9]|30)s;' <<< "$upload_loc"; then ok "subida: client_body_timeout de 1 a 30 s"; else falla "subida sin client_body_timeout (1 a 30 s)"; fi
api_loc="$(bloque "/api/")"
if grep -Eq '^\s*error_page\s+413\s+=\s+@too_large;' <<< "$api_loc"; then ok "/api/: error_page 413 = @too_large (el 413 de 64k también sale en el envelope)"; else falla "/api/ sin error_page 413 = @too_large"; fi
# Las cabeceras de seguridad llegan por proxy-api.conf (que las incluye); incluirlas también aquí las duplicaría.
if grep -q 'include snippets/proxy-api.conf;' <<< "$upload_loc" && ! grep -q 'include snippets/security-headers.conf;' <<< "$upload_loc"; then ok "subida: cabeceras por proxy-api.conf sin duplicar"; else falla "subida: debe incluir proxy-api.conf y no security-headers.conf directo"; fi
n_6m="$(grep -Ec '^\s*client_max_body_size\s+6m;' "$CONF" || true)"
if [ "$n_6m" = "1" ]; then ok "6m solo en un location (la subida)"; else falla "client_max_body_size 6m aparece $n_6m veces (solo la subida)"; fi
if grep -Eq '^\s*client_max_body_size\s+5m;' "$CONF"; then falla "client_max_body_size 5m ya no debe existir (el server baja a 64k, la subida lleva 6m)"; else ok "sin client_max_body_size 5m"; fi
tope_server="$(awk '/^server \{/ { s=1; next } s && /^    location/ { exit } s && /client_max_body_size/ { gsub(/[ ;]+/, " "); print $2 }' "$CONF")"
if [ "$tope_server" = "64k" ]; then ok "el server baja client_max_body_size a 64k"; else falla "client_max_body_size del server es '${tope_server:-<ausente>}' (se esperaba 64k)"; fi

too_large="$(bloque @too_large)"
if [ -n "$too_large" ]; then ok "existe location @too_large"; else falla "falta location @too_large"; fi
if grep -Fq "return 413 '{\"error\":{\"code\":\"file_too_large\"," <<< "$too_large" && grep -Fq '"field":"file"' <<< "$too_large"; then ok "@too_large devuelve el envelope file_too_large con field file"; else falla "@too_large sin el envelope {\"error\":{\"code\":\"file_too_large\",...,\"field\":\"file\"}}"; fi
if grep -Eq '^\s*default_type\s+application/json;' <<< "$too_large"; then ok "@too_large con application/json"; else falla "@too_large sin default_type application/json"; fi
if grep -q 'include snippets/security-headers.conf;' <<< "$too_large" && grep -Eq '^\s*add_header\s+Cache-Control\s+"no-store"\s+always;' <<< "$too_large"; then ok "@too_large con cabeceras de seguridad y no-store"; else falla "@too_large sin security-headers.conf o sin Cache-Control no-store"; fi
if grep -Eq '\$request_body|\$args|\$arg_|\$request_uri|\$query_string|\$http_' <<< "$too_large"; then falla "@too_large no debe hacer eco del cuerpo, de la query ni de cabeceras del cliente"; else ok "@too_large sin eco del cuerpo ni de la query"; fi
politica "@too_large" "strict-origin-when-cross-origin"
indice="$(bloque "= /index.html")"
if grep -Fq "img-src 'self' data: blob:;" <<< "$indice"; then ok "CSP del documento: img-src 'self' data: blob:"; else falla "CSP de = /index.html sin img-src 'self' data: blob:"; fi
if grep -Fq "img-src 'self' data:;" <<< "$indice"; then falla "CSP de = /index.html conserva el img-src viejo sin blob:"; fi
n_blob="$(cat "$CONF" "$SNIP"/*.conf | grep -v '^[[:space:]]*#' | grep -c 'blob:' || true)"
if [ "$n_blob" = "1" ]; then ok "blob: aparece una sola vez (solo img-src del documento)"; else falla "blob: aparece $n_blob veces (solo img-src de = /index.html)"; fi
if grep -Fq "script-src 'self' 'nonce-\$request_id'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'" <<< "$indice"; then ok "CSP del documento: el resto de las directivas no cambia"; else falla "CSP del documento cambió algo más que img-src"; fi

# Funcional con Nginx real y un upstream falso que contesta 200 a todo: 200 = la petición PASÓ Nginx
# (el api decide); 413 = la cortó Nginx. Los cuerpos son ceros generados dentro del contenedor.
FALSO_ADJ="$(mktemp -d)"
cat > "$FALSO_ADJ/upstream-falso.conf" <<'CONF'
server {
    listen 127.0.0.1:8000;
    client_max_body_size 64m;
    location / {
        default_type application/json;
        return 200 '{}';
    }
}
CONF
cat > "$FALSO_ADJ/adjuntos.sh" <<'ADJ'
U=11111111-2222-3333-4444-555555555555
post() { # <etiqueta> <bytes> <ruta>
  head -c "$2" /dev/zero | curl -s -o /dev/null -w "$1 %{http_code}\n" -X POST -H 'Content-Type: image/jpeg' --data-binary @- "http://127.0.0.1$3"
}
post ADJ5242880 5242880 "/api/v1/members/$U/attachments?kind=photo"
post ADJ5242881 5242881 "/api/v1/members/$U/attachments?kind=photo"
post ADJ6300000 6300000 "/api/v1/members/$U/attachments?kind=photo"
post MEM100K 100000 "/api/v1/members"
post MEM70K 70000 "/api/v1/members/$U"
post SUFIJO100K 100000 "/api/v1/members/$U/attachments/extra"
post SIN_UUID100K 100000 "/api/v1/members/no-es-un-uuid/attachments"
post MAYUS100K 100000 "/api/v1/members/AAAAAAAA-2222-3333-4444-555555555555/attachments"
post FOTO100K 100000 "/api/v1/members/$U/attachments?kind=photo"
post PRIV140K 140000 "/api/v1/settings/privacy"
head -c 6300000 /dev/zero | curl -s -D - -o /tmp/b413 -X POST --data-binary @- "http://127.0.0.1/api/v1/members/$U/attachments?kind=photo&secreto=BUSQ" | sed 's/^/H413 /'
sed 's/^/B413 /' /tmp/b413; echo
ADJ
CON_ADJ="$PREPARA && cp /tmp/n/upstream-falso.conf /etc/nginx/conf.d/upstream-falso.conf && nginx && sleep 0.3 && sh /tmp/n/adjuntos.sh; nginx -s quit; sleep 0.3"
salida_adj="$(tar -c -C "$DIR" default.conf snippets -C "$FALSO_ADJ" upstream-falso.conf adjuntos.sh | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$CON_ADJ" 2>&1 | tr -d '\r' || true)"
rm -rf "$FALSO_ADJ"
codigo_adj() { grep "^$1 " <<< "$salida_adj" | awk '{print $2}' || true; }
for par in "ADJ5242880 200" "ADJ5242881 200" "ADJ6300000 413" "FOTO100K 200" "MEM100K 413" "MEM70K 413" "SUFIJO100K 413" "SIN_UUID100K 413" "MAYUS100K 413" "PRIV140K 413"; do
  read -r nombre esperado <<< "$par"
  if [ "$(codigo_adj "$nombre")" = "$esperado" ]; then ok "funcional: $nombre responde $esperado"; else falla "funcional: $nombre respondió '$(codigo_adj "$nombre")' (se esperaba $esperado)"; fi
done
if grep -Fq 'B413 {"error":{"code":"file_too_large",' <<< "$salida_adj" && grep -Fq '"field":"file"' <<< "$salida_adj"; then ok "funcional: el 413 de 6.300.000 bytes lleva el envelope file_too_large"; else falla "funcional: el 413 de la subida no lleva el envelope file_too_large"; fi
if grep -qi '^H413 Content-Type: application/json' <<< "$salida_adj"; then ok "funcional: el 413 de la subida es application/json"; else falla "funcional: el 413 de la subida no es application/json"; fi
if grep -qi '^H413 Cache-Control: no-store' <<< "$salida_adj"; then ok "funcional: el 413 de la subida lleva Cache-Control no-store"; else falla "funcional: el 413 de la subida sin Cache-Control no-store"; fi
if grep -q 'BUSQ' <<< "$salida_adj"; then falla "funcional: el 413 hace eco de la query"; else ok "funcional: el 413 no hace eco de la query"; fi


# --- Rojo S6-W0-4 (S6-D48, D64, D82, O5, E11, M-7a, M-7b; riesgo 4 del impacto) -------------------------
# Nginx detrás de Caddy: `real_ip` solo desde la IP de Caddy (/32), `map` del protocolo sobre el par TCP
# real ($realip_remote_addr), proxy-api.conf con X-Forwarded-Proto $apex_proto, HSTS solo en Caddy y el
# snippet real-ip.conf versionado igual a su plantilla renderizada con la IP por defecto (S6-D82, O5).
RIP_IN="$SNIP/real-ip.conf.in"
RIP="$SNIP/real-ip.conf"
CADDY_IP_DEFECTO="172.30.0.11"
if [ -f "$RIP_IN" ] && grep -q '__APEX_CADDY_IP__' "$RIP_IN"; then ok "real-ip.conf.in existe y trae el marcador __APEX_CADDY_IP__"; else falla "falta snippets/real-ip.conf.in con el marcador __APEX_CADDY_IP__"; fi
if [ -f "$RIP" ]; then ok "real-ip.conf (renderizado por defecto) existe y se hornea con la imagen"; else falla "falta snippets/real-ip.conf"; fi
if [ -f "$RIP_IN" ] && [ -f "$RIP" ] && [ "$(sed "s/__APEX_CADDY_IP__/$CADDY_IP_DEFECTO/g" "$RIP_IN")" = "$(cat "$RIP")" ]; then ok "real-ip.conf es real-ip.conf.in renderizado con $CADDY_IP_DEFECTO (O5)"; else falla "real-ip.conf no es real-ip.conf.in con __APEX_CADDY_IP__ sustituido por $CADDY_IP_DEFECTO"; fi
if [ -f "$RIP" ] && grep -Eq "^\s*set_real_ip_from\s+${CADDY_IP_DEFECTO//./\\.}/32;" "$RIP" && [ "$(grep -Ec '^\s*set_real_ip_from\s' "$RIP")" = "1" ]; then ok "real-ip.conf: un solo set_real_ip_from con la IP de Caddy y /32"; else falla "real-ip.conf sin un único set_real_ip_from ${CADDY_IP_DEFECTO}/32"; fi
if [ -f "$RIP" ] && grep -Eq '^\s*real_ip_header\s+X-Forwarded-For;' "$RIP"; then ok "real-ip.conf: real_ip_header X-Forwarded-For"; else falla "real-ip.conf sin real_ip_header X-Forwarded-For"; fi
if [ -f "$RIP" ] && grep -Eq '^\s*real_ip_recursive\s+off;' "$RIP"; then ok "real-ip.conf: real_ip_recursive off"; else falla "real-ip.conf sin real_ip_recursive off"; fi
if [ "$(grep -Ec '^\s*include\s+snippets/real-ip\.conf;' "$CONF")" = "1" ]; then ok "default.conf incluye snippets/real-ip.conf una vez"; else falla "default.conf no incluye snippets/real-ip.conf exactamente una vez"; fi
linea_server="$(grep -nE '^server \{' "$CONF" | head -1 | cut -d: -f1 || true)"
linea_ri="$(grep -nE '^\s*include\s+snippets/real-ip\.conf;' "$CONF" | head -1 | cut -d: -f1 || true)"
linea_lim="$(grep -nE '^\s*limit_req\s' "$CONF" | head -1 | cut -d: -f1 || true)"
if [ -n "$linea_server" ] && [ -n "$linea_ri" ] && [ -n "$linea_lim" ] && [ "$linea_ri" -lt "$linea_server" ] && [ "$linea_server" -lt "$linea_lim" ]; then ok "real-ip.conf va en el contexto http, antes del server y de todo limit_req (M-7a, S6-D97)"; else falla "real_ip debe incluirse dentro de server y antes del primer limit_req (líneas server=${linea_server:-?} real-ip=${linea_ri:-?} limit_req=${linea_lim:-?})"; fi
mapa="$(awk '/^map[[:space:]]+\$realip_remote_addr[[:space:]]+\$apex_proto[[:space:]]*\{/ { d=1; next } d && /^\}/ { d=0 } d' "$RIP")"
if grep -Eq '^map\s+\$realip_remote_addr\s+\$apex_proto\s*\{' "$RIP"; then ok "real-ip.conf: map \$realip_remote_addr \$apex_proto (el par TCP real, no el X-Forwarded-For)"; else falla "default.conf sin map \$realip_remote_addr \$apex_proto"; fi
if grep -Eq "^map[[:space:]]" "$CONF"; then falla "default.conf conserva un map (viven en real-ip.conf, S6-D97)"; else ok "default.conf sin map del protocolo (S6-D97)"; fi
if grep -Eq "^[[:space:]]*172[.]30[.]0[.]11[[:space:]]+[$]apex_xfp;" "$RIP"; then ok "map apex_proto: la IP de Caddy lleva a apex_xfp"; else falla "map apex_proto sin <ip de Caddy> apex_xfp"; fi
if grep -Eq '^\s*default\s+http;' <<< "$mapa"; then ok "map \$apex_proto: http por omisión"; else falla "map \$apex_proto sin default http"; fi
if grep -Eq 'https' <<< "$mapa" || grep -Eq '^map\s+\$http_x_forwarded_proto\s+\$[a-z_]+\s*\{' "$RIP"; then ok "el valor https del map se condiciona a la cabecera exacta X-Forwarded-Proto"; else falla "el map no entrega https"; fi
if grep -Evh '^\s*#' "$CONF" "$SNIP"/*.conf | grep -q 'http_x_forwarded_proto'; then ok "se lee \$http_x_forwarded_proto (solo se confía si el par es Caddy)"; else falla "nadie lee \$http_x_forwarded_proto"; fi
if grep -Eq '^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$apex_proto;' "$SNIP/proxy-api.conf"; then ok "proxy-api.conf: X-Forwarded-Proto \$apex_proto"; else falla "proxy-api.conf sin proxy_set_header X-Forwarded-Proto \$apex_proto"; fi
if grep -Eq '^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$scheme;' "$SNIP/proxy-api.conf"; then falla "proxy-api.conf conserva X-Forwarded-Proto \$scheme (siempre http detrás de Caddy)"; else ok "proxy-api.conf sin X-Forwarded-Proto \$scheme"; fi
if grep -Eq '^\s*proxy_set_header\s+X-Forwarded-For\s+\$remote_addr;' "$SNIP/proxy-api.conf"; then ok "proxy-api.conf: X-Forwarded-For \$remote_addr (ya es la IP real tras real_ip)"; else falla "proxy-api.conf sin X-Forwarded-For \$remote_addr"; fi
if grep -rEiq 'strict-transport-security' "$DIR"; then falla "HSTS en infra/nginx/ (solo lo pone Caddy, M-8)"; else ok "sin HSTS en infra/nginx/ (M-8)"; fi
NGINX_T_RIP="$PREPARA && nginx -t"
if tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$NGINX_T_RIP" > /dev/null 2>&1 && [ -f "$RIP" ]; then ok "nginx -t acepta la configuración con real-ip.conf"; else falla "nginx -t rechaza la configuración con real-ip.conf (o falta el archivo)"; fi

# Funcional con Nginx real y un upstream falso que devuelve lo que recibió. Caso A: el par TCP (127.0.0.1)
# ES Caddy (el contenedor sustituye la IP por defecto por 127.0.0.1 en la configuración). Caso B: la
# configuración tal cual (el par NO es Caddy).
FALSO_RIP="$(mktemp -d)"
cat > "$FALSO_RIP/upstream-falso.conf" <<'CONF'
server {
    listen 127.0.0.1:8000;
    location / {
        default_type text/plain;
        return 200 "XFF=$http_x_forwarded_for PROTO=$http_x_forwarded_proto";
    }
}
CONF
cat > "$FALSO_RIP/realip.sh" <<'RIPSH'
q() { # etiqueta -- argumentos de curl
  etiqueta="$1"; shift
  r="$(curl -s "$@" http://127.0.0.1/api/v1/members)"; printf '%s %s\n' "$etiqueta" "$r"
}
q T1 -H 'X-Forwarded-For: 203.0.113.9' -H 'X-Forwarded-Proto: https'
q T2 -H 'X-Forwarded-For: 6.6.6.6, 203.0.113.9' -H 'X-Forwarded-Proto: https'
q T3 -H 'X-Forwarded-For: 203.0.113.9' -H 'X-Forwarded-Proto: http'
q T4 -H 'X-Forwarded-For: 203.0.113.9'
q T5 -H 'X-Forwarded-For: 203.0.113.9' -H 'X-Forwarded-Proto: javascript:alert(1)'
q T6
for i in $(seq 1 45); do
  curl -s -o /dev/null -w 'RL9 %{http_code}\n' -X POST -H 'X-Forwarded-For: 203.0.113.9' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1/api/v1/auth/login
done
curl -s -o /dev/null -w 'RL10 %{http_code}\n' -X POST -H 'X-Forwarded-For: 203.0.113.10' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1/api/v1/auth/login
RIPSH
base_rip="$PREPARA && cp /tmp/n/upstream-falso.conf /etc/nginx/conf.d/upstream-falso.conf"
caso_a="$base_rip && sed -i 's/172[.]30[.]0[.]11/127.0.0.1/g' /etc/nginx/conf.d/default.conf /etc/nginx/snippets/*.conf && nginx && sleep 0.3 && sh /tmp/n/realip.sh; nginx -s quit; sleep 0.3"
caso_b="$base_rip && nginx && sleep 0.3 && sh /tmp/n/realip.sh; nginx -s quit; sleep 0.3"
sal_a="$(tar -c -C "$DIR" default.conf snippets -C "$FALSO_RIP" upstream-falso.conf realip.sh | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$caso_a" 2>&1 | tr -d '\r' || true)"
sal_b="$(tar -c -C "$DIR" default.conf snippets -C "$FALSO_RIP" upstream-falso.conf realip.sh | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$caso_b" 2>&1 | tr -d '\r' || true)"
rm -rf "$FALSO_RIP"
linea_de() { grep "^$2 " <<< "$1" | head -1 || true; }
esperar() { # salida etiqueta esperado descripcion
  local got
  got="$(linea_de "$1" "$2")"
  if [ "$got" = "$2 $3" ]; then ok "funcional: $4"; else falla "funcional: $4 (obtenido '${got:-<nada>}', esperado '$2 $3')"; fi
}
esperar "$sal_a" T1 "XFF=203.0.113.9 PROTO=https" "desde la IP de Caddy, X-Forwarded-For 203.0.113.9 llega al upstream como 203.0.113.9 y el protocolo https"
esperar "$sal_a" T2 "XFF=203.0.113.9 PROTO=https" "desde Caddy con un X-Forwarded-For de varios saltos solo cuenta el último (real_ip_recursive off)"
esperar "$sal_a" T3 "XFF=203.0.113.9 PROTO=http" "desde Caddy con X-Forwarded-Proto http el protocolo es http"
esperar "$sal_a" T4 "XFF=203.0.113.9 PROTO=http" "desde Caddy sin X-Forwarded-Proto el protocolo es http"
esperar "$sal_a" T5 "XFF=203.0.113.9 PROTO=http" "desde Caddy un X-Forwarded-Proto distinto de https se descarta (http)"
esperar "$sal_a" T6 "XFF=127.0.0.1 PROTO=http" "desde Caddy sin X-Forwarded-For la IP es la del par"
esperar "$sal_b" T1 "XFF=127.0.0.1 PROTO=http" "desde otra IP, X-Forwarded-For y X-Forwarded-Proto del cliente se ignoran (IP del par, http)"
esperar "$sal_b" T2 "XFF=127.0.0.1 PROTO=http" "desde otra IP un X-Forwarded-For de varios saltos tampoco cuenta"
esperar "$sal_b" T4 "XFF=127.0.0.1 PROTO=http" "desde otra IP sin X-Forwarded-Proto el protocolo es http"
n429_a="$(grep -c '^RL9 429$' <<< "$sal_a" || true)"
if [ "$n429_a" -ge 1 ] && grep -q '^RL10 \(200\|502\)$' <<< "$sal_a"; then ok "funcional: el limitador cuenta al cliente real (203.0.113.9 recibe $n429_a 429 y 203.0.113.10 sigue pasando)"; else falla "funcional: el limitador no separa a los clientes reales detrás de Caddy (429 del primero: $n429_a; segundo: '$(grep '^RL10' <<< "$sal_a" || true)')"; fi
if grep -q '^RL10 429$' <<< "$sal_b"; then ok "funcional: sin Caddy de confianza el X-Forwarded-For no separa clientes (el par es el mismo)"; else falla "funcional: desde otra IP el segundo cliente no debía librarse del limitador (X-Forwarded-For ignorado)"; fi


# --- Rojo S8-W0-2 (S8-D18, S8-D32, E4, hallazgo 12): /tv sin location propio y sin consulta en el log ----
# El enlace de la TV lleva el token en el fragmento (`/tv#token=...`), que nunca sale en una petición; por
# compatibilidad `/tv?token=...` también funciona. `/tv` cae por `location /` y `try_files` en
# `location = /index.html`, que da no-store, no-referrer y la CSP con nonce. Un `location = /tv` con
# `rewrite ... last` no aplicaría sus `add_header` (rigen los de `= /index.html`): no debe existir.
if grep -Eq '^\s*location\s+(=\s+|~\*?\s+|\^~\s+)?"?\^?/tv' "$CONF"; then falla "no debe existir un location de /tv (hallazgo 12: sus add_header no aplicarían tras el rewrite)"; else ok "sin location propio de /tv"; fi
antes_raiz="$(awk '/^\s*location \/ \{/ { exit } { print }' "$CONF" | tail -6)"
if grep -Eq '^\s*#.*/tv' <<< "$antes_raiz"; then ok "comentario junto a location / que dice que /tv pasa por ahí"; else falla "falta el comentario junto a location / que diga que /tv pasa por ahí (S8-D32)"; fi
fmt_apex="$(awk '/^log_format apex/ { d=1 } d { print } d && /;\s*$/ { exit }' "$CONF")"
if grep -Fq '"uri":"$uri"' <<< "$fmt_apex" && ! grep -Eq '\$request\b|\$request_uri|\$args|\$query_string|\$arg_' <<< "$fmt_apex"; then ok "log_format apex usa \$uri y ni \$request, \$request_uri, \$args ni \$query_string"; else falla "log_format apex debe usar \$uri y no \$request, \$request_uri, \$args ni \$query_string"; fi
indice_s8="$(bloque "= /index.html")"
if grep -Fq 'Referrer-Policy "no-referrer"' <<< "$indice_s8" && grep -Fq 'Cache-Control "no-store"' <<< "$indice_s8" && grep -Fq "'nonce-\$request_id'" <<< "$indice_s8"; then ok "= /index.html: no-referrer, no-store y CSP con nonce (lo que recibe /tv)"; else falla "= /index.html sin no-referrer, no-store o CSP con nonce"; fi

TOKEN_TV="TVTOKEN${RANDOM}$$"
FUNC_TV="$PREPARA && mkdir -p /usr/share/nginx/html && printf '<!doctype html><script nonce=\"__CSP_NONCE__\"></script>' > /usr/share/nginx/html/index.html && nginx && sleep 0.3"
FUNC_TV+=" && curl -s -D - -o /tmp/tvbody 'http://127.0.0.1/tv?token=$TOKEN_TV' | sed 's/^/TVH /' && sed 's/^/TVB /' /tmp/tvbody && echo"
FUNC_TV+=" && curl -s -o /dev/null -w 'TVCODE %{http_code}\n' http://127.0.0.1/tv"
FUNC_TV+=" && sleep 0.3 && nginx -s quit; sleep 0.3"
sal_tv="$(tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$FUNC_TV" 2>&1 | tr -d '\r' || true)"
if grep -q '^TVH HTTP/1.1 200' <<< "$sal_tv"; then ok "funcional: /tv?token=... responde 200 con el documento del SPA"; else falla "funcional: /tv?token=... no respondió 200"; fi
if grep -qi '^TVH Cache-Control: no-store$' <<< "$sal_tv"; then ok "funcional: /tv responde Cache-Control no-store"; else falla "funcional: /tv sin Cache-Control no-store"; fi
if grep -qi '^TVH Referrer-Policy: no-referrer$' <<< "$sal_tv"; then ok "funcional: /tv responde Referrer-Policy no-referrer"; else falla "funcional: /tv sin Referrer-Policy no-referrer"; fi
nonce_tv="$(sed -n "s/^TVH Content-Security-Policy:.*'nonce-\([^']*\)'.*/\1/Ip" <<< "$sal_tv" | head -1)"
if [ -n "$nonce_tv" ] && grep -Fq "TVB <!doctype html><script nonce=\"$nonce_tv\">" <<< "$sal_tv"; then ok "funcional: /tv lleva la CSP con nonce y el mismo nonce en el documento"; else falla "funcional: /tv sin CSP con nonce coherente (nonce '${nonce_tv:-<ausente>}')"; fi
if grep -q '"uri":"/index.html"' <<< "$sal_tv"; then ok "funcional: /tv queda en el log como /index.html"; else falla "funcional: no apareció la línea de /tv en el access log"; fi
if grep -Eq "token=|$TOKEN_TV" <<< "$(grep '^{' <<< "$sal_tv" || true)"; then falla "funcional: el token de /tv aparece en el log"; else ok "funcional: el token de /tv no aparece en el log (0 coincidencias de token=)"; fi
if grep -q '^TVCODE 200$' <<< "$sal_tv"; then ok "funcional: /tv sin consulta responde 200"; else falla "funcional: /tv sin consulta no respondió 200"; fi


# --- Rojo S8-C2b (L-2 de la revisión de C2): tope por IP en el borde para /api/v1/tv/ ---
# Cada petición con token inválido hace un SELECT de la sección `tv`, aun la que acaba en 429; el tope
# del api cuenta por IP pero ya llegó a la base. Holgado (120r/m, burst 60): una TV válida pide cada 15 s.
directiva '^\s*limit_req_zone\s+\$binary_remote_addr\s+zone=apex_tv:1m\s+rate=120r/m;' "limit_req_zone apex_tv a 120r/m por IP"
tv_loc="$(bloque /api/v1/tv/)"
if grep -Eq '^\s*limit_req\s+zone=apex_tv\s+burst=60\s+nodelay;' <<< "$tv_loc"; then ok "/api/v1/tv/: limit_req burst=60 nodelay"; else falla "/api/v1/tv/ sin limit_req zone=apex_tv burst=60 nodelay"; fi
if grep -Eq '^\s*error_page\s+429\s+=\s+@rate_limited;' <<< "$tv_loc"; then ok "/api/v1/tv/: error_page 429 = @rate_limited"; else falla "/api/v1/tv/ sin error_page 429 = @rate_limited"; fi
if grep -Eq '^\s*include\s+snippets/tv-zone\.conf;' "$CONF"; then ok "default.conf incluye snippets/tv-zone.conf"; else falla "default.conf no incluye snippets/tv-zone.conf"; fi

# --- Rojo S10-W0-4 (S10-D45, L-3, L-4, M-10): sw.js, manifiesto y cambio de contraseña del socio ----
# Cada location nuevo repite las cabeceras de seguridad (un add_header en un location anula las del
# server); sw.js lleva su propia CSP y nunca cae en index.html; /me/password pierde el tope de /auth/
# y lo recupera con la zona apex_auth (M-10).
sw_loc="$(bloque '= /sw.js')"
mf_loc="$(bloque '= /manifest.webmanifest')"
if [ -n "$sw_loc" ]; then ok "existe location = /sw.js"; else falla "falta location = /sw.js"; fi
if [ -n "$mf_loc" ]; then ok "existe location = /manifest.webmanifest"; else falla "falta location = /manifest.webmanifest"; fi
for par in "sw.js:$sw_loc" "manifest.webmanifest:$mf_loc"; do
  nombre="${par%%:*}"; cuerpo="${par#*:}"
  if grep -q 'include snippets/security-headers.conf;' <<< "$cuerpo"; then ok "$nombre: incluye las cabeceras de seguridad"; else falla "$nombre: sin include snippets/security-headers.conf"; fi
  if grep -Fq 'Referrer-Policy "no-referrer"' <<< "$cuerpo"; then ok "$nombre: Referrer-Policy no-referrer"; else falla "$nombre: sin Referrer-Policy no-referrer"; fi
  if grep -Eq 'Cache-Control "no-cache"' <<< "$cuerpo"; then ok "$nombre: Cache-Control no-cache (sin caché larga)"; else falla "$nombre: sin Cache-Control no-cache"; fi
  if grep -Eq 'try_files\s+\$uri\s+=404;' <<< "$cuerpo"; then ok "$nombre: try_files propio con 404 (nunca index.html)"; else falla "$nombre: sin try_files \$uri =404"; fi
  if grep -Eq 'max-age|expires' <<< "$cuerpo"; then falla "$nombre: no debe tener caché larga"; else ok "$nombre: sin expires ni max-age"; fi
done
if grep -Fq "add_header Content-Security-Policy \"default-src 'none'; img-src 'self'\" always;" <<< "$sw_loc"; then ok "sw.js: CSP propia default-src 'none'; img-src 'self' (L-4)"; else falla "sw.js sin su CSP propia (L-4)"; fi
if grep -Eq 'Service-Worker-Allowed' <<< "$sw_loc"; then falla "sw.js: Service-Worker-Allowed no hace falta (se sirve en la raíz)"; else ok "sw.js: sin Service-Worker-Allowed"; fi
indice_s10="$(bloque '= /index.html')"
if grep -Fq "worker-src 'self'" <<< "$indice_s10" && grep -Fq "manifest-src 'self'" <<< "$indice_s10"; then ok "CSP de index.html: worker-src 'self' y manifest-src 'self'"; else falla "CSP de index.html sin worker-src 'self' o manifest-src 'self'"; fi
if grep -Eq "unsafe-(inline|eval)" <<< "$indice_s10"; then falla "CSP de index.html con unsafe-*"; else ok "CSP de index.html sin unsafe-*"; fi
pw_loc="$(bloque '= /api/v1/me/password')"
if [ -n "$pw_loc" ]; then ok "existe location = /api/v1/me/password"; else falla "falta location = /api/v1/me/password (M-10)"; fi
if grep -Eq '^\s*limit_req\s+zone=apex_auth\s+burst=30\s+nodelay;' <<< "$pw_loc"; then ok "/me/password: limit_req zone=apex_auth burst=30 nodelay"; else falla "/me/password sin limit_req zone=apex_auth burst=30 nodelay"; fi
if grep -Eq '^\s*error_page\s+429\s+=\s+@rate_limited;' <<< "$pw_loc" && grep -q 'client_max_body_size 16k;' <<< "$pw_loc" && grep -q 'include snippets/proxy-api.conf;' <<< "$pw_loc"; then ok "/me/password: 429 en envelope, 16k de cuerpo y proxy al api"; else falla "/me/password sin error_page 429, 16k o proxy-api.conf"; fi

FUNC_SW="$PREPARA && mkdir -p /usr/share/nginx/html && printf '<!doctype html>' > /usr/share/nginx/html/index.html && printf 'self.addEventListener(\"push\",function(){});' > /usr/share/nginx/html/sw.js && printf '{\"name\":\"APEX\"}' > /usr/share/nginx/html/manifest.webmanifest && nginx && sleep 0.3"
FUNC_SW+=" && curl -s -D - -o /dev/null http://127.0.0.1/sw.js | sed 's/^/SWH /'"
FUNC_SW+=" && curl -s -D - -o /dev/null http://127.0.0.1/manifest.webmanifest | sed 's/^/MFH /'"
FUNC_SW+=" && curl -s -D - -o /dev/null http://127.0.0.1/index.html | sed 's/^/IXH /'"
FUNC_SW+=" && rm /usr/share/nginx/html/sw.js && curl -s -o /dev/null -w 'SW404 %{http_code}\n' http://127.0.0.1/sw.js"
FUNC_SW+=" && for i in \$(seq 1 45); do curl -s -o /dev/null -w 'PWCODE %{http_code}\n' -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1/api/v1/me/password; done"
FUNC_SW+=" && sleep 0.3 && nginx -s quit; sleep 0.3"
sal_sw="$(tar -C "$DIR" -c default.conf snippets | docker run --rm -i --add-host api:127.0.0.1 "$NGINX_IMAGE" sh -c "$FUNC_SW" 2>&1 | tr -d '\r' || true)"
if grep -q '^SWH HTTP/1.1 200' <<< "$sal_sw"; then ok "funcional: /sw.js responde 200"; else falla "funcional: /sw.js no respondió 200"; fi
if grep -qi '^SWH Content-Type: text/javascript' <<< "$sal_sw"; then ok "funcional: /sw.js es text/javascript"; else falla "funcional: /sw.js sin Content-Type text/javascript"; fi
if grep -qi '^SWH Cache-Control: no-cache$' <<< "$sal_sw"; then ok "funcional: /sw.js Cache-Control no-cache"; else falla "funcional: /sw.js sin Cache-Control no-cache"; fi
if grep -qi "^SWH Content-Security-Policy: default-src 'none'; img-src 'self'$" <<< "$sal_sw"; then ok "funcional: /sw.js con su CSP propia"; else falla "funcional: /sw.js sin su CSP propia"; fi
for cab in 'X-Content-Type-Options: nosniff' 'X-Frame-Options: DENY' 'Referrer-Policy: no-referrer'; do
  if grep -qi "^SWH $cab\$" <<< "$sal_sw"; then ok "funcional: /sw.js repite $cab"; else falla "funcional: /sw.js sin $cab"; fi
  if grep -qi "^MFH $cab\$" <<< "$sal_sw"; then ok "funcional: /manifest.webmanifest repite $cab"; else falla "funcional: /manifest.webmanifest sin $cab"; fi
done
if grep -qi '^MFH Content-Type: application/manifest+json' <<< "$sal_sw"; then ok "funcional: el manifiesto es application/manifest+json"; else falla "funcional: el manifiesto sin Content-Type application/manifest+json"; fi
if grep -qi '^MFH Cache-Control: no-cache$' <<< "$sal_sw"; then ok "funcional: el manifiesto Cache-Control no-cache"; else falla "funcional: el manifiesto sin Cache-Control no-cache"; fi
if grep -qi "^IXH Content-Security-Policy:.*worker-src 'self'.*manifest-src 'self'" <<< "$sal_sw"; then ok "funcional: index.html anuncia worker-src y manifest-src"; else falla "funcional: index.html sin worker-src y manifest-src en la CSP"; fi
if grep -q '^SW404 404$' <<< "$sal_sw"; then ok "funcional: sin archivo, /sw.js da 404 (no cae en index.html)"; else falla "funcional: /sw.js ausente no dio 404"; fi
npw429="$(grep -c '^PWCODE 429$' <<< "$sal_sw" || true)"
npwpass="$(grep -c '^PWCODE 502$' <<< "$sal_sw" || true)"
if [ "$npw429" -ge 1 ] && [ "$npwpass" -ge 31 ]; then ok "funcional: 45 POST a /me/password: $npwpass pasan (burst 30) y $npw429 reciben 429"; else falla "funcional: ráfaga a /me/password con $npwpass pasados y $npw429 con 429 (se esperaba >= 31 y >= 1)"; fi


echo "test_nginx_conf: $fallas fallas"
[ "$fallas" -eq 0 ]
