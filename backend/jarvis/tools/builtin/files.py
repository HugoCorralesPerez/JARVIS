"""Lectura, búsqueda y escritura de archivos dentro de los límites del espacio de trabajo."""

from __future__ import annotations

import ast
import asyncio
import difflib
import json
import re
import shutil
import sys
import tempfile
import time
import warnings
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ...core.errors import Conflict, Invalid, NotFound
from ...core.redact import redact
from ...core.util import clip
from ...knowledge.parsers import extract
from ..javascript import broken
from ..python import unknown_names
from ..registry import Tool, ToolContext, ToolResult
from ..sandbox import KIT
from ..testbed import hand_over, starter
from ..workspace import service_folder, write_file

RICH = {".pdf", ".docx", ".pptx", ".xlsx", ".epub", ".rtf", ".doc", ".odt"}
DEPENDENCIES = re.compile(r"requirements.*\.txt|pyproject\.toml|setup\.(?:py|cfg)|Pipfile|environment\.ya?ml")
MAX_TEXT = 5 * 1024**2
SEARCH_S = 20


class ListArgs(BaseModel):
    path: str = Field(".", description="Carpeta relativa al espacio de trabajo")


class ReadArgs(BaseModel):
    path: str = Field(description="Ruta del archivo")
    start_line: int = Field(1, ge=1, description="Primera línea, para archivos largos")
    max_lines: int = Field(400, ge=1, le=2000)


class SearchArgs(BaseModel):
    text: str = Field(min_length=2, description="Texto o expresión regular que buscar")
    path: str = Field(".", description="Carpeta donde buscar")
    pattern: str = Field("*", description="Filtro de nombre, por ejemplo *.py")


class WriteArgs(BaseModel):
    path: str = Field(description="Ruta relativa, por ejemplo src/app.py", min_length=1)
    content: str = Field(description="Contenido completo del archivo")


class EditArgs(BaseModel):
    path: str
    find: str = Field(description="Fragmento copiado del archivo, lo más corto posible", min_length=1)
    replace: str = Field(description="Texto que lo sustituye")


class DeleteArgs(BaseModel):
    path: str


def read_text(path: Path) -> str:
    if path.is_dir():
        raise Invalid(f"«{path.name}» es una carpeta: usa files_list")
    if path.stat().st_size > MAX_TEXT:
        raise Invalid("El archivo es demasiado grande para leerlo entero")
    data = path.read_bytes()
    if b"\x00" in data[:4096]:
        raise Invalid(f"«{path.name}» es un archivo binario")
    return data.decode("utf-8", errors="replace")


async def files_list(ctx: ToolContext, args: ListArgs) -> ToolResult:
    base = ctx.workspace.existing(args.path)
    if base.is_file():
        return ToolResult(f"{ctx.workspace.display(base)} ({base.stat().st_size} bytes)")
    files = ctx.workspace.files(base)
    lines = [f"{ctx.workspace.display(f)} ({f.stat().st_size} bytes)" for f in files[:200]]
    if len(files) > 200:
        lines.append(f"… y {len(files) - 200} más")
    return ToolResult("\n".join(lines) or "La carpeta está vacía", {"count": len(files)})


async def files_read(ctx: ToolContext, args: ReadArgs) -> ToolResult:
    path = ctx.workspace.existing(args.path)
    if path.suffix.lower() in RICH:
        parsed = await extract(path)
        content = "\n\n".join(f"[p. {s.page}] {s.text}" if s.page else s.text for s in parsed.sections)
    else:
        content = read_text(path)
    lines = content.splitlines()
    chosen = lines[args.start_line - 1 : args.start_line - 1 + args.max_lines]
    more = len(lines) - (args.start_line - 1 + len(chosen))
    note = f"\n[Quedan {more} líneas: sigue desde start_line={args.start_line + len(chosen)}]" if more > 0 else ""
    return ToolResult("\n".join(chosen) + note, {"path": ctx.workspace.display(path), "lines": len(lines)})


