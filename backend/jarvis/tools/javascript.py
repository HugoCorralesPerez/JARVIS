"""¿Se puede leer el JavaScript? Un prototipo pasaba todas sus pruebas de Python y su página no arrancaba.

Node analiza la sintaxis sin ejecutar nada (`node --check`), dentro del entorno aislado. Se mira en archivos sueltos, en
páginas y en las páginas que un programa de Python lleva escritas como texto.
"""

from __future__ import annotations

import ast
import re
import time
import warnings
from pathlib import Path

from ..core.errors import JarvisError
from .sandbox import Sandbox
from .workspace import service_folder, write_file

KINDS = (".js", ".mjs", ".cjs", ".html", ".htm", ".py")
MAX_BYTES = 400_000
MAX_BLOCKS = 12
_TAG = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.S | re.I)
_FOREIGN = re.compile(r"\bsrc\s*=|\btype\s*=\s*[\"']?(?!module\b|text/javascript|application/javascript)", re.I)
_TEMPLATE = re.compile(r"\{\{|\{%|<%|<\?|%s|%\(\w+\)")  # aún falta rellenarla: tal como está no es JavaScript


def _pages(content: str) -> list[tuple[int, str]]:
    """Los textos de un programa de Python que llevan una página dentro, con su línea. Una f-string está a medias: no se mira."""
    try:
        with warnings.catch_warnings(action="ignore"):
            tree = ast.parse(content)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    pieces = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    texts = [(n.lineno - 1, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and id(n) not in pieces]
    return [(line, text) for line, text in texts if isinstance(text, str) and "<script" in text.lower()]


def blocks(path: Path, content: str) -> list[tuple[str, str]]:
    """Cada trozo de JavaScript, con las líneas vacías que hacen falta para que su número de línea sea el del archivo."""
    if path.suffix in KINDS[:3]:
        return [(content, path.suffix)]
    pages = _pages(content) if path.suffix == ".py" else [(0, content)]
    return [
        ("\n" * (first + page.count("\n", 0, tag.start(2))) + tag[2], ".mjs" if "module" in tag[1].lower() else ".js")
        for first, page in pages
        for tag in _TAG.finditer(page)
        if tag[2].strip() and not _FOREIGN.search(tag[1]) and not _TEMPLATE.search(tag[2])
    ]


async def broken(sandbox: Sandbox, root: Path, path: Path, content: str | None = None) -> str:
    """El primer error de sintaxis, o nada. Si no hay Node, no se puede saber y no se dice nada. `content`: antes de guardarlo."""
    if sandbox.node is None or path.suffix not in KINDS:
        return ""
    if content is None:
        content = path.read_text(encoding="utf-8", errors="replace") if path.stat().st_size <= MAX_BYTES else ""
    if len(content) > MAX_BYTES:
        return ""
    for code, suffix in blocks(path, content)[:MAX_BLOCKS]:
        file = service_folder(root, ".tmp") / f"sintaxis-{time.time_ns()}{suffix}"
        write_file(root, file, code)
        try:
            result = await sandbox.run([str(sandbox.node), "--check", str(file)], root, timeout_s=15)
        except JarvisError:
            return ""
        finally:
            file.unlink(missing_ok=True)
        error = re.search(r"^SyntaxError: (.+)$", result.stderr, re.M)
        if result.ok or error is None:
            continue
        place = re.match(r".*?:(\d+)\n(.*)", result.stderr)
        line, source = (place[1], place[2].strip()) if place else ("?", "")
        if "'<'" in error[1] and re.match(r"(?:return\s*\(?\s*)?<", source):  # JSX: lo entiende su compilador, no Node
            continue
        hint = " Sobra la barra \\ delante de ` y de $" if re.search(r"\\[`$]", source) else ""
        return f"línea {line}: {error[1]}: {source[:120]}.{hint}"
    return ""
