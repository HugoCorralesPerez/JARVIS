"""Entiende un momento dicho en español: «el viernes a las cinco y media de la tarde», «dentro de dos horas», «cada lunes a las 8».

Medido: el modelo pequeño falla una de cada cuatro fechas. Por eso las calcula el programa a partir de tu frase, se las da hechas al
modelo y, si aun así no las copia bien, la herramienta se queda con las de la frase.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .errors import Invalid
from .util import MONTHS, WEEKDAYS, human_moment, strip_accents

REPEATS = {"daily": "cada día", "weekdays": "de lunes a viernes", "weekly": "cada semana", "monthly": "cada mes", "yearly": "cada año"}
_LIMIT = "Un recordatorio se puede repetir cada una o varias horas, cada día, de lunes a viernes, cada semana, cada mes o cada año"
_BY_HEART = (
    "una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve veinte"
)
_WORDS = {word: n for n, word in enumerate(_BY_HEART.split(), 1)} | {
    "un": 1, "uno": 1, "primero": 1, "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticinco": 25, "treinta": 30, "cuarenta y cinco": 45,
    "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "noventa": 90,
}  # fmt: skip
_N = r"(?:\d{1,3}|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")\b"
_H = _N.replace(r"\d{1,3}", r"\d{1,2}(?!\d)").replace(r")\b", ")")  # «13h» no tiene separación
_DAY = "|".join(strip_accents(d) for d in WEEKDAYS)
_MONTH = "|".join(MONTHS)
_PART = r"(?:manana|tarde|noche|madrugada)"

_SPAN = re.compile(
    rf"\b(?:dentro de|en|de aqui a) (?:(?P<half>media hora)|(?P<quarters>un|tres)? ?cuartos? de hora|(?:(?P<hours>{_N}) )?horas?\b(?: y (?P<more>media|cuarto|{_N}))?"
    rf"|(?P<minutes>{_N}) min(?:uto)?s?\b|(?P<days>{_N}) dias?\b|(?P<weeks>{_N}) semanas?\b)"
)
_AT = re.compile(
    rf"\b(?:a|sobre|hacia|para) (?:eso de )?las? (?P<h>{_H})(?!\w{{2}})(?: ?[:.h] ?(?P<mm>[0-5]\d)\b| y (?P<plus>media\b|cuarto\b|{_N})| menos (?P<minus>cuarto\b|{_N}))?"
    rf"(?: ?h(?:oras)?\b)?(?: (?:de|por) la (?P<part>{_PART})\b)?"
)
_WHOLE = re.compile(rf"\b(?P<d>{_N}) de (?P<m>{_MONTH})(?: (?:de|del) (?:ano )?(?P<y>\d{{4}}))?\b")
_SLASH = re.compile(r"\b(?P<d>\d{1,2})[/-](?P<m>\d{1,2})(?:[/-](?P<y>\d{4}|\d{2}))?\b")
_NUMBER = re.compile(
    rf"\b(?:(?:el )?dia (?P<a>{_N})|el (?P<b>\d{{1,2}})(?![\d:.,/%-]))(?! de (?:{_MONTH}))|\b(?P<c>{_N}) de(?:l| cada) mes\b"
)
_OTHER = re.compile(rf"\bcada (?:{_N}) (?:dias?|semanas?|mes(?:es)?|anos?)\b|\bfin(?:es)? de semana\b|\bcada (?:media hora|(?:{_N} )?min)")

_REMINDER = re.compile(
    r"\b(?:recuerda(?:me|nos|melo)|recordar(?:me|nos))(?! (?:que dij\w+|como|cual\w*|quien\w*|cuando|donde|cuant\w*|lo que|el nombre)\b)"
    r"|\b(?:avisa(?:me|nos)|avisar(?:me|nos))(?! (?:cuando|si|en cuanto|al)\b)"
    r"|\b(?:pon|crea|programa|anade|haz)(?:me|nos)? (?:un|una|otro|otra) (?:recordatorio|aviso|alarma)\b"
)


@dataclass(frozen=True)
class Said:
    """Lo dicho, sin rellenar lo que falta."""

    date: str = ""  # AAAA-MM-DD
    time: str = ""  # HH:MM
    in_minutes: int = 0
    repeat: str = "no"
    every_hours: int = 0
    sure: bool = True  # falso si dijo la hora sin aclarar si es de la mañana o de la tarde
    problem: str = ""  # lo ha dicho claro, pero no se puede hacer

    @property
    def complete(self) -> bool:
        return bool(self.time or self.in_minutes or self.every_hours)

    def arguments(self) -> str:
        """Lo mismo, como argumentos para la herramienta."""
        given = {"date": self.date, "time": self.time, "in_minutes": self.in_minutes, "every_hours": self.every_hours}
        given["repeat"] = self.repeat if self.repeat != "no" else ""
        return ", ".join(f"{k}={v}" for k, v in given.items() if v)

    def agrees(self, other: Said) -> bool:
        """¿Lo que se va a programar respeta lo dicho? Solo se compara lo que se dijo."""
        hours = {self.time}
        if self.time and not self.sure:
            hours.add(f"{(int(self.time[:2]) + 12) % 24:02}{self.time[2:]}")
        return (
            (not self.date or self.date == other.date or (self.repeat == "weekly" and _weekday(self.date) == _weekday(other.date)))
            and (not self.time or other.time in hours)
            and self.in_minutes == other.in_minutes
            and self.repeat == other.repeat
            and self.every_hours == other.every_hours
        )


def _weekday(day: str) -> int:
    return date.fromisoformat(day).weekday() if day else -1


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _WORDS[word]


def asks_for_reminder(text: str) -> bool:
    """«Recuérdame llamar al gestor» es un encargo. «Recuérdame qué dijimos» es una pregunta a la memoria."""
    return bool(_REMINDER.search(_plain(text)))


def _plain(text: str) -> str:
    # «qué» y «que» no son lo mismo: el acento se conserva como una marca antes de quitarlos todos.
    marked = re.sub(r"(?i)\b(recu[eé]rdame|recordarme|recu[eé]rdanos) qué\b", r"\1 que dijimos", text)
    return re.sub(r"\s+", " ", strip_accents(marked).lower())


def reminder_text(messages: list[tuple[str, str]]) -> str:
    """El encargo completo a partir de los últimos mensajes (papel, texto): «el lunes, dentista» + «¿a qué hora?» + «a las 10»."""
    said = [(role, text) for role, text in messages if text]
    if not said or said[-1][0] != "user":
        return ""
    last = said[-1][1]
    if asks_for_reminder(last):
        return last
    if len(said) >= 3 and said[-2][0] == "assistant" and "?" in said[-2][1] and asks_for_reminder(said[-3][1]) and len(last) < 80:
        return f"{said[-3][1]}, {last}"
    return ""


def understand(text: str, now: datetime) -> Said | None:
    """Lo que dice la frase sobre cuándo. `None` si dice varias cosas a la vez: entonces no se adivina."""
    t = _plain(text)
    if _OTHER.search(t):
        return Said(problem=_LIMIT)
    if span := _span(t, now):
        return span if len(list(_SPAN.finditer(t))) == 1 else None
    if every := re.search(rf"\bcada (?:(?P<n>{_N}) )?horas?\b", t):
        hours = _number(every["n"]) if every["n"] else 1
        return Said(every_hours=hours) if 24 % hours == 0 and hours < 24 else Said(problem=_LIMIT)
    try:
        days, repeat = _days(t, now), _repeat(t)
    except ValueError:  # 31 de febrero
        return None
    times = {_time(m, t, bool(days - {now.date()}) or repeat != "no", now) for m in _AT.finditer(t)}
    if not times and re.search(r"\bal? mediodia\b", t):
        times = {("12:00", 0, True)}
    if len(days) > 1 or len(times) > 1 or repeat is None:
        return None
    clock, later, sure = next(iter(times), ("", 0, True))
    day = next(iter(days), now.date() if later and repeat == "no" else None)
    return Said(date=(day + timedelta(days=later)).isoformat() if day else "", time=clock, repeat=repeat, sure=sure)


def _span(t: str, now: datetime) -> Said | None:
    found = _SPAN.search(t)
    if not found:
        return None
    if found["days"] or found["weeks"]:
        ahead = _number(found["days"]) if found["days"] else 7 * _number(found["weeks"])
        times = {_time(m, t, True, now) for m in _AT.finditer(t)}
        clock, _, sure = next(iter(times), ("", 0, True))
        return Said(date=(now.date() + timedelta(days=ahead)).isoformat(), time=clock, sure=sure) if ahead and len(times) < 2 else None
    if found["half"]:
        minutes = 30
    elif found["minutes"]:
        minutes = _number(found["minutes"])
    elif "cuarto" in found[0] and "hora y" not in found[0]:
        minutes = 45 if found["quarters"] == "tres" else 15
    else:
        extra = {"media": 30, "cuarto": 15, None: 0}
        more = found["more"]
        minutes = 60 * (_number(found["hours"]) if found["hours"] else 1) + (extra[more] if more in extra else _number(more))
    return Said(in_minutes=minutes) if minutes else None


def _time(found: re.Match[str], t: str, another_day: bool, now: datetime) -> tuple[str, int, bool]:
    """Hora de 24 horas, si pasa al día siguiente («las 12 de la noche») y si no hay duda de que es esa."""
    hour, minute = _number(found["h"]), int(found["mm"] or 0)
    if hour > 24:
        raise ValueError
    if plus := found["plus"]:
        minute = {"media": 30, "cuarto": 15}.get(plus) or _number(plus)
    if minus := found["minus"]:
        hour, minute = hour - 1 or 12, 60 - (15 if minus == "cuarto" else _number(minus))
    around = re.search(rf"\b(?:esta|cada|por la|todas las) ({_PART})s?\b", t)
    part, later = found["part"] or (around[1] if around else ""), 0
    if hour in (0, 24):
        hour, later = 0, int(hour == 24)
    elif part == "tarde" and hour < 12:
        hour += 12
    elif part == "noche":
        hour, later = (0, 1) if hour == 12 else (hour + 12 if 6 <= hour < 12 else hour, 0)
    elif part == "madrugada" and hour == 12:
        hour = 0
    elif not part and hour < 12:
        if another_day:
            hour += 12 if hour < 7 else 0  # «mañana a las 5» casi nunca es de madrugada
        elif (hour, minute) <= (now.hour, now.minute) < (hour + 12, minute):
            hour += 12  # a las diez de la mañana, «a las 5» es esta tarde
    return f"{hour:02}:{minute:02}", later, bool(part) or (hour >= 13 and _number(found["h"]) >= 13)


def _days(t: str, now: datetime) -> set[date]:
    today, found = now.date(), set[date]()
    if "pasado manana" in t:
        found.add(today + timedelta(days=2))
    elif re.search(r"(?<!\bla )(?<!esta )(?<!cada )(?<!pasado )\bmanana\b", t):
        found.add(today + timedelta(days=1))
    elif re.search(rf"\bhoy\b|\besta {_PART}\b", t):
        found.add(today)
    for m in _WHOLE.finditer(t):
        month = MONTHS.index(m["m"]) + 1
        day = date(int(m["y"] or today.year), month, _number(m["d"]))
        found.add(day if m["y"] or day >= today else day.replace(year=day.year + 1))
    for m in _SLASH.finditer(t):
        year = int(m["y"]) + (2000 if len(m["y"]) == 2 else 0) if m["y"] else today.year
        day = date(year, int(m["m"]), int(m["d"]))
        found.add(day if m["y"] or day >= today else day.replace(year=day.year + 1))
    if not found:
        for m in _NUMBER.finditer(t):
            number, first = _number(m["a"] or m["b"] or m["c"]), today.replace(day=1)
            while (number < today.day and first == today.replace(day=1)) or not _fits(first, number):
                first = (first + timedelta(days=32)).replace(day=1)
            found.add(first.replace(day=number))
    names = set(re.findall(rf"\b(?:el|este|proximo|del|los|cada) (?:proximo )?({_DAY})s?\b", t))
    named = [strip_accents(d) for d in WEEKDAYS]
    if found and names:  # «el viernes 1 de enero»: un solo día dicho de dos maneras
        return found if {named[d.weekday()] for d in found} == names else found | {date.min}
    regular = bool(re.search(r"\b(?:los|cada) ", t))
    for name in names:
        ahead = (named.index(name) - today.weekday()) % 7
        found.add(today + timedelta(days=ahead or (0 if regular else 7)))
    return found


def _fits(first: date, day: int) -> bool:
    if not 1 <= day <= 31:
        raise ValueError
    return (first + timedelta(days=day - 1)).month == first.month


def _repeat(t: str) -> str | None:
    if re.search(r"\bde lunes a viernes\b|\bentre semana\b|\bdias? laborables?\b|\bdias de diario\b", t):
        return "weekdays"
    if len(set(re.findall(rf"\b({_DAY})s?\b", t))) > 1:
        return None  # «los martes y los jueves» son dos recordatorios
    if re.search(rf"\b(?:todos los|cada|los) (?:{_DAY})s?\b|\b(?:cada|todas las) semanas?\b", t):
        return "weekly"
    if re.search(r"\bcada mes\b|\btodos los meses\b|\bmensual(?:mente)?\b|\bdel mes\b", t):
        return "monthly"
    if re.search(r"\bcada ano\b|\btodos los anos\b|\banual(?:mente)?\b", t):
        return "yearly"
    if re.search(
        rf"\btodos los dias\b|\bcada dia\b|\ba diario\b|\bdiariamente\b|\bcada {_PART}\b|\btodas las (?:mananas|tardes|noches)\b", t
    ):
        return "daily"
    return "no"


# ── De lo dicho a una cita ───────────────────────────────────────────
def first(said: Said, now: datetime) -> datetime:
    """La primera vez. Lo que falta no se inventa: se pregunta."""
    if said.in_minutes:
        return (now + timedelta(minutes=said.in_minutes, seconds=59)).replace(second=0, microsecond=0)  # nunca antes de lo pedido
    if said.every_hours and not said.time:
        return (now + timedelta(hours=said.every_hours)).replace(second=0, microsecond=0)
    hour = re.fullmatch(r"([01]?\d|2[0-3])[:.h]([0-5]\d)", said.time.strip())
    if not hour:
        raise Invalid("La hora se escribe HH:MM" if said.time.strip() else "Falta la hora: pregúntasela al usuario")
    moment = now.replace(hour=int(hour[1]), minute=int(hour[2]), second=0, microsecond=0)
    if not said.date.strip():
        return moment if moment > now else moment + timedelta(days=1)
    try:
        day = date.fromisoformat(said.date.strip())
    except ValueError:
        raise Invalid("El día se escribe AAAA-MM-DD") from None
    moment = moment.replace(year=day.year, month=day.month, day=day.day)
    if moment <= now and said.repeat == "no" and not said.every_hours:
        raise Invalid(f"Ese momento ya ha pasado. Ahora es {human_moment(now)} ({now:%Y-%m-%d})")
    return moment


def trigger(said: Said, now: datetime) -> tuple[str, dict[str, Any]]:
    """El disparador de una automatización que se cumple cuando se ha dicho."""
    moment = first(said, now)
    if said.every_hours:
        hours = sorted((moment.hour + n) % 24 for n in range(0, 24, said.every_hours))
        return "trigger.schedule", {"cron": f"{moment.minute} {','.join(map(str, hours)) if said.every_hours > 1 else '*'} * * *"}
    if said.repeat == "no":
        return "trigger.once", {"at": f"{moment:%Y-%m-%dT%H:%M}"}
    days = {
        "daily": "* * *",
        "weekdays": "* * 1-5",
        "weekly": f"* * {moment.isoweekday() % 7}",
        "monthly": f"{moment.day} * *",
        "yearly": f"{moment.day} {moment.month} *",
    }[said.repeat]
    return "trigger.schedule", {"cron": f"{moment.minute} {moment.hour} {days}"}
