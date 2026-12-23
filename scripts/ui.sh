#!/bin/bash
# Construye y prueba la interfaz fuera de la carpeta visible: así las dependencias (miles de archivos)
# no aparecen en Finder, Spotlight ni Obsidian. El código fuente sigue estando en frontend/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WEB="$ROOT/.runtime/web"
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/.runtime/browsers"
export npm_config_cache="$ROOT/.runtime/cache/npm" npm_config_update_notifier=false npm_config_fund=false npm_config_audit=false

mkdir -p "$WEB"
rsync -a --delete --exclude node_modules --exclude dist --exclude .installed --exclude test-results --exclude playwright-report "$ROOT/frontend/" "$WEB/"
cd "$WEB"
wanted="$(shasum -a 256 package-lock.json | cut -d' ' -f1)"
if [ "$(cat .installed 2>/dev/null || true)" != "$wanted" ]; then
  for attempt in 1 2 3 4; do
    npm ci --prefer-offline --no-progress && break
    [ "$attempt" = 4 ] && { echo "No se pudieron descargar las dependencias de la interfaz" >&2; exit 1; }
    sleep $((attempt * 5))
  done
  echo "$wanted" > .installed
fi

case "${1:-build}" in
  build)     ./node_modules/.bin/tsc --noEmit
             ./node_modules/.bin/vite build --outDir "$WEB/dist" --emptyOutDir
             # Las piezas nuevas primero y la portada al final. Las viejas se quedan una semana: una pestaña abierta aún las puede pedir.
             mkdir -p "$ROOT/frontend/dist/assets"
             rsync -a --exclude index.html "$WEB/dist/" "$ROOT/frontend/dist/"
             cp "$WEB/dist/index.html" "$ROOT/frontend/dist/index.html"
             find "$ROOT/frontend/dist/assets" -type f -mtime +7 -delete ;;
  typecheck) ./node_modules/.bin/tsc --noEmit ;;
  test)      ./node_modules/.bin/vitest run ;;
  e2e)       shift
             # Se prueba lo que se sirve: si el código es más nuevo que lo construido, se construye antes.
             [ -n "$(find "$ROOT/frontend/src" "$ROOT/frontend/index.html" -newer "$ROOT/frontend/dist/index.html" -print -quit 2>/dev/null || echo falta)" ] && "$ROOT/scripts/ui.sh" build
             JARVIS_ROOT="$ROOT" ./node_modules/.bin/playwright test "$@" ;;
  safari)    ./node_modules/.bin/playwright install webkit ;;  # motor de Safari para las pruebas: unos 100 MB, dentro de .runtime
  *)         echo "Uso: scripts/ui.sh build | typecheck | test | e2e | safari" >&2; exit 2 ;;
esac
