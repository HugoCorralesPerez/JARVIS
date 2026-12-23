"""Utilidades sin estado: identificadores, tiempo, JSON y texto."""

from __future__ import annotations

import json
import re
import secrets
import time
import unicodedata
from datetime import UTC, date, datetime, timedelta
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


WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def human_date(day: str) -> str:
    """«2026-12-22» → «22 de diciembre». El año solo aparece si la fecha queda lejos."""
    value = date.fromisoformat(day[:10])
    text = f"{value.day} de {MONTHS[value.month - 1]}"
    return text if abs((value - local_now().date()).days) < 180 else f"{text} de {value.year}"


def human_day(moment: datetime) -> str:
    """«jueves 24 de diciembre», en el calendario del usuario."""
    local = moment.astimezone(local_tz())
    return f"{WEEKDAYS[local.weekday()]} {human_date(local.date().isoformat())}"


def human_moment(moment: datetime) -> str:
    """«jueves 24 de diciembre a las 9:00», en la hora del reloj del usuario."""
    local = moment.astimezone(local_tz())
    return f"{human_day(local)} {human_time(local.hour, local.minute)}"


def human_time(hour: int, minute: int) -> str:
    return f"a la{'' if hour == 1 else 's'} {hour}:{minute:02}"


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


CLIPPED = "[… recortado …]"  # la pone el programa donde falta texto: si vuelve en lo que escribe un agente, es que lo ha copiado


def clip(text: str, limit: int, marker: str = f"\n{CLIPPED}\n") -> str:
    """Recorta por el centro: el principio y el final suelen llevar lo importante."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.65)
    tail = max(0, limit - head - len(marker))
    return text[:head] + marker + (text[-tail:] if tail else "")


def plain(text: str) -> str:
    """El texto sin las marcas de Markdown, para resúmenes, avisos y recuerdos. Respeta nombres_con_guiones.md."""
    text = re.sub(r"^\s{0,3}(?:#{1,6}|>)\s+", "", text, flags=re.M)
    text = re.sub(r"!?\[([^\]\n]+)\]\([^)\s]*\)", r"\1", text)
    text = re.sub(r"\s*\[\d{1,2}(?:\s*,\s*\d{1,2})*\]", "", text)
    text = re.sub(r"(\*\*|__|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", text)
    return re.sub(r"`([^`\n]+)`", r"\1", text)


def one_line(text: str, limit: int = 140) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def amount(number: int, one: str, many: str = "") -> str:
    """«1 tarea», «3 tareas», «2 por confirmar»."""
    return f"{number} {one if number == 1 else many or one + 's'}"


def estimate_tokens(text: str) -> int:
    """Aproximación conservadora para español (unos 3,4 caracteres por token)."""
    return int(len(text) / 3.4) + 1


def all_required(schema: dict[str, Any]) -> None:
    """Para los formatos que rellena un modelo: ningún campo se puede saltar, aunque aquí tenga un valor por defecto."""
    schema["required"] = list(schema["properties"])
