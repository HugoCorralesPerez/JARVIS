"""El banco de pruebas: dónde corren las pruebas que escriben los agentes y con qué empiezan.

Un modelo pequeño se atascaba siempre en lo mismo: todas sus pruebas usaban la misma base de datos del disco. Se pisaban
unas a otras y lo que dejaba una ronda rompía la siguiente. Aquí cada ronda corre en una copia desechable de la carpeta, y
quien programa recibe escrito el principio de sus pruebas, con los nombres de su propio código.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import tempfile
import warnings
from collections.abc import Iterable, Iterator
from contextlib import suppress
from pathlib import Path

from .sandbox import KIT_FOLDER
from .workspace import Workspace, service_folder, write_file

MAX_FILES, MAX_BYTES = 3000, 50_000_000
FRESH = 'tmp_path / "prueba.db"'
_DATABASE = re.compile(r"\.(?:db|sqlite3?)\b|:memory:")
_PLACE = re.compile(r"(?i)(?:^|_)(?:db|bd|database|path|ruta|archivo|file|fichero|filename)(?:_|$)")
_ROUTE = re.compile(r"""self\.path\s*==\s*["'](/[^"'<{]*)["']""")


def fresh_copy(workspace: Workspace) -> Path | None:
    """Copia de la carpeta para una ronda de pruebas. Nada si es demasiado grande para copiarla cada vez."""
    files = workspace.files()
    if len(files) > MAX_FILES or sum(f.lstat().st_size for f in files) > MAX_BYTES:
        return None
    copy = Path(tempfile.mkdtemp(prefix="pruebas-", dir=service_folder(workspace.root, ".tmp")))
    for file in files:
        target = copy / file.relative_to(workspace.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, target, follow_symlinks=False)
        if file.name == "package.json" and (file.parent / "node_modules").is_dir():
            (target.parent / "node_modules").symlink_to(file.parent / "node_modules")
    return copy


def hand_over(root: Path, test: Path, content: str) -> None:
    """Si sus pruebas usan `probar_web`, se deja al lado: así también funcionan fuera de JARVIS."""
    beside = test.parent / "probar_web.py"
    if test.suffix == ".py" and re.search(r"(?m)^\s*(?:from|import) probar_web\b", content) and not beside.exists():
        kit = KIT_FOLDER / "probar_web.py"
        write_file(root, beside, kit.read_bytes())
        os.utime(beside, (kit.stat().st_mtime,) * 2)  # no lo ha hecho el agente: que no cuente como trabajo suyo


def _tree(source: str) -> ast.Module | None:
    try:
        with warnings.catch_warnings(action="ignore"):
            return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _modules(path: Path, tree: ast.Module) -> dict[str, ast.Module]:
    """Este archivo y los que importa de su misma carpeta."""
    found = {path.stem: tree}
    names = [a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names]
    names += [n.module for n in tree.body if isinstance(n, ast.ImportFrom) and n.module and not n.level]
    for name in names:
        other = path.parent / f"{name}.py"
        if name in found or not name.isidentifier() or not other.is_file() or other.is_symlink():
            continue
        with suppress(OSError):
            if parsed := _tree(other.read_text(encoding="utf-8", errors="replace")[:200_000]):
                found[name] = parsed
    return found


def _assigned(body: Iterable[ast.stmt]) -> Iterator[tuple[str, ast.expr]]:
    for node in body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            yield node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            yield node.target.id, node.value


def _place(function: ast.FunctionDef) -> str:
    """El parámetro por el que recibe dónde está la base de datos."""
    args = function.args
    positional = [*args.posonlyargs, *args.args]
    values = dict(zip([a.arg for a in positional[len(positional) - len(args.defaults) :]], args.defaults, strict=True))
    names = [a.arg for a in positional if a.arg != "self"]
    named = [n for n in names if n in values and _DATABASE.search(ast.unparse(values[n]))]
    return next(iter(named or [n for n in names if _PLACE.search(n)]), "")


def _called(value: ast.AST) -> str:
    if not isinstance(value, ast.Call):
        return ""
    return value.func.id if isinstance(value.func, ast.Name) else value.func.attr if isinstance(value.func, ast.Attribute) else ""


def starter(path: Path, content: str) -> str:
    """El principio de las pruebas de este archivo: cada una con sus datos vacíos y, si es una web, pidiéndole páginas."""
    tree = _tree(content)
    if tree is None or not path.stem.isidentifier() or path.name.startswith(("test_", "conftest")) or path.stem == "probar_web":
        return ""
    modules = _modules(path, tree)
    classes = [(name, c) for name, module in modules.items() for c in module.body if isinstance(c, ast.ClassDef)]
    handler = next((c for name, c in classes if name == path.stem and any("HTTPRequestHandler" in ast.unparse(b) for b in c.bases)), None)
    stores = {  # clases que abren una base de datos donde se les diga
        c.name: (name, place)
        for name, c in classes
        if "sqlite3.connect(" in ast.unparse(c)
        for method in c.body
        if isinstance(method, ast.FunctionDef) and method.name == "__init__" and (place := _place(method))
    }
    if handler is None and not stores and "sqlite3" not in content:
        return ""

    places: list[str] = []
    prepared: list[str] = []
    fresh: list[str] = []
    for name, module in modules.items():
        functions = [n for n in module.body if isinstance(n, ast.FunctionDef)]
        shared = {g for f in ast.walk(module) if isinstance(f, ast.Global) for g in f.names}
        bodies = [(name, module.body), *((f"{name}.{c.name}", c.body) for n, c in classes if n == name and c.name not in stores)]
        for owner, body in bodies:
            for target, value in _assigned(body):
                source, called = ast.unparse(value), _called(value)
                if called in stores:
                    fresh.append(
                        f'monkeypatch.setattr({owner}, "{target}", {stores[called][0]}.{called}({stores[called][1]}=str({FRESH})))'
                    )
                elif _DATABASE.search(source) and "connect(" not in source:
                    places.append(f'monkeypatch.setattr({owner}, "{target}", {FRESH if "Path(" in source else f"str({FRESH})"})')
                elif source in ("[]", "{}", "set()", "list()", "dict()") or (target in shared and isinstance(value, ast.Constant)):
                    fresh.append(f'monkeypatch.setattr({owner}, "{target}", {source})')
        for function in functions:
            if "CREATE TABLE" in ast.unparse(function).upper():
                place, needed = _place(function), len(function.args.args) - len(function.args.defaults)
                if place or not needed:
                    prepared.append(f"{name}.{function.name}({f'{place}=str({FRESH})' if place else ''})")
        inside = [n for f in ast.walk(module) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)]
        if any(  # la ruta está escrita dentro de una función: solo cambia si cambia la carpeta
            isinstance(n, ast.Call)
            and (
                (_called(n) == "connect" and n.args and isinstance(n.args[0], ast.Constant))
                or (_called(n) in stores and not n.args and not n.keywords)
            )
            for n in inside
        ):
            places.insert(0, "monkeypatch.chdir(tmp_path)")

    lines = [
        "import pytest",
        "",
        *(
            f"import {name}"
            for name in sorted(modules)
            if any(f"{name}." in x or f"({name}," in x for x in (*places, *prepared, *fresh)) or name == path.stem
        ),
    ]
    if handler:
        lines.append("from probar_web import pedir")
    if reset := list(dict.fromkeys((*places, *prepared, *fresh))):
        asks = "tmp_path, monkeypatch" if any("tmp_path" in r for r in reset) else "monkeypatch"
        lines += ["", "", "@pytest.fixture(autouse=True)", f"def datos_vacios({asks}):", *(f"    {r}" for r in reset)]
    elif stores:
        name, (module_name, place) = next(iter(stores.items()))
        lines += ["", "", "@pytest.fixture", "def base_vacia(tmp_path):", f"    return {module_name}.{name}({place}=str({FRESH}))"]
        if module_name != path.stem:
            lines.insert(2, f"import {module_name}")
    if handler:
        methods = {m.name: ast.unparse(m) for m in handler.body if isinstance(m, ast.FunctionDef)}
        page, form = ((_ROUTE.search(methods.get(m, "")) or [None, "/"])[1] for m in ("do_GET", "do_POST"))
        web = f"{path.stem}.{handler.name}"
        lines += ["", "", "def test_la_web_contesta():", f'    assert pedir({web}, "GET", "{page}").status == 200']
        lines += ["", "", f'# Sigue así con lo demás: r = pedir({web}, "POST", "{form}", {{…}}), y mira r.status y r.json()']
    return "\n".join(lines) if handler or reset or stores else ""
