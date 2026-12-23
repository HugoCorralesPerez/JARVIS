"""Nombres que un programa de Python usa y nadie define: fallan al llegar a esa línea, a veces en la última pantalla."""

from __future__ import annotations

import ast
import builtins
import difflib
import re
import symtable
import warnings
from collections.abc import Iterator

_ALWAYS = {*dir(builtins), "__file__", "__path__", "__annotations__", "__class__", "__module__", "__qualname__", "__builtins__"}
_DYNAMIC = re.compile(r"\b(?:exec|globals|locals|vars|__getattr__|NameError)\b")  # puede definirlos de otra manera


def _tables(table: symtable.SymbolTable) -> Iterator[symtable.SymbolTable]:
    yield table
    for child in table.get_children():
        yield from _tables(child)


def unknown_names(source: str) -> dict[str, str]:
    """Cada nombre desconocido y cómo contarlo: su línea y el parecido que sí existe. Ante la duda, no dice nada."""
    try:
        with warnings.catch_warnings(action="ignore"):
            tree = ast.parse(source)
            tables = list(_tables(symtable.symtable(source, "programa", "exec")))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return {}
    nodes = list(ast.walk(tree))
    if _DYNAMIC.search(source) or any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in nodes):
        return {}
    given = {s.get_name() for s in tables[0].get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    symbols = [s for t in tables for s in t.get_symbols()]
    given |= {s.get_name() for s in symbols if s.is_declared_global() and (s.is_assigned() or s.is_imported())}
    used = {s.get_name() for s in symbols if s.is_referenced() and s.is_global() and not s.is_assigned() and not s.is_parameter()}
    if not (unknown := used - given - _ALWAYS):
        return {}
    real = given | {s.get_name() for s in symbols if s.is_assigned() or s.is_parameter()} | set(dir(builtins))
    lines: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in unknown:
            lines[node.id] = min(node.lineno, lines.get(node.id, node.lineno))
    found = {}
    for name, line in sorted(lines.items(), key=lambda item: item[1]):
        like = difflib.get_close_matches(name, sorted(real - {name}), 1, 0.8)
        found[name] = f"«{name}» en la línea {line}" + (f" (¿«{like[0]}»?)" if like else "")
    return found
