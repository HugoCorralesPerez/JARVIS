"""Búsqueda por expresión regular dentro de archivos. Programa suelto: `files_search` lo lanza aparte y lo puede cortar.

Recibe por la entrada {"text", "pattern", "max_bytes", "files": [[ruta, nombre visible], …]} y devuelve los hallazgos en JSON.
"""

import fnmatch
import json
import re
import sys
import time

MAX_HITS = 80
SOFT_S = 15


def main() -> None:
    order = json.load(sys.stdin)
    try:
        expression = re.compile(order["text"], re.I)
    except (re.error, OverflowError, RecursionError):
        expression = re.compile(re.escape(order["text"]), re.I)
    started, scanned, note = time.monotonic(), 0, ""
    hits: list[str] = []
    for path, shown in order["files"]:
        if len(hits) >= MAX_HITS:
            note = f"[más de {MAX_HITS} coincidencias: afina la búsqueda]"
            break
        if time.monotonic() - started > SOFT_S:
            note = f"[búsqueda detenida a los {SOFT_S} s: acota la carpeta o el patrón]"
            break
        if not fnmatch.fnmatch(shown.rsplit("/", 1)[-1], order["pattern"]):
            continue
        try:
            with open(path, "rb") as file:
                raw = file.read(order["max_bytes"] + 1)
        except OSError:
            continue
        if len(raw) > order["max_bytes"] or b"\0" in raw[:4096]:
            continue
        scanned += 1
        for number, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            if expression.search(line[:2000]):
                hits.append(f"{shown}:{number}: {line.strip()[:200]}")
                if len(hits) >= MAX_HITS:
                    break
    json.dump({"hits": hits + [note] * bool(note), "matches": len(hits), "scanned": scanned}, sys.stdout)


if __name__ == "__main__":
    main()
