"""Extracción de texto. Se ejecuta en un proceso aparte, sin red ni escritura (ver `extract`).

Un documento es contenido ajeno: si está corrupto o es malicioso, cae este proceso y no JARVIS.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import re
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.errors import Invalid

CODE = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
    ".sh",
    ".sql",
    ".rs",
    ".go",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".swift",
    ".rb",
    ".php",
    ".kt",
    ".toml",
    ".ini",
    ".cfg",
}
PLAIN = {".txt", ".text", ".log", ".yaml", ".yml", ".json", ".xml", ".srt", ".vtt", ".tex", ".rst"}
SUPPORTED = {
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".csv",
    ".tsv",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".epub",
    ".rtf",
    ".doc",
    ".odt",
    *PLAIN,
    *CODE,
}

MAX_UNZIPPED = 400 * 1024**2
MAX_CHARS = 4_000_000
MAX_ROWS = 20_000


@dataclass
class Section:
    text: str
    heading: str = ""
    page: int | None = None
    kind: str = "prose"  # prose | table | code


@dataclass
class Parsed:
    sections: list[Section] = field(default_factory=list)
    pages: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.sections)


def _check_zip(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        total = sum(i.file_size for i in archive.infolist())
        if total > MAX_UNZIPPED or total > 250 * max(path.stat().st_size, 1):
            raise ValueError("El archivo se expande a un tamaño sospechoso y no se ha abierto")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()[: MAX_CHARS * 2]
    for encoding in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _pdf(path: Path) -> Parsed:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    parsed = Parsed(pages=len(document))
    empty = 0
    for index in range(len(document)):
        page = document[index]
        text = page.get_textpage().get_text_bounded().replace("\r\n", "\n").replace("￾", "")
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # palabras partidas al final de línea
        if text.strip():
            parsed.sections.append(Section(text, page=index + 1))
        else:
            empty += 1
    if empty:
        parsed.warnings.append(
            "El PDF no tiene texto: parece escaneado y haría falta OCR"
            if empty == len(document)
            else f"{empty} de {len(document)} páginas no tienen texto (posibles imágenes escaneadas)"
        )
    return parsed


def _docx(path: Path) -> Parsed:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    _check_zip(path)
    document = docx.Document(str(path))
    parsed = Parsed()
    trail: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        if text := "\n\n".join(buffer).strip():
            parsed.sections.append(Section(text, " › ".join(t for t in trail if t)))
        buffer.clear()

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            style = (block.style.name if block.style else "") or ""
            text = block.text.strip()
            match = re.match(r"(?:Heading|Título|Titulo) (\d)", style)
            if match and text:
                flush()
                depth = int(match.group(1))
                trail[:] = [*trail[: depth - 1], *[""] * (depth - 1 - len(trail)), text]
            elif text:
                buffer.append(f"• {text}" if "List" in style else text)
        elif isinstance(block, Table):
            rows = [" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells) for row in block.rows]
            buffer.append("\n".join(rows))
    flush()
    return parsed


def _pptx(path: Path) -> Parsed:
    from pptx import Presentation

    _check_zip(path)
    parsed = Parsed()
    slides = list(Presentation(str(path)).slides)
    parsed.pages = len(slides)
    for number, slide in enumerate(slides, 1):
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                lines.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                lines += [" | ".join(c.text.strip() for c in row.cells) for row in shape.table.rows]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            lines.append(f"Notas: {slide.notes_slide.notes_text_frame.text.strip()}")
        if lines:
            title = slide.shapes.title.text.strip() if slide.shapes.title else f"Diapositiva {number}"
            parsed.sections.append(Section("\n\n".join(lines), title, number))
    return parsed


def _xlsx(path: Path) -> Parsed:
    from openpyxl import load_workbook

    _check_zip(path)
    parsed = Parsed()
    book = load_workbook(path, read_only=True, data_only=True)
    for sheet in book.worksheets:
        rows = []
        for index, row in enumerate(sheet.iter_rows(values_only=True)):
            if index >= MAX_ROWS:
                parsed.warnings.append(f"Hoja «{sheet.title}»: solo se indexan las primeras {MAX_ROWS} filas")
                break
            if any(v is not None for v in row):
                rows.append(" | ".join("" if v is None else str(v) for v in row))
        if rows:
            parsed.sections.append(Section("\n".join(rows), sheet.title, kind="table"))
    return parsed


def _csv(path: Path) -> Parsed:
    text = _read_text(path)
    try:
        dialect: Any = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = "excel-tab" if path.suffix == ".tsv" else "excel"
    parsed = Parsed()
    rows = []
    for index, row in enumerate(csv.reader(text.splitlines(), dialect)):
        if index >= MAX_ROWS:
            parsed.warnings.append(f"Solo se indexan las primeras {MAX_ROWS} filas")
            break
        if any(cell.strip() for cell in row):
            rows.append(" | ".join(cell.strip() for cell in row))
    parsed.sections.append(Section("\n".join(rows), path.stem, kind="table"))
    return parsed


def _markdown(text: str) -> Parsed:
    parsed = Parsed()
    trail: list[str] = []
    buffer: list[str] = []
    fenced = False

    def flush() -> None:
        if body := "\n".join(buffer).strip():
            parsed.sections.append(Section(body, " › ".join(t for t in trail if t)))
        buffer.clear()

    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        match = None if fenced else re.match(r"(#{1,6})\s+(.+?)\s*#*$", line)
        if match:
            flush()
            depth = len(match.group(1))
            trail[:] = [*trail[: depth - 1], *[""] * (depth - 1 - len(trail)), match.group(2)]
        else:
            buffer.append(line)
    flush()
    return parsed


_MENU = re.compile(r"nav|menu|sidebar|breadcrumb|catlinks|portlet|toolbar|social|share|dropdown|titlebar", re.I)


def _is_menu(tag: Any) -> bool:
    """Un bloque con nombre de menú que casi solo tiene enlaces. Una lista de enlaces que es contenido se conserva."""
    named = " ".join([tag.name, tag.get("id") or "", *(tag.get("class") or [])])
    links = tag.find_all("a") if _MENU.search(named) or tag.get("role") in ("navigation", "menu", "banner") else []
    return len(links) > 4 and sum(len(a.get_text(strip=True)) for a in links) > 0.6 * len(tag.get_text(strip=True))


def html_to_text(html: str) -> tuple[str, str]:
    """(título, texto con encabezados en Markdown), sin menús, scripts ni estilos."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "form", "svg", "iframe", "template"]):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    for tag in root.find_all(True):
        if not tag.decomposed and _is_menu(tag):
            tag.decompose()
    for tag in root.select(".mw-editsection, sup.reference"):  # Wikipedia: «[editar]» y las llamadas a notas
        tag.decompose()
    for level in range(1, 7):
        for tag in root.find_all(f"h{level}"):
            tag.replace_with(f"\n\n{'#' * level} {tag.get_text(' ', strip=True)}\n\n")
    for tag in root.find_all("li"):
        tag.insert_before("\n• ")
    for tag in root.find_all(["p", "div", "br", "tr", "section", "table", "blockquote", "pre"]):
        tag.insert_after("\n")
    for tag in root.find_all(["td", "th"]):
        tag.insert_after(" | ")
    text = re.sub(r"[ \t]+", " ", root.get_text())
    return title, re.sub(r"\s*\n\s*\n\s*", "\n\n", text).strip()


