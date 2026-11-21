#!/usr/bin/env bash
# notice.sh
#
# Regenera NOTICE en la raíz (US-004, T6): dependencias directas del api con su
# licencia (desde el entorno de runtime), dependencias directas de producción del
# front si existe web/package.json, y un bloque fijo para las fuentes OFL-1.1 y las
# herramientas MPL-2.0 de desarrollo. La CI falla si NOTICE quedó desactualizado:
# `bash scripts/ci/notice.sh && git diff --exit-code NOTICE`.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
API="$ROOT/api"
SALIDA="$ROOT/NOTICE"

(cd "$API" && UV_PROJECT_ENVIRONMENT=.venv-runtime uv sync --frozen --no-dev --quiet)
if [ -x "$API/.venv-runtime/bin/python" ]; then PY="$API/.venv-runtime/bin/python"; else PY="$API/.venv-runtime/Scripts/python.exe"; fi

# Grupo opcional `s3` (boto3, S6-D21): entorno aparte para listar sus licencias sin mezclarlas con
# las del runtime que va en la imagen (la imagen no instala el extra).
(cd "$API" && UV_PROJECT_ENVIRONMENT=.venv-runtime-s3 uv sync --frozen --no-dev --quiet --extra s3)
if [ -x "$API/.venv-runtime-s3/bin/python" ]; then PY_S3="$API/.venv-runtime-s3/bin/python"; else PY_S3="$API/.venv-runtime-s3/Scripts/python.exe"; fi

# Nombres de las dependencias directas de [project.dependencies], sin extras ni versiones.
mapfile -t DIRECTAS < <(cd "$API" && uv run --quiet python - <<'EOF'
import re
import tomllib

with open("pyproject.toml", "rb") as f:
    deps = tomllib.load(f)["project"]["dependencies"]
for dep in deps:
    print(re.split(r"[\[<>=!~; ]", dep, maxsplit=1)[0].lower())
EOF
)

{
  echo "APEX · avisos de licencias de terceros"
  echo
  echo "Generado con scripts/ci/notice.sh. No editar a mano: la CI compara este archivo"
  echo "con el resultado del script. Las reglas de licencias están en CLAUDE.md."
  echo
  echo "== api (Python, dependencias directas de runtime) =="
  echo
  (cd "$API" && uv run --quiet python -m piplicenses --python "$PY" --from=mixed --format=plain-vertical --order=name --packages "${DIRECTAS[@]}")
  echo
  echo "== api (opcional, grupo s3: adaptador S3 apagado; la imagen del api no lo instala) =="
  echo
  (cd "$API" && uv run --quiet python -m piplicenses --python "$PY_S3" --from=mixed --format=plain-vertical --order=name --packages boto3 botocore s3transfer jmespath python-dateutil six urllib3)
  echo
  echo "== web (dependencias directas de producción) =="
  echo
  if [ -f "$ROOT/web/package.json" ] && [ -d "$ROOT/web/node_modules" ]; then
    (cd "$ROOT/web" && npx --no-install license-checker --production --direct --excludePrivatePackages --csv 2>/dev/null || echo "(license-checker no disponible)")
  else
    echo "(sin web/package.json o sin node_modules; se completa con US-009)"
  fi
  echo
  echo "== recursos que no son paquetes =="
  echo
  echo "Michroma (fuente) · SIL Open Font License 1.1 · web/public/fonts/"
  echo "Titillium Web (fuente) · SIL Open Font License 1.1 · web/public/fonts/"
  echo "Lucide (iconos) · ISC · paquete lucide-react en web/"
  echo
  echo "== herramientas de desarrollo y CI, sin modificar (no se distribuyen) =="
  echo
  echo "axe-core · MPL-2.0 · pruebas de accesibilidad del front (US-010)"
  echo "gitleaks · MIT · escaneo de secretos en CI, como imagen de Docker (US-039)"
  echo "certifi · MPL-2.0 · certificados raíz, transitiva de httpx (runtime del api; ver scripts/ci/licenses-exceptions.txt)"
  echo "py-vapid · MPL-2.0 sin modificar · firma VAPID, transitiva de pywebpush (runtime del api; ver scripts/ci/licenses-exceptions.txt, S10-D1)"
  echo
  echo "== binarios de la imagen apex-backup (infra/backup/Dockerfile, S4B-W0-1) =="
  echo
  echo "age · BSD-3-Clause · cifrado de respaldos (también en la imagen del api para verify-kek-backup)"
  echo "rclone · MIT · subida de respaldos con copyto"
  echo "supercronic · MIT · planificador del servicio backup"
  echo "minisign · ISC · firma del manifiesto del respaldo"
  echo "pg_dump (cliente de PostgreSQL) · licencia PostgreSQL · imagen postgres:16-alpine"
  echo "curl · licencia curl (permisiva, tipo MIT) · snapshot de OpenBao con curl -K; imagen apex-backup desde B13 (S5-D105)"
  echo "busybox y tar de Alpine son parte del sistema operativo de la imagen base y no se redistribuyen aparte"
  echo
  echo "== imágenes de terceros del Sprint 5 (compose, sin modificar) =="
  echo
  echo "openbao/openbao · MPL-2.0 sin modificar · servicio openbao con motor Transit (producción y desarrollo)"
  echo "axllent/mailpit · MIT · buzón SMTP de prueba, solo desarrollo (compose.dev.yml, perfil avisos)"
  echo "python:3.12-alpine · PSF-2.0 · telegram-fake, solo desarrollo (compose.dev.yml, perfil avisos)"
  echo
  echo "== imágenes de terceros del Sprint 6 (compose, sin modificar) =="
  echo
  echo "caddy · Apache-2.0 · imagen oficial 2.11.3 sin módulos, servicio caddy del perfil tls (TLS 1.3 con x25519mlkem768)"
  echo "alpine:3.22 · MIT · contenedor cliente de scripts/ci/tls-smoke.sh (openssl s_client), solo prueba"
  echo
  echo "== dependencias de desarrollo del api (no se distribuyen) =="
  echo
  echo "pypdf · BSD-3-Clause · extrae texto del PDF del recibo en las pruebas (S5-D65)"
  echo "jsonschema · MIT · valida el CBOM CycloneDX contra el esquema oficial en las pruebas (S10-D57); con sus transitivas referencing, jsonschema-specifications y rpds-py (MIT)"
  echo "esquemas de CycloneDX 1.6 (bom-1.6.schema.json, spdx.schema.json y jsf-0.82.schema.json) · Apache-2.0 · copias sin cambios en api/tests/fixtures/cyclonedx/, solo pruebas (S10-D57)"
} | tr -d '\r' > "$SALIDA"

echo "notice.sh: NOTICE regenerado ($(wc -l < "$SALIDA") líneas)"
