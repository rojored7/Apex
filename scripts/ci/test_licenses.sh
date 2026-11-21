#!/usr/bin/env bash
# Prueba de control del chequeo de licencias (US-004, T1).
#
# 1. Un entorno con fpdf2 (LGPL) debe fallar y la salida debe nombrar fpdf2 y LGPL.
# 1c. oqs y liboqs-python (permisivos) deben fallar por nombre (S6-D51, llegan con EP-26).
# 1b. Un entorno con python-telegram-bot (LGPL) debe fallar igual (S5-W0-1, CLAUDE.md:
#     Telegram se llama con httpx directo).
# 2. Un entorno con un paquete sin metadatos de licencia debe fallar (criterio 6).
# 3. El entorno de runtime real del api debe pasar, con y sin el grupo opcional s3.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
CHECK="$ROOT/scripts/ci/check-licenses-api.sh"
TMP="$(mktemp -d "$ROOT/scripts/ci/tmp.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
fallas=0

python_de() {
  if [ -x "$1/bin/python" ]; then echo "$1/bin/python"; else echo "$1/Scripts/python.exe"; fi
}

# caso_lgpl <etiqueta> <paquete>: un entorno con ese paquete LGPL debe fallar y la salida
# debe nombrar el paquete y LGPL.
caso_lgpl() {
  local etiqueta="$1" paquete="$2" venv="$TMP/venv-$2"
  uv venv --quiet --python 3.12 "$venv"
  uv pip install --quiet --python "$(python_de "$venv")" "$paquete"
  local codigo=0 salida
  salida="$(bash "$CHECK" "$(python_de "$venv")" 2>&1)" || codigo=$?
  if [ "$codigo" -ne 0 ] && grep -qi "$paquete" <<< "$salida" && grep -qi "LGPL" <<< "$salida"; then
    echo "  ok   $paquete rechazado (código $codigo)"
  else
    echo "  FALLA $paquete no fue rechazado como se esperaba (código $codigo)"; echo "$salida" | tail -5; fallas=$((fallas + 1))
  fi
}

# caso_lista <paquete> <licencia> <patrón>: lista ficticia (sin red ni instalación) que el chequeo
# debe rechazar nombrando el paquete y el patrón (nombre prohibido por decisión, S6-D51, o LGPL).
caso_lista() {
  local paquete="$1" licencia="$2" patron="$3" lista="$TMP/lista-$1.txt"
  printf 'Name Version License
requests 2.0 MIT
%s 1.0 %s
' "$paquete" "$licencia" > "$lista"
  local codigo=0 salida
  salida="$(bash "$CHECK" --from-list "$lista" 2>&1)" || codigo=$?
  if [ "$codigo" -ne 0 ] && grep -qi "$paquete" <<< "$salida" && grep -qi "$patron" <<< "$salida"; then
    echo "  ok   $paquete rechazado (código $codigo)"
  else
    echo "  FALLA $paquete no fue rechazado como se esperaba (código $codigo)"; echo "$salida" | tail -5; fallas=$((fallas + 1))
  fi
}

echo "test_licenses: 1. fpdf2 (LGPL) debe fallar"
caso_lgpl 1 fpdf2

echo "test_licenses: 1b. python-telegram-bot (LGPL) debe fallar"
caso_lista python-telegram-bot "GNU Lesser General Public License v3 (LGPLv3)" LGPL

echo "test_licenses: 1c. oqs y liboqs-python deben fallar por nombre (S6-D51)"
caso_lista oqs MIT "prohibido por nombre"
caso_lista liboqs-python MIT "prohibido por nombre"

echo "test_licenses: 2. paquete sin licencia debe fallar"
uv venv --quiet --python 3.12 "$TMP/venv-sin"
uv pip install --quiet --python "$(python_de "$TMP/venv-sin")" "$ROOT/scripts/ci/fixtures/sin-licencia"
codigo=0
salida="$(bash "$CHECK" "$(python_de "$TMP/venv-sin")" 2>&1)" || codigo=$?
if [ "$codigo" -ne 0 ] && grep -qi "sin-licencia\|sin_licencia" <<< "$salida"; then
  echo "  ok   paquete sin licencia rechazado (código $codigo)"
else
  echo "  FALLA el paquete sin licencia no fue rechazado (código $codigo)"; echo "$salida" | tail -5; fallas=$((fallas + 1))
fi

echo "test_licenses: 3. runtime real del api debe pasar"
if bash "$CHECK" > "$TMP/runtime.log" 2>&1; then
  echo "  ok   runtime en verde"
else
  echo "  FALLA runtime rechazado"; tail -8 "$TMP/runtime.log"; fallas=$((fallas + 1))
fi

echo "test_licenses: 3b. runtime real del api con el grupo opcional s3 debe pasar"
if bash "$CHECK" --extra s3 > "$TMP/runtime-s3.log" 2>&1; then
  echo "  ok   runtime con s3 en verde"
else
  echo "  FALLA runtime con s3 rechazado"; tail -8 "$TMP/runtime-s3.log"; fallas=$((fallas + 1))
fi


echo "test_licenses: 4. pywebpush y py-vapid (MPL-2.0) sin su excepción deben fallar y con ella pasan (S10-D1)"
sin_mpl="$TMP/excepciones-sin-webpush.txt"
grep -v -E '^(pywebpush|py-vapid)[[:space:]]' "$ROOT/scripts/ci/licenses-exceptions.txt" > "$sin_mpl" || true
codigo=0
salida="$(LICENSES_EXCEPTIONS="$sin_mpl" bash "$CHECK" 2>&1)" || codigo=$?
if [ "$codigo" -ne 0 ] && grep -qi "pywebpush" <<< "$salida" && grep -qi "MPL" <<< "$salida"; then
  echo "  ok   sin la excepción, pywebpush (MPL-2.0) se rechaza (código $codigo)"
else
  echo "  FALLA pywebpush sin excepción no fue rechazado (código $codigo)"; echo "$salida" | tail -5; fallas=$((fallas + 1))
fi
for paquete in pywebpush py-vapid; do
  if grep -qE "^$paquete[[:space:]]+#.*MPL-2.0 sin modificar" "$ROOT/scripts/ci/licenses-exceptions.txt"; then
    echo "  ok   $paquete está en licenses-exceptions.txt con su justificación"
  else
    echo "  FALLA $paquete no está en licenses-exceptions.txt"; fallas=$((fallas + 1))
  fi
done
echo "test_licenses: $fallas fallas"
[ "$fallas" -eq 0 ]