async def files_search(ctx: ToolContext, args: SearchArgs) -> ToolResult:
    """En un proceso aparte: la expresión la escribe un modelo y puede ser de las que no terminan nunca."""
    base = ctx.workspace.existing(args.path)
    files = [base] if base.is_file() else await asyncio.to_thread(ctx.workspace.files, base)
    order = {"text": args.text, "pattern": args.pattern, "max_bytes": MAX_TEXT}
    order["files"] = [(str(f), ctx.workspace.display(f)) for f in files]
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(Path(__file__).parent.parent / "grep.py"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(json.dumps(order).encode()), SEARCH_S)
    except TimeoutError:
        raise Invalid("La búsqueda tarda demasiado: usa un texto más sencillo o acota la carpeta") from None
    finally:
        if process.returncode is None:
            process.kill()
    found = json.loads(output)
    return ToolResult("\n".join(found["hits"]) or f"Sin coincidencias en {found['scanned']} archivos", {"matches": found["matches"]})


def _is_change(ctx: ToolContext, raw: str) -> bool:
    """Tocar algo que esta misma misión no creó es modificar, y exige autorización."""
    path = ctx.workspace.resolve(raw, write=True)
    return path.exists() and not ctx.services.artifacts.created_by_run(path, ctx.run_id)


def write_level(ctx: ToolContext, args: Any) -> int:
    return 2 if _is_change(ctx, args.path) else 1


def _diff(before: str, after: str, name: str) -> str:
    lines = difflib.unified_diff(before.splitlines(), after.splitlines(), f"{name} (actual)", f"{name} (propuesto)", lineterm="")
    return clip("\n".join(lines), 12_000)


def write_preview(ctx: ToolContext, args: WriteArgs) -> dict[str, Any]:
    path = ctx.workspace.resolve(args.path, write=True)
    name = ctx.workspace.display(path)
    if not path.exists():
        return {"title": f"Crear {name}", "content": clip(args.content, 8000)}
    return {"title": f"Sobrescribir {name}", "path": name, "diff": redact(_diff(read_text(path), args.content, name))}


def _replaced(path: Path, args: EditArgs) -> tuple[str, str]:
    """El archivo antes y después del cambio. Los espacios pueden no coincidir; si el fragmento no está, se enseña lo más parecido."""
    before = read_text(path)
    lines, find, new = before.split("\n"), args.find, args.replace
    while find.startswith("\n"):
        find, new = find[1:], new.removeprefix("\n")
    while find.endswith("\n"):
        find, new = find[:-1], new.removesuffix("\n")
    wanted = find.split("\n")
    key = [line.strip() for line in wanted]
    places = [i for i in range(len(lines) - len(key) + 1) if [line.strip() for line in lines[i : i + len(key)]] == key] if any(key) else []
    count = before.count(args.find)
    if max(count, len(places)) > 1:
        raise Conflict(f"El fragmento aparece {max(count, len(places))} veces en {path.name}: incluye más contexto para que sea único")
    if places:  # líneas enteras: el texto nuevo toma el sangrado del archivo
        start, end = places[0], places[0] + len(key)
        options = ["\n".join([*lines[:start], *text, *lines[end:]]) for text in _indented(new, wanted, lines[start:end])]
    elif count:
        margin = before[before.rfind("\n", 0, before.index(args.find)) + 1 : before.index(args.find)]
        options = [
            before.replace(args.find, text, 1) for text in (new, re.sub(r"\n(?=[^\n])", "\n" + margin, new) if not margin.strip() else new)
        ]
    else:
        raise NotFound(_closest(path.name, lines, key))
    after = next((option for option in options if not _mistakes(path, option)), options[0])
    if (problem := _unreadable(path, after)) and not _unreadable(path, before):
        raise Invalid(_undone(path.name, problem, before, after))
    return before, after


