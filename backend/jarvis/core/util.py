"""Utilidades sin estado: identificadores, tiempo, JSON y texto."""

from __future__ import annotations

import json
import re
import secrets
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import tzlocal

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    """Identificador ordenable por fecha de creación: prefijo + tiempo + azar."""
    ms = int(time.time() * 1000)
    stamp = ""
    for _ in range(9):
        stamp = _ALPHABET[ms & 31] + stamp
        ms >>= 5
    return f"{prefix}_{stamp}{''.join(secrets.choice(_ALPHABET) for _ in range(8))}"


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utcnow() -> datetime:
    return datetime.now(UTC)


def now_iso() -> str:
    return iso(utcnow())


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def local_tz() -> ZoneInfo:
    return ZoneInfo(tzlocal.get_localzone_name())


def local_now() -> datetime:
    return datetime.now(local_tz())


def today() -> str:
    return local_now().date().isoformat()


def ago(**kwargs: float) -> str:
    return iso(utcnow() - timedelta(**kwargs))


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def slugify(text: str, fallback: str = "elemento", limit: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", strip_accents(text).lower()).strip("-")
    return slug[:limit].strip("-") or fallback


def clip(text: str, limit: int, marker: str = "\n[… recortado …]\n") -> str:
    """Recorta por el centro: el principio y el final suelen llevar lo importante."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.65)
    tail = max(0, limit - head - len(marker))
    return text[:head] + marker + (text[-tail:] if tail else "")


def one_line(text: str, limit: int = 140) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def estimate_tokens(text: str) -> int:
    """Aproximación conservadora para español (unos 3,4 caracteres por token)."""
    return int(len(text) / 3.4) + 1