def _epub(path: Path) -> Parsed:
    _check_zip(path)
    parsed = Parsed()
    with zipfile.ZipFile(path) as archive:
        for name in sorted(n for n in archive.namelist() if n.endswith((".xhtml", ".html", ".htm"))):
            _, text = html_to_text(archive.read(name).decode("utf-8", errors="replace"))
            parsed.sections += _markdown(text).sections
    return parsed


def _textutil(path: Path) -> Parsed:
    """RTF, DOC y ODT con el conversor que ya trae macOS."""
    done = subprocess.run(
        ["/usr/bin/textutil", "-convert", "txt", "-stdout", "-encoding", "UTF-8", str(path)],
        capture_output=True,
        timeout=60,
        check=False,
    )
    if done.returncode:
        raise ValueError(done.stderr.decode(errors="replace")[:200] or "textutil no pudo convertirlo")
    return Parsed([Section(done.stdout.decode("utf-8", errors="replace"))])


def parse(path: Path) -> Parsed:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        parsed = _pdf(path)
    elif suffix == ".docx":
        parsed = _docx(path)
    elif suffix == ".pptx":
        parsed = _pptx(path)
    elif suffix == ".xlsx":
        parsed = _xlsx(path)
    elif suffix in (".csv", ".tsv"):
        parsed = _csv(path)
    elif suffix in (".md", ".markdown"):
        parsed = _markdown(_read_text(path))
    elif suffix in (".html", ".htm"):
        title, text = html_to_text(_read_text(path))
        parsed = _markdown(text)
        for section in parsed.sections:
            section.heading = section.heading or title
    elif suffix == ".epub":
        parsed = _epub(path)
    elif suffix in (".rtf", ".doc", ".odt"):
        parsed = _textutil(path)
    elif suffix in CODE:
        parsed = Parsed([Section(_read_text(path), path.name, kind="code")])
    elif suffix in PLAIN:
        parsed = Parsed([Section(_read_text(path))])
    else:
        raise ValueError(f"Formato no admitido: {suffix or 'sin extensión'}")
    kept, total = [], 0
    for section in parsed.sections:
        section.text = section.text.replace("\x00", "")
        if total >= MAX_CHARS:
            parsed.warnings.append("Documento muy largo: se ha indexado solo la primera parte")
            break
        kept.append(section)
        total += len(section.text)
    parsed.sections = kept
    return parsed


