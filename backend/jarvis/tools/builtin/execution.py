"""Ejecución de código, comandos y pruebas, siempre dentro del entorno aislado."""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ...core.errors import Invalid
from ...core.util import clip
from ..registry import MADE_UP, Tool, ToolContext, ToolResult
from ..sandbox import KIT, WEB_TEST, SandboxResult
from ..testbed import fresh_copy, starter
from ..workspace import service_folder, write_file


class CodeArgs(BaseModel):
    code: str = Field(
        description="Programa completo en Python 3.13. Hay numpy, pandas, matplotlib y openpyxl. Sin acceso a internet", min_length=3
    )
    timeout_s: int = Field(60, ge=5, le=300)


class ScriptArgs(BaseModel):
    path: str = Field(description="Script .py o .js del espacio de trabajo")
    args: list[str] = Field(default_factory=list, max_length=20)
    timeout_s: int = Field(60, ge=5, le=300)


class ShellArgs(BaseModel):
    command: str = Field(
        description="Un solo comando, sin tuberías. Permitidos: python, pytest, node, git (solo consulta), "
        "ls, cat, head, tail, wc, grep, find, sort, uniq, diff, cut, stat, du",
        max_length=1000,
    )


class TestArgs(BaseModel):
    path: str = Field(".", description="Archivo o carpeta de pruebas")


async def _launch(
    ctx: ToolContext, argv: list[str], timeout_s: float, cwd: Path | None = None
) -> tuple[SandboxResult, list[dict[str, Any]]]:
    started = time.time() - 1
    result = await ctx.services.sandbox.run(argv, ctx.workspace.root, timeout_s=timeout_s, read_folders=ctx.workspace.read_folders, cwd=cwd)
    created = ctx.services.artifacts.sweep(
        ctx.workspace.root,
        ctx.workspace.files(),
        started,
        agent_id=ctx.agent_id,
        run_id=ctx.run_id,
        task_id=ctx.task_id,
        project_id=ctx.project_id,
    )
    return result, created


_CHANCE = re.compile(r"(?i)\b(?:random|randint|faker)\b|\bsimul|fictici|\bdummy\b")
_NOT_FOUND = re.compile(r"No module named '([A-Za-z_]\w*)|Cannot find (?:module|package) '((?:@[\w.-]+/)?[A-Za-z_][\w.-]*)'")


def _absent(ctx: ToolContext, result: SandboxResult) -> str:
    """Falta una biblioteca: se le dice con qué cuenta, porque instalarla no es posible."""
    found = [m.groups() for m in _NOT_FOUND.finditer(result.stdout + result.stderr)]
    here = {f.stem for f in ctx.workspace.files()} | {p.name for p in ctx.workspace.root.iterdir() if p.is_dir()}
    if python := [m for m in ctx.services.sandbox.absent(p for p, _ in found if p) if m not in here]:
        return f"\n\n{' y '.join(python)} no está en el entorno aislado y no se puede instalar. Reescribe tu código sin eso: tienes {KIT}."
    if packages := sorted({n for _, n in found if n}):
        return f"\n\n{' y '.join(packages)} no está en el entorno aislado y no se puede instalar. Reescribe tu código solo con los módulos de Node (node:http, node:fs, node:test)."
    return ""


def made_up(ctx: ToolContext, code: str) -> str:
    """Quien analiza a veces se fabrica los datos y luego los cuenta como si fueran medidas. Programar con azar, en cambio, es normal."""
    return MADE_UP if ctx.agent_id != "coder" and _CHANCE.search(code) else ""


def _needs_network(result: SandboxResult) -> str:
    """Un servidor o una petición no pueden funcionar aquí: que no lo tome por un fallo de su código."""
    said = result.stdout + result.stderr
    asked = "BaseRequestHandler.__init__()" in said or ("Operation not permitted" in said and re.search(r"socket|urlopen|http", said))
    return f"\n\n{WEB_TEST}." if asked else ""


