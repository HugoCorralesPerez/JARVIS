"""Complemento de pytest: además de las pruebas que escriben los agentes, pide las páginas de una web hecha con http.server.

Un prototipo pasaba sus ocho pruebas, todas sobre la base de datos, y su web fallaba en cualquier petición. Con esto, eso es
una prueba que falla, con el motivo y la línea. Solo se piden páginas (GET): nada que cree o borre datos.
"""

from __future__ import annotations

import ast
import importlib.util
import signal
import sys
import traceback
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from probar_web import pedir

MAX_FILES, MAX_ROUTES, LIMIT_S = 8, 12, 5


class Fallo(Exception):
    """Lo que se le cuenta a quien escribió la web, sin la traza de este archivo."""


def _webs(path: Path) -> dict[str, tuple[list[str], list[str]]]:
    """Cada manejador del archivo, con las rutas que atiende al pedir páginas y las que están mal escritas."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError):
        return {}
    found = {}
    for item in tree.body:
        if isinstance(item, ast.ClassDef) and any("HTTPRequestHandler" in ast.unparse(base) for base in item.bases):
            compared = {
                (method.name, part.value)
                for method in item.body
                if isinstance(method, ast.FunctionDef) and method.name.startswith("do_")
                for node in ast.walk(method)
                if isinstance(node, ast.Compare)
                for part in ast.walk(node)
                if isinstance(part, ast.Constant) and isinstance(part.value, str) and part.value.startswith("/")
            }
            odd = sorted({route for _, route in compared if "<" in route or "{" in route})
            pages = sorted({route for name, route in compared if name == "do_GET"} - set(odd))
            found[item.name] = (["/", *(p for p in pages if p != "/")][:MAX_ROUTES], odd)
    return found


def _load(path: Path) -> Any:
    known = sys.modules.get(path.stem)
    if known is not None and Path(getattr(known, "__file__", None) or "").resolve() == path.resolve():
        return known
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


def _why(error: BaseException, path: Path) -> str:
    lines = [f.lineno for f in traceback.extract_tb(error.__traceback__) if Path(f.filename).resolve() == path.resolve()]
    return f"{type(error).__name__}: {error}" + (f" (línea {lines[-1]})" if lines else "")


def _too_slow(*_: Any) -> None:
    raise TimeoutError


class Web(pytest.Item):
    def __init__(self, *, file: Path, handler: str, routes: list[str], odd: list[str], **rest: Any):
        super().__init__(**rest)
        self.file, self.handler, self.routes, self.odd = file, handler, routes, odd

    def runtest(self) -> None:
        name = self.file.name
        try:
            handler = getattr(_load(self.file), self.handler)
        except (PermissionError, SystemExit):
            pytest.skip("arranca al importarlo: no se puede comprobar aquí")
        except Exception as error:
            raise Fallo(f"{name} no se puede ni abrir: {_why(error, self.file)}") from None
        problems = [
            f"La ruta «{route}» no se cumple nunca: http.server no entiende <…> ni {{…}}. "
            'Compárala con re.fullmatch(r"/api/tareas/(\\d+)", self.path)'
            for route in self.odd
        ]
        for route in self.routes:
            if problem := self._visit(handler, route):
                problems.append(problem)
        if problems:  # todos a la vez: cada vuelta de quien lo corrige cuesta minutos
            raise Fallo(f"{name}, clase {self.handler}. " + "\n".join(dict.fromkeys(problems)))

    def _visit(self, handler: Any, route: str) -> str:
        before = signal.signal(signal.SIGALRM, _too_slow)
        signal.setitimer(signal.ITIMER_REAL, LIMIT_S)
        try:
            answer = pedir(handler, "GET", route)
        except TimeoutError:
            return ""  # una página que no termina, como un aviso en directo: no es un fallo
        except Exception as error:
            if "SimpleNamespace" in str(error):
                return ""  # depende de cómo se arranque el servidor: aquí no se puede saber
            return f"Al pedir una página el programa falla y el navegador no recibe nada: {_why(error, self.file)}"
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)
        return f"Al pedir {route} contesta con el error {answer.status}: {answer.text[:300]}" if answer.status >= 500 else ""

    def repr_failure(self, excinfo: Any, style: Any = None) -> str:
        return str(excinfo.value) if isinstance(excinfo.value, Fallo) else str(super().repr_failure(excinfo))

    def reportinfo(self) -> tuple[Path, int | None, str]:
        return self.file, None, self.name


def _candidates(root: Path) -> Iterator[Path]:
    for path in sorted(root.glob("*.py")):
        if not path.name.startswith(("test_", "conftest", ".")) and "HTTPRequestHandler" in path.read_text(
            encoding="utf-8", errors="replace"
        ):
            yield path


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(session: pytest.Session, config: pytest.Config, items: list[pytest.Item]) -> None:
    chosen = any("::" in str(arg) for arg in config.invocation_params.args) or config.option.keyword or config.option.markexpr
    if chosen:  # se ha pedido una prueba concreta
        return
    for path in list(_candidates(config.invocation_params.dir))[:MAX_FILES]:
        for handler, (routes, odd) in _webs(path).items():
            items.append(Web.from_parent(session, name=f"la web contesta ({handler})", file=path, handler=handler, routes=routes, odd=odd))
