"""División en fragmentos que respetan la estructura: apartados, párrafos, filas de tabla y líneas de código."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .parsers import Section

# Medido con EmbeddingGemma: los fragmentos de 1400 caracteres diluyen el tema y pierden aciertos; por debajo de 600 falta contexto.
TARGET = 800
OVERLAP = 120


@dataclass
class Chunk:
    text: str
    heading: str
    page: int | None


def _units(text: str, limit: int) -> list[str]:
    """Trozos indivisibles: párrafos; si son largos, frases; y si siguen siéndolo, cortes por palabras."""
    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= limit:
            units.append(paragraph)
            continue
        for sentence in re.split(r"(?<=[.!?…:;])\s+|\n", paragraph):
            sentence = sentence.strip()
            while len(sentence) > limit:
                cut = sentence.rfind(" ", 0, limit)
                cut = cut if cut > limit // 2 else limit
                units.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                units.append(sentence)
    return units


def _tail(text: str) -> str:
    """Final del fragmento anterior, empezando en un límite natural, para no perder el hilo."""
    if len(text) <= OVERLAP:
        return ""
    tail = text[-OVERLAP:]
    boundary = re.search(r"(?<=[.!?…])\s+|\n", tail)
    return tail[boundary.end() :].strip() if boundary else tail[tail.find(" ") + 1 :].strip()


def _lines(section: Section, header: str = "") -> list[Chunk]:
    chunks: list[Chunk] = []
    buffer: list[str] = []
    size = 0
    for line in section.text.splitlines():
        line = line[: TARGET * 2]
        if buffer and size + len(line) > TARGET:
            chunks.append(Chunk("\n".join(([header] if header and chunks else []) + buffer), section.heading, section.page))
            buffer, size = [], 0
        buffer.append(line)
        size += len(line) + 1
    if any(line.strip() for line in buffer):
        chunks.append(Chunk("\n".join(([header] if header and chunks else []) + buffer), section.heading, section.page))
    return chunks


def split(sections: list[Section]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        if section.kind == "table":
            chunks += _lines(section, header=section.text.splitlines()[0] if section.text else "")
            continue
        if section.kind == "code":
            chunks += _lines(section)
            continue
        current = ""
        for unit in _units(section.text, TARGET):
            if current and len(current) + len(unit) + 2 > TARGET:
                chunks.append(Chunk(current, section.heading, section.page))
                current = _tail(current)
            current = f"{current}\n\n{unit}" if current else unit
        if current.strip():
            chunks.append(Chunk(current, section.heading, section.page))
    return chunks
