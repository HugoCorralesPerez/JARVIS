"""Lectura, búsqueda y escritura de archivos dentro de los límites del espacio de trabajo."""

from __future__ import annotations

import difflib
import fnmatch
import re
import shutil
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ...core.errors import Conflict, Invalid, NotFound
from ...core.redact import redact
from ...core.util import clip
from ...knowledge.parsers import extract
from ..registry import Tool, ToolContext, ToolResult

RICH = {".pdf", ".docx", ".pptx", ".xlsx", ".epub", ".rtf", ".doc", ".odt"}
MAX_TEXT = 5 * 1024**2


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
    find: str = Field(description="Fragmento exacto que existe en el archivo", min_length=1)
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
    base = ctx.workspace.existing(args.path)
    try:
        expression = re.compile(args.text, re.I)
    except re.error:
        expression = re.compile(re.escape(args.text), re.I)
    hits: list[str] = []
    scanned = 0
    started = time.monotonic()
    for path in [base] if base.is_file() else ctx.workspace.files(base):
        if not fnmatch.fnmatch(path.name, args.pattern) or path.stat().st_size > MAX_TEXT:
            continue
        if time.monotonic() - started > 15:
            hits.append("[búsqueda detenida a los 15 s: acota la carpeta o el patrón]")
            break
        try:
            content = read_text(path)
        except Invalid:
            continue
        scanned += 1
        for number, line in enumerate(content.splitlines(), 1):
            if expression.search(line[:2000]):
                hits.append(f"{ctx.workspace.display(path)}:{number}: {line.strip()[:200]}")
                if len(hits) >= 80:
                    break
        if len(hits) >= 80:
            hits.append("[más de 80 coincidencias: afina la búsqueda]")
            break
    return ToolResult("\n".join(hits) or f"Sin coincidencias en {scanned} archivos", {"matches": len(hits)})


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
    before = read_text(path)
    count = before.count(args.find)
    if count == 0:
        raise NotFound(f"Ese fragmento no aparece en {path.name}. Lee el archivo y copia el texto exacto")
    if count > 1:
        raise Conflict(f"El fragmento aparece {count} veces en {path.name}: incluye más contexto para que sea único")
    return before, before.replace(args.find, args.replace, 1)


def edit_preview(ctx: ToolContext, args: EditArgs) -> dict[str, Any]:
    path = ctx.workspace.existing(args.path)
    before, after = _replaced(path, args)
    name = ctx.workspace.display(path)
    return {"title": f"Modificar {name}", "path": name, "diff": redact(_diff(before, after, name))}


def save(ctx: ToolContext, path: Path, content: str | bytes, title: str = "") -> dict[str, Any]:
    """Escritura atómica: o queda el archivo nuevo completo o el anterior intacto."""
    if path.is_dir():
        raise Invalid(f"«{path.name}» es una carpeta")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.parcial")
    if isinstance(content, bytes):
        temporary.write_bytes(content)
    else:
        temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    return ctx.services.artifacts.register(
        path, agent_id=ctx.agent_id, title=title, run_id=ctx.run_id, task_id=ctx.task_id, project_id=ctx.project_id
    )


async def files_write(ctx: ToolContext, args: WriteArgs) -> ToolResult:
    path = ctx.workspace.resolve(args.path, write=True)
    existed = path.exists()
    artifact = save(ctx, path, args.content)
    lines = args.content.count("\n") + 1
    return ToolResult(f"{'Actualizado' if existed else 'Creado'} {ctx.workspace.display(path)} ({lines} líneas)", {"artifact": artifact})


async def files_edit(ctx: ToolContext, args: EditArgs) -> ToolResult:
    ctx.workspace.resolve(args.path, write=True)
    path = ctx.workspace.existing(args.path)
    _, after = _replaced(path, args)
    artifact = save(ctx, path, after)
    return ToolResult(f"Modificado {ctx.workspace.display(path)}", {"artifact": artifact})


def delete_preview(ctx: ToolContext, args: DeleteArgs) -> dict[str, Any]:
    path = ctx.workspace.existing(args.path)
    count = len(ctx.workspace.files(path)) if path.is_dir() else 1
    return {"title": f"Mover {ctx.workspace.display(path)} a la papelera del espacio de trabajo", "files": count}


async def files_delete(ctx: ToolContext, args: DeleteArgs) -> ToolResult:
    ctx.workspace.resolve(args.path, write=True)
    path = ctx.workspace.existing(args.path)
    if path == ctx.workspace.root:
        raise Invalid("No se puede borrar el espacio de trabajo entero")
    bin_folder = ctx.workspace.root / ".papelera" / str(int(time.time() * 1000))
    bin_folder.mkdir(parents=True)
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
        "Busca un texto dentro de los archivos y devuelve archivo, línea y fragmento.",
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