def _undone(name: str, problem: str, before: str, after: str) -> str:
    """Un archivo que funcionaba no se deja roto: arreglarlo a ciegas le costaba al modelo varios intentos."""
    old, new = [line.strip() for line in before.splitlines()], [line.strip() for line in after.splitlines()]
    least = min(len(old), len(new))
    head = next((i for i in range(least) if old[i] != new[i]), least)
    tail = next((i for i in range(least - head) if old[-1 - i] != new[-1 - i]), least - head)
    added, following = new[head : len(new) - tail], new[len(new) - tail :]
    twice = any(added) and (added == new[:head][-len(added) :] or any(added[-n:] == following[:n] for n in range(1, len(added) + 1)))
    why = (
        "Tu texto nuevo repite líneas que el archivo ya tiene justo después del fragmento: quítalas"
        if twice
        else "Haz el cambio entero de una vez"
    )
    return f"No se ha cambiado nada, porque {name} dejaría de funcionar: {problem}. {why}"


def _indented(new: str, wanted: list[str], found: list[str]) -> list[list[str]]:
    """Las líneas nuevas, con el sangrado que tiene el archivo. Primero, la manera más probable de colocarlas."""
    if not new:
        return [[]]
    margins = [
        tuple(line[: len(line) - len(line.lstrip())] for line in pair) for pair in zip(found, wanted, strict=True) if pair[1].strip()
    ]
    (has, thought), others = margins[0], margins[1:]
    lines, ending = new.split("\n"), "\r" if found[-1].endswith("\r") else ""
    all_moved = [has + line.removeprefix(thought) if line.strip() else line for line in lines]
    only_first = [has + lines[0].lstrip(), *lines[1:]]
    # ¿Las demás líneas ya traen su sangrado? Lo dice el fragmento y, si es de una sola línea, el texto nuevo.
    settled = all(there == given for there, given in others) if others else all(line.startswith(has) for line in lines[1:] if line.strip())
    apart = not others and re.search(r"\n\s*\n\S", new)  # «return suma», y debajo otra función
    versions = [lines] if has == thought else [only_first, all_moved] if settled or apart else [all_moved, only_first]
    return [[line + ending for line in version] for version in versions]


def _closest(name: str, lines: list[str], key: list[str]) -> str:
    """Por qué no se ha cambiado nada, con el texto real a la vista: así no hace falta volver a leer el archivo."""
    lines = lines[:-1] if lines[-1] == "" else lines
    wanted, size = "\n".join(key), len(key)

    def likeness(start: int) -> float:
        return difflib.SequenceMatcher(
            None, "\n".join(line.strip() for line in lines[start : start + size]), wanted, autojunk=False
        ).ratio()

    problem = f"Ese fragmento no aparece en {name} y no se ha cambiado nada."
    if len(lines) > 2000 or len(wanted) > 4000:
        return f"{problem} Lee el archivo y copia el texto exacto"
    best = max(range(max(1, len(lines) - size + 1)), key=likeness)
    if likeness(best) < 0.6:
        best, size = 0, min(len(lines), 60)
    shown = clip("\n".join(lines[best : best + size]), 3000)
    return f"{problem} Líneas {best + 1} a {best + size}, tal como están:\n{shown}\nCopia de ahí el fragmento, o escribe el archivo entero con files_write"


def _unreadable(path: Path, content: str) -> str:
    """El error que impide leer el archivo como lo que es, o nada."""
    if len(content) > 200_000:
        return ""
    try:
        if path.suffix == ".py":
            with warnings.catch_warnings(action="ignore"):
                compile(content, path.name, "exec", dont_inherit=True)  # solo lo analiza: no se ejecuta
        elif path.suffix == ".json":
            json.loads(content)
    except SyntaxError as error:
        return f"no es Python válido. Línea {error.lineno}: {error.msg}: {(error.text or '').strip()[:120]}"
    except (ValueError, RecursionError, MemoryError) as error:
        return f"no se puede leer como {path.suffix[1:]}: {str(error)[:160]}"
    return ""


def _mistakes(path: Path, content: str, before: str = "") -> str:
    """Un error de escritura se dice al momento, sin esperar a ejecutar nada. Lo que ya estaba en tu archivo no se comenta."""
    problem = _unreadable(path, content)
    if not problem and path.suffix == ".py" and len(content) <= 200_000:
        already = unknown_names(before) if before else {}
        odd = [said for name, said in unknown_names(content).items() if name not in already]
        problem = f"usa nombres que no existen: {'; '.join(odd[:8])}. Fallará al llegar ahí." if odd else ""
    return f"\nATENCIÓN: {problem}\nCorrígelo antes de seguir" if problem else ""


