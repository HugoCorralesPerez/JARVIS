#!/bin/bash
# Todas las pruebas. Los grupos no comparten nada (cada prueba monta su propio JARVIS), así que van en paralelo.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY=backend/.venv/bin
E2E=0; REAL=0
for option in "$@"; do
  case "$option" in --interfaz) E2E=1 ;; --real) REAL=1 ;; *) echo "Opción desconocida: $option" >&2; exit 2 ;; esac
done
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
names=()
launch() { local name="$1"; shift; names+=("$name"); { "$@" >"$OUT/$name.txt" 2>&1; echo $? >"$OUT/$name.code"; } & }

launch "estilo"  "$PY/ruff" check backend/jarvis --config backend/pyproject.toml
for file in tests/test_*.py; do name="$(basename "$file" .py)"; [ "$name" = test_real ] && continue; launch "${name#test_}" "$PY/pytest" "$file" -m "not live" -W ignore; done
command -v npm >/dev/null && launch "interfaz-unidad" scripts/ui.sh test
wait
# Estos dos usan el navegador y la GPU: van solos para que sus tiempos signifiquen algo.
[ "$E2E" = 0 ] || { launch "interfaz-navegador" scripts/ui.sh e2e; wait; }
[ "$REAL" = 0 ] || { launch "modelos-reales" "$PY/pytest" tests -m live -W ignore -s; wait; }

failed=0
for name in "${names[@]}"; do
  summary="$(grep -E 'passed|failed|error|All checks' "$OUT/$name.txt" | tail -1 | sed 's/[=]*//g')"
  if [ "$(cat "$OUT/$name.code")" = 0 ]; then printf '\033[32m✓\033[0m %-20s %s\n' "$name" "$summary"
  else failed=1; printf '\033[31m✗\033[0m %-20s %s\n' "$name" "$summary"; tail -60 "$OUT/$name.txt"; fi
done
exit $failed
