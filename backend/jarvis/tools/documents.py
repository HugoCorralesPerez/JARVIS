"""Conversión de Markdown a documentos entregables (HTML autónomo y Word)."""

from __future__ import annotations

import base64
import io
import re
from html import escape
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token

_md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(["table", "strikethrough"])

STYLE = """
:root{color-scheme:light}
body{font:16px/1.65 system-ui,-apple-system,'Segoe UI',sans-serif;color:#191919;background:#fff;max-width:820px;margin:48px auto;padding:0 28px}
h1{font-size:30px;line-height:1.2;letter-spacing:-.02em;margin:0 0 24px}h2{font-size:21px;margin:40px 0 12px;padding-top:12px;border-top:1px solid #e7e7e7}
h3{font-size:17px;margin:28px 0 8px}table{border-collapse:collapse;width:100%;font-size:14px;margin:18px 0}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #e7e7e7;vertical-align:top}th{font-weight:600;border-bottom-color:#c2c2c2}
code{font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;background:#f4f4f4;padding:2px 5px;border-radius:4px}
pre{background:#f7f7f7;border:1px solid #e7e7e7;border-radius:8px;padding:14px 16px;overflow:auto}pre code{background:none;padding:0}
blockquote{margin:16px 0;padding:2px 18px;border-left:3px solid #c2c2c2;color:#555}img,svg{max-width:100%;height:auto}
@media print{body{margin:0;max-width:none}h2{break-after:avoid}table,pre,svg{break-inside:avoid}}
"""


def _local(source: str, base: Path) -> Path | None:
    """Solo se incrustan imágenes del propio espacio de trabajo."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", source, re.I):
        return None
    path = (base / source).resolve()
    return path if path.is_relative_to(base.resolve()) and path.is_file() and path.stat().st_size < 10_000_000 else None


def to_html(title: str, markdown: str, base: Path) -> str:
    body = _md.render(markdown)

    def embed(match: re.Match[str]) -> str:
        path = _local(match.group(1), base)
        if not path:
            return match.group()
        kind = {"svg": "svg+xml", "jpg": "jpeg"}.get(path.suffix[1:].lower(), path.suffix[1:].lower())
        return f'src="data:image/{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"'

    body = re.sub(r'src="([^"]+)"', embed, body)
    heading = "" if re.search(r"(?m)^#\s", markdown) else f"<h1>{escape(title)}</h1>"
    return (
        f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{escape(title)}</title><style>{STYLE}</style></head><body>{heading}{body}</body></html>"
    )


def to_docx(title: str, markdown: str, base: Path) -> bytes:
    import docx
    from docx.shared import Cm, Pt, RGBColor

    document = docx.Document()
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Helvetica Neue", Pt(11)
    for level in range(1, 5):
        style = document.styles[f"Heading {level}"]
        style.font.name, style.font.color.rgb = "Helvetica Neue", RGBColor(0x19, 0x19, 0x19)
    document.core_properties.title = title
    document.core_properties.author = "JARVIS"
    if not re.search(r"(?m)^#\s", markdown):
        document.add_heading(title, 1)

    def runs(paragraph: Any, inline: Token) -> None:
        bold = italic = strike = False
        href = ""
        for token in inline.children or []:
            if token.type in ("strong_open", "strong_close"):
                bold = token.nesting == 1
            elif token.type in ("em_open", "em_close"):
                italic = token.nesting == 1
            elif token.type in ("s_open", "s_close"):
                strike = token.nesting == 1
            elif token.type == "link_open":
                href = str(token.attrGet("href") or "")
            elif token.type == "link_close":
                if href.startswith(("http://", "https://")):
                    paragraph.add_run(f" ({href})").font.color.rgb = RGBColor(0x66, 0x66, 0x66)
                href = ""
            elif token.type in ("softbreak", "hardbreak"):
                paragraph.add_run("\n" if token.type == "hardbreak" else " ")
            elif token.type == "image":
                path = _local(str(token.attrGet("src") or ""), base)
                if path and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif"):
                    paragraph.add_run().add_picture(str(path), width=Cm(15))
                else:
                    paragraph.add_run(f"[Imagen: {token.content or token.attrGet('src')}]").italic = True
            elif token.content:
                run = paragraph.add_run(token.content)
                run.bold, run.italic, run.font.strike = bold, italic, strike
                if token.type == "code_inline":
                    run.font.name, run.font.size = "Menlo", Pt(9.5)

    tokens = _md.parse(markdown)
    lists: list[str] = []
    quote = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type == "heading_open":
            runs(document.add_heading(level=min(4, int(token.tag[1]))), tokens[index + 1])
            index += 2
        elif token.type in ("bullet_list_open", "ordered_list_open"):
            lists.append("List Bullet" if token.type.startswith("bullet") else "List Number")
        elif token.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif token.type in ("blockquote_open", "blockquote_close"):
            quote += token.nesting
        elif token.type == "paragraph_open":
            depth = f" {min(3, len(lists))}" if len(lists) > 1 else ""
            style = f"{lists[-1]}{depth}" if lists else "Intense Quote" if quote else None
            runs(document.add_paragraph(style=style), tokens[index + 1])
            index += 2
        elif token.type in ("fence", "code_block"):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(token.content.rstrip())
            run.font.name, run.font.size = "Menlo", Pt(9)
        elif token.type == "hr":
            document.add_paragraph("―" * 20)
        elif token.type == "table_open":
            rows: list[list[Token]] = []
            while tokens[index].type != "table_close":
                if tokens[index].type == "tr_open":
                    rows.append([])
                elif tokens[index].type == "inline":
                    rows[-1].append(tokens[index])
                index += 1
            table = document.add_table(rows=0, cols=max(len(r) for r in rows), style="Light Grid Accent 1")
            for number, row in enumerate(rows):
                cells = table.add_row().cells
                for cell, inline in zip(cells, row, strict=False):
                    runs(cell.paragraphs[0], inline)
                    for run in cell.paragraphs[0].runs:
                        run.font.size = Pt(9.5)
                        run.bold = run.bold or number == 0
        index += 1
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
