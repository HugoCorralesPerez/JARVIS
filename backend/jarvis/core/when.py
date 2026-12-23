"""Entiende un momento dicho en español: «el viernes a las cinco y media de la tarde», «dentro de dos horas», «cada lunes a las 8».

Medido: el modelo pequeño falla una de cada cuatro fechas. Por eso las calcula el programa a partir de tu frase, se las da hechas al
modelo y, si aun así no las copia bien, la herramienta se queda con las de la frase.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from .errors import Invalid
from .util import MONTHS, WEEKDAYS, human_moment, loads, local_now, strip_accents

_LIMIT = "Un recordatorio se puede repetir cada una o varias horas, cada día, de lunes a viernes, cada semana, cada mes o cada año"
_UNITS = ["una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"]
_TEENS = ["diez", "once", "doce", "trece", "catorce", "quince", "dieciseis", "diecisiete", "dieciocho", "diecinueve", "veinte"]
_TENS = {"veinti": 20, "treinta y ": 30, "cuarenta y ": 40, "cincuenta y ": 50}
_WORDS = {
    **{word: n for n, word in enumerate(_UNITS + _TEENS, 1)},
    **{tens + unit: value + n for tens, value in _TENS.items() for n, unit in enumerate(_UNITS, 1)},
    **{"un": 1, "uno": 1, "primero": 1, "veintiun": 21, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "noventa": 90},
}
_N = r"(?:\d{1,3}|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")\b"
_H = _N.replace(r"\d{1,3}", r"\d{1,2}(?!\d)").replace(r")\b", ")")  # «13h» no tiene separación
_DAY = "|".join(strip_accents(d) for d in WEEKDAYS)
_MONTH = "|".join(MONTHS)
_PART = r"(?:manana|tarde|noche|madrugada)"

_SPAN = re.compile(
    rf"\b(?:dentro de|en|de aqui a) (?:(?P<half>media hora)|(?P<quarters>un|tres)? ?cuartos? de hora|(?:(?P<hours>{_N}) )?horas?\b(?: y (?P<more>media|cuarto|{_N}))?"
    rf"|(?P<minutes>{_N}) min(?:uto)?s?\b|(?P<days>{_N}) dias?\b|(?P<weeks>{_N}) semanas?\b|(?P<months>{_N}) mes(?:es)?\b|(?P<years>{_N}) anos?\b)"
)
_AT = re.compile(
    rf"\b(?:a|sobre|hacia|para|desde|a partir de|cuando sean?) (?:eso de )?las? (?P<h>{_H})(?!\w{{2}})(?: ?[:.h] ?(?P<mm>[0-5]\d)\b| y (?P<plus>media\b|cuarto\b|{_N})| menos (?P<minus>cuarto\b|{_N}))?"
    rf"(?: ?h(?:oras)?\b)?(?: (?:de|por) la (?P<part>{_PART})\b)?"
)
_WHOLE = re.compile(rf"\b(?P<d>{_N}) de (?P<m>{_MONTH})(?: (?:de|del) (?:ano )?(?P<y>\d{{4}}))?\b")
_SLASH = re.compile(r"\b(?P<d>\d{1,2})[/-](?P<m>\d{1,2})(?:[/-](?P<y>\d{4}|\d{2}))?\b")
_NUMBER = re.compile(
    rf"\b(?:(?:el )?dia (?P<a>{_N})|el (?P<b>\d{{1,2}})(?![\d:.,/%-]))(?! de (?:{_MONTH}))|\b(?P<c>{_N}) de(?:l| cada) mes\b"
)
_OTHER = re.compile(
    rf"\bcada (?:{_N}) (?:dias?|semanas?|mes(?:es)?|anos?)\b|\b(?:cada|los) fin(?:es)? de semana\b|\bcada (?:media hora|(?:{_N} )?min|(?:{_N} )?horas? y )"
)
_BEFORE = re.compile(
    rf"(?<!dentro de )(?<!en )\b(?:(?P<half>media hora)|(?P<quarter>un cuarto de hora)|(?P<n>{_N}) (?P<unit>min|hora|dia|semana)(?:uto)?s?|el dia)"
    r" (?:antes|de antelacion|anterior)\b|\bla vispera\b"
)
_NEXT = r"\b(?:proxim[oa] {0}|{0} que viene)\b"
_VAGUE = re.compile(
    rf"{_NEXT.format('(?:semana|mes|ano)')}|\b(?:fin(?:al(?:es)?)?|principios?|primeros|mediados) de(?:l)? (?:semana|mes|ano|{_MONTH})\b"
    r"|\b(?:un dia de estos|otro dia|en unos dias|estos dias)\b|\bcuando (?:empiece|llegue|termine|acabe|sea)\b"
)
_HOLIDAYS = {
    "nochebuena": (12, 24),
    "navidad": (12, 25),
    "nochevieja": (12, 31),
    "ano nuevo": (1, 1),
    "reyes": (1, 6),
    "san valentin": (2, 14),
}
_HOLIDAY = re.compile(rf"\b(?:en|por|para|el dia de) (?:la )?(?:proxim[oa] )?(?P<name>{'|'.join(_HOLIDAYS)})\b")

# Lo que puede haber en una frase que solo dice cuándo. Si al quitarlo no queda nada, no decía otra cosa.
_FILLER = re.compile(
    rf"\b(?:{_DAY}|{_MONTH}|{_N}|{_PART}|hoy|pasado|esta|este|proxim[oa]|viene|dentro|partir|eso|sobre|hacia|para|desde|antes|media|cuarto|hora|minuto"
    r"|dia|semana|mes|ano|mediodia|menos|todos|todas|cada|a|al|de|del|en|el|la|las|los|por|y|que)s?\b|[\W\d]+"
)

_REMINDER = re.compile(
    r"\b(?:recuerda(?:me|nos|melo)|recordar(?:me|nos)|acuerda(?:me|nos)|que no se (?:me|nos) olvide)(?! (?:que dij\w+|como|cual\w*|quien\w*|cuando|donde|cuant\w*|lo que|el nombre)\b)"
    r"|\b(?:avisa(?:me|nos)|avisar(?:me|nos))(?! (?:cuando(?! sean? las? )|si|en cuanto|al)\b)"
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
    vague: str = ""  # qué ha quedado en el aire: «qué día»
    problem: str = ""  # lo ha dicho claro, pero no se puede hacer

    @property
    def missing(self) -> str:
        """Lo que hay que preguntarle antes de programar nada."""
        if self.problem or self.in_minutes or self.every_hours:
            return ""
        return " ni ".join(part for part in (self.vague, "" if self.time else "la hora") if part)

    @property
    def complete(self) -> bool:
        return not self.problem and not self.missing

    def arguments(self) -> str:
        """Lo mismo, como argumentos para la herramienta."""
        given = {"date": self.date, "time": self.time, "in_minutes": self.in_minutes, "every_hours": self.every_hours}
        given["repeat"] = self.repeat if self.repeat != "no" else ""
        return ", ".join(f"{k}={v}" for k, v in given.items() if v)

    def heard_as(self, time: str) -> Said:
        """«A las 8», a secas, puede ser de la tarde. Si quien escucha lo entendió así, vale."""
        other = f"{(int(self.time[:2]) + 12) % 24:02}{self.time[2:]}" if self.time and not self.sure else ""
        return replace(self, time=time) if other and time == other else self


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _WORDS[word]


def asks_for_reminder(text: str) -> bool:
    """«Recuérdame llamar al gestor» es un encargo. «Recuérdame las condiciones del alquiler» es una pregunta."""
    t = _plain(text)
    found = _REMINDER.search(t)
    if not found:
        return False
    if found[0].endswith(("recordatorio", "alarma", "olvide")):  # «ponme un recordatorio», «que no se me olvide»
        return True
    said = _read(t, local_now())
    # «Las tareas de mañana» y «el contrato del 5 de mayo» no dicen cuándo avisar.
    belongs = re.search(rf"\bde(?:l)? (?:hoy|manana|pasado manana|esta {_PART}|{_DAY}|(?:dia )?{_N}(?: de (?:{_MONTH}))?)\b", t)
    if said is None or replace(said, date="" if belongs else said.date, sure=True) != Said():
        return True
    return found[0].startswith(("rec", "acu")) and bool(re.match(r" (?:que |\w+[aei]r(?:me|te|se|l[aeo]s?|nos)?\b)", t[found.end() :]))


def _plain(text: str) -> str:
    # «qué» y «que» no son lo mismo: el acento se conserva como una marca antes de quitarlos todos.
    marked = re.sub(r"(?i)\b(recu[eé]rdame|recordarme|recu[eé]rdanos) qué\b", r"\1 que dijimos", text)
    return re.sub(r"\s+", " ", strip_accents(marked).lower())


def reminder_text(messages: Sequence[Mapping[str, Any]]) -> str:
    """El encargo completo a partir de los últimos mensajes: «el lunes, dentista» + «¿a qué hora?» + «a las 10». Vacío si no hay ninguno pendiente."""
    said, parts = [m for m in messages if m["content"]], list[str]()
    while said and said[-1]["role"] == "user":
        if asks_for_reminder(said[-1]["content"]):
            return ", ".join([said[-1]["content"], *parts])
        answer = _answer(said[-1]["content"])
        if not answer or len(said) < 3 or said[-2]["role"] != "assistant" or "?" not in said[-2]["content"] or _created(said[-2]):
            return ""  # «Hecho. ¿Algo más?» + «Gracias» no es pedirlo otra vez
        parts.insert(0, answer)
        said = said[:-2]
    return ""


def _answer(text: str) -> str:
    """La respuesta a «¿a qué hora?», si de verdad dice cuándo. «Las 10» vale; «déjalo» y «¿qué tareas tengo hoy?», no."""
    if "?" in text or len(text) > 80:
        return ""
    bare = re.sub(r"^\W*(?:pues |mejor |vale,? )?(?:a )?(?:las? )?", "a las ", _plain(text))
    return next((said for said in (text, bare) if _read(_plain(said), local_now()) != Said()), "")


def _created(message: Mapping[str, Any]) -> bool:
    meta = message.get("meta") or {}
    calls = (loads(meta, {}) if isinstance(meta, str) else meta).get("tools") or []
    return any(c.get("tool") == "reminder_create" and c.get("status") == "ok" for c in calls)


# ── De la frase a lo dicho ───────────────────────────────────────────
def understand(text: str, now: datetime) -> Said | None:
    """Lo que dice la frase sobre cuándo. `None` si dice varias cosas a la vez: entonces no se adivina."""
    t = _plain(text)
    if ask := _REMINDER.search(t):
        # «Recuérdame a las 9 que la reunión es a las 11»: cuándo avisar va delante, y detrás, lo que hay que recordar.
        head, *rest = re.split(r" que (?!viene\b)|: ", t[ask.end() :], maxsplit=1)
        head = f"{t[: ask.start()]} {head}"
        said, whole = _read(head, now) if rest else None, _read(t, now)
        return said if said and said.complete and (whole is None or not _FILLER.sub("", head)) else whole
    return _read(t, now)


def _read(t: str, now: datetime) -> Said | None:
    try:
        if early := _BEFORE.search(t):
            rest = re.sub(rf"\bde (?=las? {_N})", "a ", t[: early.start()] + t[early.end() :])  # «10 minutos antes de las 5»
            return _earlier(early, _read(rest, now), now)
        if _OTHER.search(t):
            return Said(problem=_LIMIT)
        if span := _span(t, now):
            return span if len(list(_SPAN.finditer(t))) == 1 else None
        if every := re.search(rf"\bcada (?:(?P<n>{_N}) )?horas?\b", t):
            hours, times = _number(every["n"]) if every["n"] else 1, _times(t, True, now)
            if 24 % hours or hours == 24:
                return Said(problem=_LIMIT)
            return Said(every_hours=hours, time=next(iter(times), ("",))[0]) if len(times) < 2 else None
        days, repeat = _days(t, now), _repeat(t)
        times = _times(t, bool(days - {now.date()}) or repeat != "no", now)
    except (ValueError, OverflowError):  # 31 de febrero
        return None
    if len(days) > 1 or len(times) > 1 or repeat is None:
        return None
    clock, later, sure = next(iter(times), ("", 0, True))
    day = next(iter(days), now.date() if later and repeat == "no" else None)
    vague = "qué día" if not day and (_VAGUE.search(t) or repeat in ("weekly", "monthly", "yearly")) else ""
    return Said(date=(day + timedelta(days=later)).isoformat() if day else "", time=clock, repeat=repeat, sure=sure, vague=vague)


def _times(t: str, another_day: bool, now: datetime) -> set[tuple[str, int, bool]]:
    found = {_time(m, t, another_day, now) for m in _AT.finditer(t)}
    return found or ({("12:00", 0, True)} if re.search(r"\bal? mediodia\b", t) else set())


def _earlier(early: re.Match[str], event: Said | None, now: datetime) -> Said | None:
    """«La reunión del viernes a las 10, una hora antes»: el aviso no es a la hora de lo que ocurre."""
    if event is None or event.problem or event.in_minutes or event.every_hours:
        return event if event and event.problem else None
    minutes = 30 if early["half"] else 15 if early["quarter"] else {"min": 1, "hora": 60}.get(early["unit"], 0) * _number(early["n"] or "0")
    if minutes:
        if not event.time:
            return replace(event, vague=event.vague or "cuándo es")
        moment = datetime.fromisoformat(f"{event.date or now.date().isoformat()}T{event.time}") - timedelta(minutes=minutes)
        return replace(event, date=moment.date().isoformat() if event.date else "", time=f"{moment:%H:%M}")
    if not event.date:
        return replace(event, vague="qué día es")
    if event.repeat == "monthly":  # el día antes del 1 no cae siempre en el mismo número
        return None
    days = _number(early["n"]) * (7 if early["unit"] == "semana" else 1) if early["n"] else 1
    return replace(event, date=(date.fromisoformat(event.date) - timedelta(days=days)).isoformat())


def _span(t: str, now: datetime) -> Said | None:
    found = _SPAN.search(t)
    if not found:
        return None
    if calendar := next((unit for unit in ("days", "weeks", "months", "years") if found[unit]), ""):
        ahead, day, times = _number(found[calendar]), now.date(), _times(t, True, now)
        if calendar in ("days", "weeks"):
            day += timedelta(days=ahead * (7 if calendar == "weeks" else 1))
        else:
            month = day.year * 12 + day.month - 1 + ahead * (12 if calendar == "years" else 1)
            first_day = date(month // 12, month % 12 + 1, 1)
            day = first_day + timedelta(days=min(day.day, ((first_day + timedelta(days=31)).replace(day=1) - first_day).days) - 1)
        clock, _, sure = next(iter(times), ("", 0, True))
        return Said(date=day.isoformat(), time=clock, sure=sure) if ahead and len(times) < 2 else None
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
        if 6 <= hour < 12:
            hour += 12
        elif hour == 12 or (hour < 6 and not another_day and (hour, minute) <= (now.hour, now.minute)):  # «esta noche a la una»
            hour, later = hour % 12, 1
    elif part == "madrugada" and hour == 12:
        hour = 0
    elif not part and hour < 12:
        clock = (now.hour, now.minute)
        if another_day or (hour + 12, minute) <= clock:
            hour += 12 if hour < 7 else 0  # «mañana a las 5» casi nunca es de madrugada
        elif (hour, minute) <= clock:
            hour += 12  # a las diez de la mañana, «a las 5» es esta tarde
    return f"{hour:02}:{minute:02}", later, bool(part) or (hour >= 13 and _number(found["h"]) >= 13)


def _days(t: str, now: datetime) -> set[date]:
    today, found = now.date(), set[date]()
    coming = {unit for unit in ("semana", "mes", "ano") if re.search(_NEXT.format(unit), t)}
    if "pasado manana" in t:
        found.add(today + timedelta(days=2))
    if re.search(r"(?<!\bla )(?<!esta )(?<!cada )(?<!pasado )\bmanana\b", t):
        found.add(today + timedelta(days=1))
    if re.search(rf"\bhoy\b|\besta {_PART}\b", t):
        found.add(today)
    fixed = [(int(m["y"] or 0), MONTHS.index(m["m"]) + 1, _number(m["d"])) for m in _WHOLE.finditer(t)]
    for year, month, number in fixed + [(0, *_HOLIDAYS[m["name"]]) for m in _HOLIDAY.finditer(t)]:
        day = date(year or today.year + ("ano" in coming), month, number)
        found.add(day if year or day >= today else day.replace(year=day.year + 1))
    for m in _SLASH.finditer(t):
        year = int(m["y"]) + (2000 if len(m["y"]) == 2 else 0) if m["y"] else today.year
        day = date(year, int(m["m"]), int(m["d"]))
        found.add(day if m["y"] or day >= today else day.replace(year=day.year + 1))
    if not found:
        for m in _NUMBER.finditer(t):
            number, first = _number(m["a"] or m["b"] or m["c"]), today.replace(day=1)
            while ((number < today.day or "mes" in coming) and first == today.replace(day=1)) or not _fits(first, number):
                first = (first + timedelta(days=32)).replace(day=1)
            found.add(first.replace(day=number))
    names = set(re.findall(rf"\b(?:el|este|proximo|del|los|cada) (?:proximo )?({_DAY})s?\b", t))
    named = [strip_accents(d) for d in WEEKDAYS]
    if found and names:  # «el viernes 1 de enero»: un solo día dicho de dos maneras
        return found if {named[d.weekday()] for d in found} == names else found | {date.min}
    if coming - {"semana"}:  # «un lunes del mes que viene»: falta saber cuál
        return found
    regular = bool(re.search(r"\b(?:los|cada) ", t))
    for name in names:
        ahead = (named.index(name) - today.weekday()) % 7 or (0 if regular else 7)
        if "semana" in coming:
            ahead = 7 - today.weekday() + named.index(name)
        found.add(today + timedelta(days=ahead))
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
    if re.search(rf"\bcada ano\b|\btodos los anos\b|\banual(?:mente)?\b|\b(?:cada|todos los) (?:dia )?{_N} de (?:{_MONTH})\b", t):
        return "yearly"
    if re.search(
        rf"\bcada mes\b|\btodos los meses\b|\bmensual(?:mente)?\b|\b(?:cada|los)(?: dias?)? {_N}(?: del?)? mes\b|\bcada dia {_N}(?= a las?\b|,|$)",
        t,
    ):
        return "monthly"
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