def _outcome(ctx: ToolContext, result: SandboxResult, created: list[dict[str, Any]], heading: str = "") -> ToolResult:
    text = (heading + "\n" if heading else "") + result.report() + ("" if result.ok else _absent(ctx, result) or _needs_network(result))
    if created:
        text += "\nArchivos creados o modificados: " + ", ".join(Path(a["path"]).name for a in created[:20])
    return ToolResult(
        text, {"exit_code": result.exit_code, "duration_ms": result.duration_ms, "ok": result.ok, "artifacts": [a["id"] for a in created]}
    )


async def code_run(ctx: ToolContext, args: CodeArgs) -> ToolResult:
    script = service_folder(ctx.workspace.root, ".tmp") / f"codigo-{int(time.time() * 1000)}.py"
    write_file(ctx.workspace.root, script, args.code)
    try:
        result, created = await _launch(ctx, [str(ctx.services.sandbox.python), str(script)], args.timeout_s)
    finally:
        script.unlink(missing_ok=True)
    return _outcome(ctx, result, created, made_up(ctx, args.code))


async def script_run(ctx: ToolContext, args: ScriptArgs) -> ToolResult:
    path = ctx.workspace.existing(args.path)
    if path.suffix == ".py":
        argv = [str(ctx.services.sandbox.python), str(path), *args.args]
    elif path.suffix in (".js", ".mjs", ".cjs") and ctx.services.sandbox.node:
        argv = [str(ctx.services.sandbox.node), str(path), *args.args]
    else:
        raise Invalid("Solo se ejecutan scripts de Python (.py) y JavaScript (.js)")
    return _outcome(ctx, *await _launch(ctx, argv, args.timeout_s))


async def shell_run(ctx: ToolContext, args: ShellArgs) -> ToolResult:
    argv = ctx.services.sandbox.parse(args.command)
    return await _tests(ctx, argv, 60) if "pytest" in argv or "--test" in argv else _outcome(ctx, *await _launch(ctx, argv, 60))


def _count(output: str) -> tuple[int, int]:
    """Cuántas pruebas hay y cuántas fallan, según el resumen final de pytest o de Node."""
    last = (output.strip().splitlines() or [""])[-1]
    found = re.findall(r"(\d+) (passed|failed|error)", last)
    found = found or [(number, kind) for kind, number in re.findall(r"(?m)^(?:ℹ|#) (pass|fail) (\d+)", output)]
    return sum(int(n) for n, _ in found), sum(int(n) for n, kind in found if not kind.startswith("pass"))


_SHARED = re.compile(r"UNIQUE constraint failed|database is locked|table \S+ already exists|assert \d+ == \d+")


def _own_data(ctx: ToolContext, output: str) -> str:
    """Las pruebas se estorban porque usan los mismos datos: se le da escrito cómo empezar cada una con los suyos."""
    files = [f for f in ctx.workspace.files() if f.suffix == ".py" and f.stat().st_size < 300_000]
    texts = {f: f.read_text(encoding="utf-8", errors="replace") for f in files[:200]}
    tests = [text for f, text in texts.items() if f.name.startswith("test_")]
    if not _SHARED.search(output) or any("tmp_path" in text for text in tests):
        return ""
    begins = next((begin for f, text in texts.items() if "tmp_path" in (begin := starter(f, text))), "")
    return (
        f"\n\nTus pruebas usan todas los mismos datos y se estorban. Empieza el archivo así y quita lo que ya no haga falta:\n{begins}"
        if begins
        else ""
    )


async def _tests(ctx: ToolContext, argv: list[str], timeout_s: float) -> ToolResult:
    """Cada ronda corre en una copia: lo que escriben las pruebas ni rompe la siguiente ni queda en lo que se entrega."""
    root = str(ctx.workspace.root)
    copy = await asyncio.to_thread(fresh_copy, ctx.workspace)
    try:
        if copy:
            argv = [str(copy) + a[len(root) :] if a == root or a.startswith(f"{root}/") else a for a in argv]
        result, created = await _launch(ctx, argv, timeout_s, copy)
    finally:
        if copy:
            await asyncio.to_thread(shutil.rmtree, copy, ignore_errors=True)
    if copy:
        result.stdout, result.stderr = (text.replace(f"{copy}/", "") for text in (result.stdout, result.stderr))
    return _verdict(ctx, result, created)


