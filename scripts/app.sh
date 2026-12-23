#!/bin/bash
# Monta JARVIS.app, el icono que abre y cierra JARVIS sin Terminal. Se compila aquí mismo, con las herramientas de Apple.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="${1:-$ROOT}/JARVIS.app"
made="$(cat "$ROOT/scripts/app.sh" "$ROOT"/scripts/app/* | shasum -a 256 | cut -c1-16)"
note() { plutil -extract "$1" raw -o - "$APP/Contents/Info.plist" 2>/dev/null || true; }

# Si ya está al día no se toca: macOS da los permisos a esta copia exacta y volvería a preguntar.
[ "$(note JARVISBuild)" = "$made" ] && [ "$(note JARVISFolder)" = "$ROOT" ] && codesign --verify "$APP" 2>/dev/null && exit 0

mkdir -p "$ROOT/.runtime"
work="$(mktemp -d "$ROOT/.runtime/app.XXXXXX")"
trap 'rm -rf "$work"' EXIT
new="$work/JARVIS.app/Contents"
mkdir -p "$new/MacOS" "$new/Resources"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macosx14.0" "$ROOT/scripts/app/JARVIS.swift" -o "$new/MacOS/JARVIS"
cp -X "$ROOT/scripts/app/JARVIS.icns" "$new/Resources/"
cp -X "$ROOT/scripts/app/Info.plist" "$new/"
plutil -replace JARVISFolder -string "$ROOT" "$new/Info.plist"
plutil -replace JARVISBuild -string "$made" "$new/Info.plist"
codesign --force --sign - "$work/JARVIS.app" 2>/dev/null
rm -rf "$APP"
mv "$work/JARVIS.app" "$APP"