async def _dead_page(ctx: ToolContext, path: Path) -> str:
    """Un JavaScript que no se puede leer deja la página entera sin funcionar, y ninguna prueba de Python lo ve."""
    error = await broken(ctx.services.sandbox, ctx.workspace.root, path)
    return f"\nATENCIÓN: su JavaScript no se puede leer y no funcionará. {error}\nCorrígelo antes de seguir" if error else ""


def _foreign(ctx: ToolContext, path: Path, content: str) -> str:
    """Una biblioteca que no está se dice al escribir el archivo, no tres pasos después al ejecutarlo."""
    if path.suffix != ".py" or "ImportError" in content or "ModuleNotFoundError" in content:
        return ""
    try:
        with warnings.catch_warnings(action="ignore"):
            nodes = list(ast.walk(ast.parse(content)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return ""
    names = [a.name for n in nodes if isinstance(n, ast.Import) for a in n.names]
    names += [n.module for n in nodes if isinstance(n, ast.ImportFrom) and n.module and not n.level]
    files = ctx.workspace.files()
    here = {f.stem for f in files} | {part for f in files for part in f.relative_to(ctx.workspace.root).parts[:-1]}
    absent = [name for name in ctx.services.sandbox.absent(names) if name not in here]
    if not absent:
        return ""
    # Si el proyecto del usuario ya cuenta con ella, es cosa suya: se usa aunque aquí no se pueda ejecutar.
    others = [f for f in files if f != path and (f.suffix == ".py" or DEPENDENCIES.fullmatch(f.name))][:80]
    own = "\n".join(f.read_text(encoding="utf-8", errors="replace")[:50_000] for f in others)
    absent = [name for name in absent if not re.search(rf"(?im)^\s*(?:from\s+|import\s+|[\"'])?{re.escape(name)}\b", own)]
    if not absent:
        return ""
    return (
        f"\nATENCIÓN: usa {' y '.join(absent)}, que no está en el entorno aislado y no se puede instalar. "
        f"Escríbelo de nuevo sin eso: tienes {KIT}"
    )


def edit_preview(ctx: ToolContext, args: EditArgs) -> dict[str, Any]:
    path = ctx.workspace.existing(args.path)
    before, after = _replaced(path, args)
    name = ctx.workspace.display(path)
    return {"title": f"Modificar {name}", "path": name, "diff": redact(_diff(before, after, name))}


def save(ctx: ToolContext, path: Path, content: str | bytes, title: str = "") -> dict[str, Any]:
    """Escribe el archivo y lo registra a nombre de quien lo ha hecho."""
    if path.is_dir():
        raise Invalid(f"«{path.name}» es una carpeta")
    write_file(ctx.workspace.root, path, content)
    return ctx.services.artifacts.register(
        path, agent_id=ctx.agent_id, title=title, run_id=ctx.run_id, task_id=ctx.task_id, project_id=ctx.project_id
    )


async def files_write(ctx: ToolContext, args: WriteArgs) -> ToolResult:
    path = ctx.workspace.resolve(args.path, write=True)
    existed = path.exists()
    artifact = save(ctx, path, args.content)
    lines = args.content.count("\n") + 1
    done = f"{'Actualizado' if existed else 'Creado'} {ctx.workspace.display(path)} ({lines} líneas)"
    warning = _mistakes(path, args.content) or _foreign(ctx, path, args.content) or await _dead_page(ctx, path)
    if not existed and not warning and path.suffix == ".py" and (begins := starter(path, args.content)):
        why = "Aquí no hay red: un servidor no arranca y se prueba así, sin arrancarlo. " if "probar_web" in begins else ""
        warning += f"\n{why}Empieza sus pruebas exactamente de este modo, para que cada una tenga sus propios datos:\n{begins}"
    hand_over(ctx.workspace.root, path, args.content)
    return ToolResult(done + warning, {"artifact": artifact})


def _now(before: str, after: str) -> str:
    """Lo cambiado, con dos líneas alrededor. Sin verlo, el modelo releía el archivo a trozos para asegurarse."""
    old, new = before.splitlines(), after.splitlines()
    least = min(len(old), len(new))
    head = next((i for i in range(least) if old[i] != new[i]), least)
    tail = next((i for i in range(least - head) if old[-1 - i] != new[-1 - i]), least - head)
    first, last = max(0, head - 2), min(len(new), len(new) - tail + 2)
    if not 0 < last - first <= 30:
        return ""
    return f"\nAsí queda, líneas {first + 1} a {last}:\n{clip('\n'.join(new[first:last]), 2500)}"


async def files_edit(ctx: ToolContext, args: EditArgs) -> ToolResult:
    ctx.workspace.resolve(args.path, write=True)
    path = ctx.workspace.existing(args.path)
    before, after = _replaced(path, args)
    check = partial(broken, ctx.services.sandbox, ctx.workspace.root, path)
    if (problem := await check(after)) and not await check(before):
        raise Invalid(_undone(path.name, f"su JavaScript no se puede leer. {problem.rstrip('.')}", before, after))
    artifact = save(ctx, path, after)
    hand_over(ctx.workspace.root, path, after)
    warning = _mistakes(path, after, before) or await _dead_page(ctx, path)
    return ToolResult(f"Modificado {ctx.workspace.display(path)}{warning or _now(before, after)}", {"artifact": artifact})


def delete_preview(ctx: ToolContext, args: DeleteArgs) -> dict[str, Any]:
    path = ctx.workspace.existing(args.path)
    count = len(ctx.workspace.files(path)) if path.is_dir() else 1
    return {"title": f"Mover {ctx.workspace.display(path)} a la papelera del espacio de trabajo", "files": count}


async def files_delete(ctx: ToolContext, args: DeleteArgs) -> ToolResult:
    ctx.workspace.resolve(args.path, write=True)
    path = ctx.workspace.existing(args.path)
    if path == ctx.workspace.root:
        raise Invalid("No se puede borrar el espacio de trabajo entero")
    bin_folder = Path(tempfile.mkdtemp(prefix=f"{int(time.time())}-", dir=service_folder(ctx.workspace.root, ".papelera")))
    shutil.move(str(path), bin_folder / path.name)
    return ToolResult(f"{path.name} está en la papelera (.papelera): se puede recuperar")


TOOLS = [
    Tool("files_list", "Listar archivos", "Lista los archivos de una carpeta del espacio de trabajo.", 0, ListArgs, files_list, "archivos"),
    Tool(
        "files_read",
        "Leer archivo",
        "Lee un archivo de texto, código, PDF, Word, Excel o PowerPoint.",
        0,
        ReadArgs,
        files_read,
        "archivos",
        timeout_s=200,
        max_chars=14_000,
    ),
    Tool(
        "files_search",
        "Buscar en archivos",
        "Busca un texto exacto en los archivos de trabajo (código, datos). No busca en los documentos del usuario.",
        0,
        SearchArgs,
        files_search,
        "archivos",
    ),
    Tool(
        "files_write",
        "Escribir archivo",
        "Crea un archivo de texto o código con el contenido completo indicado.",
        1,
        WriteArgs,
        files_write,
        "archivos",
        dynamic_level=write_level,
        preview=write_preview,
    ),
    Tool(
        "files_edit",
        "Modificar archivo",
        "Sustituye un fragmento exacto de un archivo existente por otro texto.",
        2,
        EditArgs,
        files_edit,
        "archivos",
        dynamic_level=write_level,
        preview=edit_preview,
    ),
    Tool(
        "files_delete",
        "Mover a la papelera",
        "Mueve un archivo o carpeta a la papelera del espacio de trabajo.",
        2,
        DeleteArgs,
        files_delete,
        "archivos",
        preview=delete_preview,
    ),
]