# Un documento preparado para tomar el control de este proceso no podría leer tus archivos, escribir, salir a la red
# ni pedir a otro programa que lo haga por él.
_ISOLATION = """
(version 1)
(allow default)
(deny network* file-write* process-exec* mach-lookup mach-register appleevent-send job-creation lsopen signal
  process-info* iokit-open iokit-get-properties nvram*)
(allow process-info* (target same-sandbox))
(allow file-write-data (subpath "/dev"))
(deny file-read-data (subpath (param "HOME")) (subpath (param "DATA")) (subpath "/Volumes"))
(allow file-read-data (subpath (param "ENV")) (subpath (param "PYTHON")) (subpath (param "CODE")) (literal (param "DOC")))
(allow process-exec* (literal (param "EXE")) (literal "/usr/bin/textutil"))
"""
_CODE = Path(__file__).resolve().parents[2]


def isolated(command: list[str], document: Path) -> list[str]:
    """La orden, dentro de un recinto que solo deja leer ese documento."""
    if not os.path.exists("/usr/bin/sandbox-exec"):
        return command
    interpreter = Path(os.path.realpath(sys.executable))
    allowed = {
        "HOME": Path.home(),
        "DATA": Path(os.environ.get("JARVIS_DATA_DIR") or _CODE.parent / "data"),
        "ENV": Path(sys.prefix),
        "PYTHON": interpreter.parents[1],
        "CODE": _CODE,
        "DOC": document,
        "EXE": interpreter,
    }
    definitions = [part for name, path in allowed.items() for part in ("-D", f"{name}={os.path.realpath(path)}")]
    return ["/usr/bin/sandbox-exec", "-p", _ISOLATION, *definitions, *command]


async def extract(path: Path, timeout_s: float = 180) -> Parsed:
    """Analiza el documento en un proceso sin red ni escritura, con tiempo límite."""
    if path.suffix.lower() not in SUPPORTED:
        raise Invalid(f"Formato no admitido: {path.suffix or 'sin extensión'}", code="unsupported_format")
    command = isolated([sys.executable, "-m", "jarvis.knowledge.parsers", str(path.resolve())], path)
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(_CODE),
        env={"PATH": "/usr/bin:/bin", "PYTHONUTF8": "1"},
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout_s)
    except TimeoutError:
        raise Invalid(f"El documento tardó más de {timeout_s:.0f} s en analizarse", code="parse_timeout") from None
    finally:
        if process.returncode is None:
            process.kill()
    if process.returncode:
        lines = stderr.decode(errors="replace").strip().splitlines()
        reason = lines[-1].split(": ", 1)[-1] if lines else f"el analizador terminó con código {process.returncode}"
        raise Invalid(f"No se pudo leer el documento: {reason[:240]}", code="parse_failed")
    data = json.loads(stdout)
    return Parsed([Section(**s) for s in data["sections"]], data["pages"], data["warnings"])


if __name__ == "__main__":
    json.dump(asdict(parse(Path(sys.argv[1]))), sys.stdout, ensure_ascii=False)