def _verdict(ctx: ToolContext, result: SandboxResult, created: list[dict[str, Any]]) -> ToolResult:
    """Lo mismo lance las pruebas con su herramienta o a mano: si pasan o no, y qué mirar si no pasan."""
    total, bad = _count(result.stdout)
    if not total:
        heading = "NO SE HA EJECUTADO NINGUNA PRUEBA"
    else:
        heading = f"TODAS LAS PRUEBAS PASAN: {total}" if result.ok else f"HAY PRUEBAS QUE FALLAN: {bad} de {total}"
    outcome = _outcome(ctx, result, created, heading)
    if not result.ok:  # un modelo pequeño ve que la prueba está mal y, aun así, la deja fallando
        outcome.text += (
            "\n\nMira en cada una qué está mal. Si el código no hace lo que pide el encargo, corrige el código. "
            "Si la prueba espera algo que el encargo no pide, corrige la prueba. Después vuelve a ejecutarlas."
        ) + _own_data(ctx, result.stdout)
    return outcome


async def tests_run(ctx: ToolContext, args: TestArgs) -> ToolResult:
    """Pruebas del software que escriben los agentes: pytest o el ejecutor integrado de Node."""
    path = ctx.workspace.existing(args.path)
    files = [path] if path.is_file() else ctx.workspace.files(path)
    sandbox = ctx.services.sandbox
    if any(f.name.startswith("test_") or f.name.endswith("_test.py") for f in files if f.suffix == ".py"):
        argv = [str(sandbox.python), "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", str(path)]
    elif sandbox.node and (tests := [f for f in files if f.name.endswith((".test.js", ".test.mjs", ".spec.js"))]):
        argv = [str(sandbox.node), "--test", *map(str, tests[:50])]
    else:
        raise Invalid("No hay pruebas: crea archivos test_*.py (pytest) o *.test.js (Node)")
    return await _tests(ctx, argv, 120)


def _code_preview(ctx: ToolContext, args: CodeArgs) -> dict[str, Any]:
    return {"title": "Ejecutar un programa de Python en el entorno aislado", "content": clip(args.code, 12_000), "language": "python"}


def _script_preview(ctx: ToolContext, args: ScriptArgs) -> dict[str, Any]:
    path = ctx.workspace.existing(args.path)
    raw = path.read_bytes()
    return {
        "title": f"Ejecutar {ctx.workspace.display(path)} {' '.join(args.args)}".strip(),
        "content": clip(raw.decode("utf-8", errors="replace"), 12_000),
        "sha256": hashlib.sha256(raw).hexdigest(),  # si cambia algo, también lo que no cabe en pantalla, se vuelve a preguntar
    }


TOOLS = [
    Tool(
        "code_run",
        "Ejecutar código Python",
        "Ejecuta un programa de Python en un entorno aislado sin red y devuelve su salida.",
        3,
        CodeArgs,
        code_run,
        "ejecución",
        timeout_s=320,
        preview=_code_preview,
        scopes=("once", "run"),
    ),
    Tool(
        "script_run",
        "Ejecutar script",
        "Ejecuta un script .py o .js que ya existe en el espacio de trabajo.",
        3,
        ScriptArgs,
        script_run,
        "ejecución",
        timeout_s=320,
        preview=_script_preview,
        scopes=("once", "run"),
    ),
    Tool(
        "shell_run",
        "Ejecutar comando",
        "Ejecuta un comando de la lista permitida en el entorno aislado.",
        3,
        ShellArgs,
        shell_run,
        "ejecución",
        timeout_s=80,
        scopes=("once", "run"),
        preview=lambda ctx, args: {"title": f"Ejecutar: {args.command}"},
    ),
    Tool(
        "tests_run",
        "Ejecutar pruebas",
        "Ejecuta las pruebas automáticas (pytest o node --test) del espacio de trabajo. Si hay una web hecha con http.server, comprueba que contesta.",
        3,
        TestArgs,
        tests_run,
        "ejecución",
        timeout_s=140,
        scopes=("once", "run"),
        max_chars=8000,
        preview=lambda ctx, args: {"title": f"Ejecutar las pruebas de {args.path}"},
    ),
]
