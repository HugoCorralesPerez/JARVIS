"""Análisis de datos y generación de documentos y gráficos."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ...core.errors import Invalid
from ..charts import Chart, Series, render
from ..datasets import Dataset, table_text
from ..documents import to_docx, to_html
from ..registry import NO_SOURCES, Tool, ToolContext, ToolResult
from .files import save, write_level


class ProfileArgs(BaseModel):
    path: str = Field(description="Archivo CSV, Excel, JSON, Parquet o base de datos SQLite")


class QueryArgs(BaseModel):
    path: str = Field(description="Archivo de datos o base de datos SQLite")
    sql: str = Field(description="Consulta SELECT. En CSV, Excel, JSON y Parquet la tabla se llama datos")


class ChartArgs(BaseModel):
    path: str = Field(description="Archivo con los datos")
    sql: str = Field(description="SELECT cuya primera columna son las etiquetas y las demás (1 a 4) los valores numéricos")
    kind: Literal["bar", "line", "scatter", "histogram"] = Field(
        description="bar: comparar categorías; line: evolución en el tiempo; scatter: relación entre dos números; histogram: distribución"
    )
    title: str = Field(max_length=120)
    output: str = Field(description="Nombre del archivo de salida, por ejemplo ventas.svg")
    unit: str = Field("", description="Unidad de los valores, por ejemplo euros", max_length=40)


class DocumentArgs(BaseModel):
    path: str = Field(description="Nombre del archivo: .md, .docx o .html según el formato deseado")
    title: str = Field(max_length=160)
    markdown: str = Field(description="Contenido completo en Markdown", min_length=20)


async def data_profile(ctx: ToolContext, args: ProfileArgs) -> ToolResult:
    path = ctx.workspace.existing(args.path)

    def work() -> str:
        with Dataset(path) as dataset:
            return dataset.profile()

    return ToolResult(await asyncio.to_thread(work))


async def data_query(ctx: ToolContext, args: QueryArgs) -> ToolResult:
    path = ctx.workspace.existing(args.path)

    def work() -> tuple[list[str], list[tuple[Any, ...]]]:
        with Dataset(path) as dataset:
            return dataset.query(args.sql)

    columns, rows = await asyncio.to_thread(work)
    return ToolResult(
        f"{len(rows)} filas\n{table_text(columns, rows)}" if rows else "La consulta no devuelve filas",
        {"columns": columns, "rows": rows[:200], "total": len(rows)},
    )


async def data_chart(ctx: ToolContext, args: ChartArgs) -> ToolResult:
    source = ctx.workspace.existing(args.path)
    output = ctx.workspace.resolve(args.output if args.output.endswith(".svg") else f"{Path(args.output).with_suffix('.svg')}", write=True)

    def work() -> tuple[str, int, str]:
        with Dataset(source) as dataset:
            columns, rows = dataset.query(args.sql, limit=5000)
        if not rows:
            raise Invalid("La consulta no devuelve datos que representar")
        if args.kind == "histogram":
            labels: list[Any] = [str(i) for i in range(len(rows))]
            series = [Series(columns[-1], [r[-1] for r in rows])]
        else:
            if len(columns) < 2:
                raise Invalid("La consulta debe devolver al menos dos columnas: etiquetas y valores")
            labels = [r[0] for r in rows]
            series = [Series(name, [r[i + 1] for r in rows]) for i, name in enumerate(columns[1:])]
        numeric = [v for s in series for v in s.values if v is not None]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in numeric):
            raise Invalid(f"Las columnas de valores deben ser numéricas: {', '.join(columns[1:])}")
        chart = Chart(args.kind, args.title, labels, series, y_label=args.unit)
        try:
            return render(chart), len(rows), table_text(columns, rows, 12)
        except (ValueError, TypeError) as error:
            raise Invalid(str(error)) from None

    svg, count, table = await asyncio.to_thread(work)
    artifact = save(ctx, output, svg, args.title)
    return ToolResult(
        f"Gráfico guardado en {ctx.workspace.display(output)} con {count} puntos. Datos representados:\n{table}", {"artifact": artifact}
    )


def _text(ctx: ToolContext, args: DocumentArgs) -> str:
    """Lo que se guarda. Si se investigó sin fuentes, el documento lo dice, se acuerde el modelo o no."""
    markdown = ctx.sources.clean(args.markdown.strip())
    if NO_SOURCES in markdown or not ctx.unsourced():
        return markdown
    why = "" if ctx.services.settings.integrations.web else " Internet está apagado y no se ha usado ningún documento tuyo."
    note = f"> {NO_SOURCES}{why} Lo que sigue es conocimiento general del modelo: compruébalo antes de decidir con ello."
    first, _, rest = markdown.partition("\n")
    return f"{first}\n\n{note}\n\n{rest.strip()}" if first.startswith("# ") else f"{note}\n\n{markdown}"


async def document_create(ctx: ToolContext, args: DocumentArgs) -> ToolResult:
    path = ctx.workspace.resolve(args.path, write=True)
    suffix, markdown = path.suffix.lower(), _text(ctx, args)
    content: str | bytes
    if suffix == ".docx":
        content = await asyncio.to_thread(to_docx, args.title, markdown, ctx.workspace.root)
    elif suffix == ".html":
        content = to_html(args.title, markdown, ctx.workspace.root)
    elif suffix == ".md":
        content = markdown if markdown.startswith("#") else f"# {args.title}\n\n{markdown}"
    else:
        raise Invalid("El documento debe terminar en .md, .docx o .html")
    artifact = save(ctx, path, content, args.title)
    return ToolResult(f"Documento guardado en {ctx.workspace.display(path)} ({artifact['size']} bytes)", {"artifact": artifact})


def _document_preview(ctx: ToolContext, args: DocumentArgs) -> dict[str, Any]:
    path = ctx.workspace.resolve(args.path, write=True)
    verb = "Sobrescribir" if path.exists() else "Crear"
    before = {"size": path.stat().st_size, "modified": path.stat().st_mtime} if path.exists() else {}
    return {"title": f"{verb} {ctx.workspace.display(path)}", "content": _text(ctx, args)[:8000], **before}


def _chart_level(ctx: ToolContext, args: ChartArgs) -> int:
    return write_level(ctx, DocumentArgs.model_construct(path=str(Path(args.output).with_suffix(".svg")), title="", markdown=""))


TOOLS = [
    Tool(
        "data_profile",
        "Analizar datos",
        "Describe un conjunto de datos: tablas, columnas, tipos, rangos, vacíos y una muestra. Úsala siempre antes de consultar.",
        0,
        ProfileArgs,
        data_profile,
        "datos",
        timeout_s=90,
        max_chars=9000,
    ),
    Tool(
        "data_query",
        "Consultar datos",
        "Ejecuta una consulta SQL de solo lectura sobre CSV, Excel, JSON, Parquet o SQLite. Calcula aquí todas las cifras: no las estimes.",
        0,
        QueryArgs,
        data_query,
        "datos",
        timeout_s=60,
    ),
    Tool(
        "data_chart",
        "Crear gráfico",
        "Dibuja un gráfico SVG a partir de una consulta SQL.",
        1,
        ChartArgs,
        data_chart,
        "datos",
        dynamic_level=_chart_level,
    ),
    Tool(
        "document_create",
        "Crear documento",
        "Crea un documento o informe (.md, .docx o .html) a partir de Markdown. Las imágenes se insertan con ![texto](archivo.svg).",
        1,
        DocumentArgs,
        document_create,
        "documentos",
        dynamic_level=write_level,
        preview=_document_preview,
    ),
]
