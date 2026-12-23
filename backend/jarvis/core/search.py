"""Piezas comunes de la búsqueda híbrida (texto + significado)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .util import strip_accents

STOPWORDS = frozenset(
    [
        "a",
        "al",
        "algo",
        "ante",
        "aquel",
        "como",
        "con",
        "contra",
        "cual",
        "cuando",
        "de",
        "del",
        "desde",
        "donde",
        "dos",
        "el",
        "ella",
        "ellas",
        "ellos",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "ese",
        "eso",
        "esta",
        "estan",
        "este",
        "esto",
        "fue",
        "ha",
        "han",
        "hasta",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "me",
        "mi",
        "mis",
        "muy",
        "no",
        "nos",
        "o",
        "para",
        "pero",
        "por",
        "porque",
        "que",
        "quien",
        "se",
        "ser",
        "si",
        "sin",
        "sobre",
        "son",
        "su",
        "sus",
        "tambien",
        "te",
        "tiene",
        "todo",
        "tu",
        "tus",
        "un",
        "una",
        "uno",
        "unos",
        "y",
        "ya",
        "the",
        "of",
        "and",
        "to",
        "in",
        "is",
        "it",
        "for",
        "on",
        "with",
        "as",
        "at",
        "by",
        "an",
        "be",
        "this",
        "that",
        "from",
        "or",
        "are",
        "was",
    ]
)


def fts_query(text: str, limit: int = 12) -> str:
    """Convierte lenguaje natural en consulta FTS5 segura, tolerante a plurales y acentos."""
    terms: list[str] = []
    for token in re.findall(r"[a-z0-9]+", strip_accents(text).lower()):
        if len(token) < 2 or token in STOPWORDS or token in terms:
            continue
        terms.append(token)
    parts = []
    for token in terms[:limit]:
        stem = re.sub(r"(?:es|s)$", "", token) if len(token) > 4 and token.isalpha() else token
        parts.append(f'"{stem}"*' if len(stem) >= 4 else f'"{stem}"')
    return " OR ".join(parts)


def fuse(rankings: Iterable[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion: combina listas ordenadas sin tener que comparar sus puntuaciones."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position + 1)
    return scores
