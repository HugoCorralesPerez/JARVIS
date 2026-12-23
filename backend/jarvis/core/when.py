"""Entiende un momento dicho en español: «el viernes a las cinco y media de la tarde», «dentro de dos horas», «cada martes y jueves a las 8».

Medido: el modelo pequeño falla una de cada cuatro fechas. Por eso las calcula el programa a partir de tu frase, se las da hechas al
modelo y, si aun así no las copia bien, la herramienta se queda con las de la frase.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Any

from .errors import Invalid
from .util import MONTHS, WEEKDAYS, human_moment, loads, local_now, strip_accents

_LIMIT = (
    "Se puede repetir cada día, ciertos días de la semana, cada mes o cada año, pero no cada dos días, cada dos semanas ni cada trimestre"
)
_UNEVEN = "Así no cuadra con el reloj. Puede ser cada 5, 10, 15, 20 o 30 minutos, o cada 1, 2, 3, 4, 6, 8 o 12 horas"
_FEASTS = "No sé qué días son festivos: hay que decirme en qué días de la semana"
_NO_DAY = "Esa fecha no existe"
_STRETCHES = "Si hay varios tramos de horas, todos tienen que empezar en el mismo minuto"
_WORKDAY = "De los días laborables del mes solo se puede el último. También puede ser un día fijo o, por ejemplo, el primer lunes"
_GAPS = "Puede saltarse días de la semana, pero no fechas sueltas ni temporadas. Puede tener un final"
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
_NAMES = [strip_accents(d) for d in WEEKDAYS]
_DAY = "|".join(_NAMES)
_MONTH = "|".join(MONTHS)
_PART = r"(?:manana|tarde|noche|madrugada)"

_SPAN = re.compile(
    rf"\b(?:dentro de|en|de aqui a) (?:(?P<half>media hora)|(?P<quarters>un|tres)? ?cuartos? de hora|(?:(?P<hours>{_N}) )?horas?\b(?: y (?P<more>media|cuarto|{_N}))?"
    rf"|(?P<minutes>{_N}) min(?:uto)?s?\b|(?:(?P<days>{_N}) dias?|(?P<weeks>{_N}) semanas?|(?P<months>{_N}) mes(?:es)?|(?P<years>{_N}) anos?)\b"
    rf"(?: y (?:(?P<and_half>medi[oa])|(?P<and>{_N}) (?P<and_unit>hora|dia|semana|mes)(?:es|s)?)\b)?)"
)
_CLOCK = (
    rf"(?:eso de )?las? (?P<h>{_H})(?!\w{{2}})(?:(?: ?[:.h] ?|[',])(?P<mm>[0-5]\d)\b| y (?P<plus>media\b|cuarto\b|{_N})| menos (?P<minus>cuarto\b|{_N}))?"
    rf"(?![:.,']\d)(?: ?h(?:oras)?\b)?(?: (?:de|por) la (?P<part>{_PART})\b)?"
)
_AT = re.compile(rf"(?:\b(?:a|y|sobre|hacia|para|desde|a partir de|cuando sean?)|,) {_CLOCK}")
_START = re.compile(rf"\b(?:a partir de|desde|empezando(?: hoy)? a) {_CLOCK}")  # «cada hora a partir de las 5»
_TILL = re.compile(rf",? ?\bhasta {_CLOCK}")  # «cada 20 minutos hasta las 8»
_HOUR = rf"{_H}(?!\w{{2}})(?:[:.][0-5]\d)?(?: ?h\b)?"
# «A las 9, 14 y 21», «a las 9:00 y 21:00»
_HOURS = re.compile(
    rf"\blas? {_HOUR}(?:(?:, ?{_HOUR})+,? y {_HOUR}|(?:, ?{_HOUR}){{2,}}| y \d{{1,2}}(?:[:.][0-5]\d\b| ?h\b))(?! (?:de (?:{_MONTH})|min|hora|dia))"
)
_BOTH = re.compile(
    rf"\b(?P<at>las? {_HOUR}(?: y media| y cuarto| menos cuarto)?) (?:de|por) la (?P<a>{_PART}),? y (?:(?:de|por) la )?(?P<b>{_PART})\b"
)
_LONE = re.compile(  # «Lunes 9:00», sin «a las»
    r"(?<!\blas )(?<!\bla )(?<!\ba )(?<!\bde )(?<!\by )(?<!\bo )(?<!\bhasta )(?<!\bdesde )(?<!\bentre )(?<![\d:.])\b(\d{1,2}:[0-5]\d)\b(?!:)"
)
_EITHER_HOUR = re.compile(rf"\blas? {_HOUR}(?: (?:de|por) la {_PART})? o (?:(?:a|sobre|hacia) )?(?:las? )?{_N}")
_WHOLE = re.compile(rf"\b(?P<d>{_N}) de (?P<m>{_MONTH})(?: (?:de|del) (?:ano )?(?P<y>\d{{4}}))?\b")
_SLASH = re.compile(  # pero no «1/2 pastilla» ni «24/7»
    r"\b(?!(?<!\bel )(?<!\bdel )(?<!\bdia )(?:1/[234]|[23]/[34]|24/7)\b(?! a las?\b| ?,| ?$))(?P<d>\d{1,2})[/-](?P<m>\d{1,2})(?:[/-](?P<y>\d{4}|\d{2}))?\b"
)
_NUMBER = re.compile(
    rf"\b(?:(?:el )?dia (?P<a>{_N})|el (?P<b>\d{{1,2}})(?![\d:/%-]|[.,]\d))(?! de (?:{_MONTH}))|\b(?P<c>{_N}) de(?:l| cada) mes\b"
    rf"|\bdias (?P<d>{_N})(?= (?:a las?|por la|al? medi)\b| ?,| ?$)"
)
_DATED = re.compile(  # «lunes 28»
    rf"\b(?P<name>{_DAY}),? (?:dia )?(?P<n>\d{{1,2}})(?![\d:/%-]|[.,]\d| ?h\b)(?! de (?:{_MONTH}))(?P<sure>(?= (?:a|al|por|sobre|hacia|para)\b| ?,| ?$))?"
)
_NAMED = re.compile(rf"(?:\b(?P<before>\w+),? )?\b(?P<name>{_DAY})s?\b")
_PEOPLE = {"a", "con", "don", "san", "santo"}  # «llamar a Domingo»
# «Tres lunes», «un par de martes», «el lunes de enero», «el Viernes Santo»: nombra un día de la semana, pero no dice cuál es
_SOME = re.compile(
    rf"(?<!\bel )(?<!\bdia )(?<![\d/:.,-])\b(?:{_N}|par de|varios|algun(?:os)?|cualquier|unos|pocos|muchos) (?:{_DAY})s?\b"
    rf"|\b(?:primer|segundo|tercer|cuarto|quinto|(?:(?:ante)?pen)?ultimo) (?:{_DAY})\b|\b(?:{_DAY})s? (?:de|en) (?:{_MONTH})\b"
    r"|\b(?:jueves|viernes|sabado) santo\b|\b(?:lunes|domingo) de (?:ramos|resurreccion|pascua)\b"
)
_ANOTHER = re.compile(r"\by (?:el|la|los|las|al) (?:proxim[oa]|siguiente|otr[oa])s?(?= a las?\b| ?,| ?$)")  # «el lunes y el siguiente»
_OTHER = re.compile(
    rf"\bcada (?:{_N}) (?:dias?|semanas?|mes(?:es)?|anos?)\b|\bdias alternos\b|\bsi y otro no\b"
    r"|\b(?:cada|todos los|todas las) (?:quincena|bimestre|trimestre|cuatrimestre|semestre)s?\b|\b(?:quincenal|trimestral|semestral)(?:es|mente)?\b"
)
_BUT = r"\b(?:menos|excepto|salvo|quitando|pero no)"
_SEASON = r"(?:primavera|verano|otono|invierno|vacaciones|navidades|semana santa)"
_FEAST = re.compile(rf"{_BUT} (?:en |los )?(?:dias )?(?:de )?(?:festivos|fiestas?|puentes)\b")
_EVERY = re.compile(
    rf"\bcada (?:(?P<half>media hora)|(?P<quarter>(?:un )?cuarto de hora)|(?:(?P<n>{_N}) )?(?P<unit>hora|min)(?:uto)?s?\b(?: y (?P<more>media\b|cuarto\b|{_N}(?= min| ?,| ?$)))?)"
    r"|\btodas las horas\b"
)
# «De 9 a 18», «entre las 9 y las 21», «desde las 9 de la mañana hasta las 9 de la noche»
_BETWEEN = re.compile(
    rf"\b(?:de|entre|desde|a partir de)(?: las?)? (?P<a>{_H})(?!\w)(?:[:.](?P<minute>[0-5]\d))?(?: ?h(?:oras)?\b)?(?: de la (?P<a_part>{_PART}))?"
    rf" (?:a|y|hasta)(?: las?)? (?P<b>{_H})(?!\w)(?:[:.][0-5]\d)?(?: ?h(?:oras)?\b)?(?: de la (?P<b_part>{_PART}))?"
)
_DAYS = rf"(?:{_DAY})s?"
_SEVERAL = rf"{_DAYS}(?:(?:, ?y |, ?| y | e | ni )(?:(?:todos )?(?:el |los )|cada )?{_DAYS})"
_WEEKEND = r"fin(?:es)? de semana"
_WEEK = re.compile(
    rf"\bde (?P<first>{_DAY}) a (?P<last>{_DAY})\b(?P<also>(?:,? y (?:los |el )?{_DAYS}\b)?)|\b(?:cada|(?:todos )?los) {_WEEKEND}\b"
    rf"|(?P<once>\b(?:el|este|proximo|del) )?\b(?:(?:todos )?los |cada )?{_SEVERAL}+\b"
)
_EXCEPT = re.compile(rf",? ?{_BUT} (?:(?:el|los) )?(?:{_SEVERAL}*|{_DAYS}|{_WEEKEND})\b(?! \d)")
_DAILY = re.compile(
    rf"\btodos los dias\b|\bcada dia\b|\ba diario\b|\bdiariamente\b|\bcada {_PART}\b|\b(?:todas|por) las (?:mananas|tardes|noches)\b"
    rf"|\b(?P<n>{_N}) ve(?:z|ces) (?:al|por|cada) dia\b"
)
_ORDER = ["primer", "segundo", "tercer", "cuarto", "ultimo"]
_WHAT = rf"(?:{_DAY}|dia(?: (?:laborable|habil))?)"
_NTH = re.compile(
    rf"(?:\b(?P<first>{'|'.join(_ORDER)})o?(?: (?P<other>{_WHAT}))? y (?:el )?)?\b(?P<nth>{'|'.join(_ORDER)})(?:os?)? (?P<what>{_WHAT}) de(?:l)? "
    rf"(?:(?P<each>cada mes)|(?P<coming>proximo mes|mes que viene)|mes|(?P<month>{_MONTH})(?: (?:de|del) (?P<y>\d{{4}}))?)\b"
)
_SWAPPED = re.compile(rf"\b(?:cada mes|todos los meses),? (el (?:{'|'.join(_ORDER)})o? {_WHAT})\b(?! de)")
# «Los días 1 y 15 de cada mes», «los días 5, 10 y 15 de enero»
_NUMBERS = re.compile(
    rf"\b(?P<how>(?:todos )?los|cada|el)(?: dias?)? (?P<days>{_N}(?:(?:, ?| y |, y )(?:el )?(?:dia )?{_N})+)(?! ?(?:[:h]|min|hora|dia|semana|mes\b|mese|ano))"
    rf"(?: (?P<each>de cada mes|del mes|de todos los meses)| de (?P<month>{_MONTH}))?"
)
_BEFORE = re.compile(
    rf"(?<!dentro de )(?<!en )\b(?:(?P<half>media hora)|(?P<quarter>un cuarto de hora)|(?P<n>{_N}) (?P<unit>min|hora|dia|semana)(?:uto)?s?|el dia)"
    r" (?:antes|de antelacion|anterior)\b|\bla vispera\b"
)
_NEXT = r"\b(?:(?:proxim[oa]|siguiente) {0}|{0} (?:que viene|siguiente))\b"
_VAGUE = re.compile(
    rf"{_NEXT.format('(?:semana|mes|ano)')}|\b(?:fin(?:al(?:es)?)?|principios?|primeros|mediados) de(?:l)? (?:semana|mes|ano|{_MONTH})\b"
    r"|\b(?:un dia de estos|otro dia|en unos dias|estos dias|est[ea] (?:semana|mes|ano))\b|\bcuando (?:empiece|llegue|termine|acabe|sea)\b"
    rf"|\b(?:primer|segundo|tercer|cuarto|ultimo|un|algun|cualquier|este|el|proximo) (?:{_DAY}|fin de semana)\b|(?<!\bcada )\bdia (?:laborable|habil)\b"
    rf"|\b(?:en|para|durante) (?:el mes de )?(?:{_MONTH})\b|(?<!\bde )\b(?:{_MONTH}) a las? "
)
_EITHER = re.compile(rf"\b(?:{_DAY}|manana|hoy) o (?:el |este |pasado )?(?:{_DAY}|manana)\b")
_DEADLINE = re.compile(
    rf"\bantes de(?:l)? (?:proximo )?(?:{_DAY}|(?:dia )?{_N}(?: de (?:{_MONTH}))?|(?:fin|final|finales) de(?:l)? (?:mes|ano|semana))\b"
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
_SKIP = re.compile(  # «menos el 25», «menos en agosto», «excepto mañana»
    rf"{_BUT} (?:(?:(?:el|los) |en (?:el )?)(?:dias? )?(?:(?:{_DAY}) )?{_N}\b|(?:(?:en|el|la|las|los|por|hoy y) )*(?:{_MONTH}|{_SEASON}|{'|'.join(_HOLIDAYS)}|hoy|manana)\b)"
)

# Desde cuándo y hasta cuándo se repite algo
_WHEN = (
    rf"(?:(?:el |la |este )?(?:proxim[oa] )?(?:(?:{_DAY})(?: {_N} de (?:{_MONTH})| que viene)?|\d{{1,2}}[/-]\d{{1,2}}(?:[/-](?:\d{{4}}|\d{{2}}))?"
    rf"|(?:dia )?{_N}(?: de (?:{_MONTH})(?: (?:de|del) \d{{4}})?)?|(?:fin|final|finales) de(?:l| la)? (?:semana|mes|ano)|{'|'.join(_HOLIDAYS)})|hoy|pasado manana|manana)"
)
_LONG = r"(?P<unit>minuto|hora|dia|semana|mes|ano)(?:es|s)?"
_SINCE = re.compile(
    rf",? ?\b(?:a partir de(?:l)?|desde(?: el)?|empezando(?: el)?) (?P<date>{_WHEN}|(?:la |el )?(?:semana|mes|ano) que viene|{_MONTH})\b(?! de la)"
)
_UNTIL = re.compile(rf",? ?\bhasta (?P<date>{_WHEN})\b(?! de la)")
_FOR = re.compile(
    rf",? ?\b(?:durante (?:(?:los|las) proxim[oa]s )?|(?:en )?(?:los|las) proxim[oa]s )(?P<n>{_N}) {_LONG}\b(?P<workdays> (?:laborables|habiles))?"
)
# «Los próximos tres lunes». Sin número, falta saber hasta cuándo
_COUNTED = re.compile(rf"\b(?:durante )?(?:(?:los|las) )?(?:proxim[oa]|siguiente)s (?:(?P<n>{_N}) )?(?P<day>(?:{_DAY})s?|{_WEEKEND})\b")
_WITHIN = re.compile(
    r",? ?\b(?:durante )?(?:toda |todo )?(?:est[ea] (?P<this>semana|mes|ano)|(?:la |el )?(?P<next>semana|mes|ano) que viene)\b"
)
# «Del 2 al 8 de enero», «del lunes al viernes»
_RANGE = re.compile(
    rf",? ?\b(?:del|desde el) (?!1 al (?:5|10)\b(?! de))(?:dia )?(?P<a>{_DAY}|{_N}(?: de (?:{_MONTH}))?) (?:al|hasta el)(?: dia)? (?P<b>{_DAY}|{_N}(?: de (?:{_MONTH})(?: (?:de|del) \d{{4}})?)?)\b"
)
# «En enero», «de enero a marzo», «los lunes de enero», «durante julio y agosto»
_IN_MONTH = re.compile(
    rf"(?P<head>\b(?:{_DAY}|dia|laborable|fin(?:es)? de semana)s?)?,? ?\b(?P<how>en|durante|de)(?: todo)?(?: el mes de)? (?P<month>{_MONTH})(?: (?P<join>y|a|hasta) (?P<last>{_MONTH}))?\b(?! de \d)"
)
_SEASONAL = re.compile(
    rf"\b(?:{_DAY}|dia|fin(?:es)? de semana)s? de(?:l)? {_SEASON}\b|\b(?:primera|segunda|tercera|ultima) semana de(?:l)? (?:mes|ano|{_MONTH})\b"
)
_ENDLESS = re.compile(
    rf",? ?\b(?:hasta (?:el |la |las )?(?:proxim[oa] )?(?:semana|mes|ano|{_MONTH}|{_SEASON})(?: que viene)?|hasta que \w+"
    rf"|(?:en|durante) (?:el |la |las )?{_SEASON}|durante un(?:os|as) (?:dias|semanas|meses)|durante un tiempo|una temporada)\b"
    rf"|(?:,| (?:solo|solamente|unicamente)) {_N} veces\b(?! (?:al|por|a la|cada))"
)
_DAYTIME = re.compile(
    rf",? ?\b(?:(?:durante|por) (?:todo )?el dia|por la {_PART}|(?:menos|excepto|salvo) (?:de|por la) noche|mientras \w+)\b"
)
_BELONGS = re.compile(
    rf"\bde(?:l)? (?:hoy|manana|pasado manana|esta {_PART}|{_DAY}|(?:dia )?{_N}(?: de (?:{_MONTH}))?)\b"
)  # «el informe del lunes»

# Lo que puede haber en una frase que solo dice cuándo. Si al quitarlo no queda nada, no decía otra cosa.
_FILLER = re.compile(
    rf"\b(?:{_DAY}|{_MONTH}|{_N}|{_PART}|hoy|pasado|esta|este|proxim[oa]|viene|dentro|partir|eso|sobre|hacia|para|desde|hasta|durante|entre|antes|media"
    r"|cuarto|hora|minuto|dia|semana|mese?|ano|fine?|primer|segundo|tercer|ultimo|mediodia|menos|excepto|salvo|todos|todas|cada|a|al|de|del|en|el|la|las"
    r"|los|por|y|que)s?\b|[\W\d]+"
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
    every_minutes: int = 0
    hours: tuple[int, ...] = ()  # «de 9 a 18», «a las 8 y a las 20»: en qué horas se repite
    on: str = ""  # en cron, los días que `repeat` no sabe decir: «* * 2,4», «L * *»
    since: str = ""  # AAAA-MM-DDTHH:MM: una repetición puede tener principio y final
    until: str = ""

    @property
    def repeats(self) -> bool:
        return bool(self.repeat != "no" or self.every_hours or self.every_minutes)

    @property
    def exact(self) -> bool:
        """Dice cuándo, no solo a qué hora."""
        return self.complete and bool(self.date or self.in_minutes or self.repeats)

    @property
    def missing(self) -> str:
        """Lo que hay que preguntarle antes de programar nada."""
        if self.problem:
            return ""
        timed = self.time or self.in_minutes or self.every_hours or self.every_minutes
        return " ni ".join(part for part in (self.vague, "" if timed else "la hora") if part)

    @property
    def complete(self) -> bool:
        return not self.problem and not self.missing

    def arguments(self) -> str:
        """Lo mismo, como argumentos para la herramienta."""
        given = {"date": self.date, "time": self.time, "in_minutes": self.in_minutes}
        given |= {"every_minutes": self.every_minutes, "every_hours": self.every_hours}
        given |= {"repeat": self.repeat if self.repeat != "no" else "", "until": self.until[:10]}
        return ", ".join(f"{k}={v}" for k, v in given.items() if v)

    def heard_as(self, time: str) -> Said:
        """«A las 8», a secas, puede ser de la tarde. Si quien escucha lo entendió así, vale."""
        other = f"{(int(self.time[:2]) + 12) % 24:02}{self.time[2:]}" if self.time and not self.sure else ""
        return replace(self, time=time) if other and time == other else self


class _Unable(ValueError):
    """Lo ha dicho claro, pero no se puede hacer: el mensaje explica por qué."""


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _WORDS[word]


def _and(more: str | None) -> int:
    """Los minutos de «y media», «y cuarto» o «y veinte»."""
    return {"media": 30, "cuarto": 15}.get(more) or _number(more) if more else 0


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
    if said is None or replace(said, date="" if _BELONGS.search(t) else said.date, sure=True) != Said():
        return True
    return found[0].startswith(("rec", "acu")) and bool(re.match(r" (?:que |\w+[aei]r(?:me|te|se|l[aeo]s?|nos)?\b)", t[found.end() :]))


def _plain(text: str) -> str:
    # «qué» y «que» no son lo mismo: el acento se conserva como una marca antes de quitarlos todos.
    marked = re.sub(
        r"(?i)\b(recu[eé]rdame|recordarme|recu[eé]rdanos) qué\b", r"\1 que dijimos", text[:4000]
    )  # más allá es un texto pegado, no el encargo
    t = re.sub(r"\s+", " ", strip_accents(re.sub(r"(\d)\.?[ºª°]", r"\1", marked)).lower())
    t = re.sub(r"\b(hor|minut)it([ao]s?)\b", r"\1\2", t)
    return re.sub(r"\bfinde(s?)\b", r"fin\1 de semana", t).replace("fins de", "fines de")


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


def changes_reminder(messages: Sequence[Mapping[str, Any]]) -> bool:
    """«Mejor a las 11» o «que sean tres horas», justo después de crear uno: quiere cambiarlo, no tener dos."""
    said = [m for m in messages if m["content"]]
    if len(said) < 2 or said[-1]["role"] != "user" or not _created(said[-2]):
        return False
    return not asks_for_reminder(said[-1]["content"]) and bool(_answer(said[-1]["content"]))


def _answer(text: str) -> str:
    """La respuesta a «¿a qué hora?», si de verdad dice cuándo. «Las 10» vale; «déjalo» y «¿qué tareas tengo hoy?», no."""
    if "?" in text or len(text) > 80:
        return ""
    if any(form.search(_plain(text)) for form in (_BETWEEN, _UNTIL, _TILL)):  # a «¿de qué hora a qué hora?» y a «¿hasta cuándo?»
        return text
    bare = re.sub(r"^\W*(?:no,? )?(?:pues |mejor |vale,? )?(?:que sean? )?(?:a )?(?:las? )?", "", _plain(text))
    return next((said for said in (text, f"dentro de {bare}", f"a las {bare}") if _read(_plain(said), local_now()) != Said()), "")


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
        head, *rest = re.split(r"(?<!hasta) que (?!viene\b)|: ", t[ask.end() :], maxsplit=1)
        head = f"{t[: ask.start()]} {head}"
        said, whole = _read(head, now) if rest else None, _read(t, now)
        return said if said and said.complete and (whole is None or not _FILLER.sub("", head)) else whole
    return _read(t, now)


def _spelled(t: str) -> str:
    """La frase sin abreviar: «a las 9, 14 y 21» → «a las 9, a las 14 y a las 21»; «lunes 9:00» → «lunes a las 9:00»."""
    t = re.sub(
        r"\b(cada|en|dentro de|durante) (\d{1,2}) ?h(?: ?(\d{2})(?: ?min\w*)?)?\b",
        lambda m: f"{m[1]} {m[2]} horas" + (f" y {m[3]}" if m[3] else ""),
        t,
    )
    t = re.sub(r"\b(cada|en|dentro de|durante) (\d{1,3}) ?(?:m(?:in(?:uto)?s?)?\b|')", r"\1 \2 minutos", t)
    t = _HOURS.sub(lambda m: re.sub(r"(,? y |, ?)", r"\1a las ", m[0]), t)
    t = _BOTH.sub(r"\g<at> de la \g<a> y a \g<at> de la \g<b>", t)
    t = _LONE.sub(r"a las \1", re.sub(rf"\b({_DAY}|manana|hoy|cada dia|todos los dias),? (\d{{1,2}}) ?h\b", r"\1 a las \2", t))
    t = re.sub(rf"(?<!\blas )\b({_N}) ((?:proxim[oa]|siguiente)s)\b", r"\2 \1", t)  # «los dos próximos lunes»
    t = re.sub(rf"\b({_N}) ((?:{_DAY})s?) (?:seguidos|consecutivos)\b", r"proximos \1 \2", t)
    return _SWAPPED.sub(r"\1 de cada mes", t)


def _read(t: str, now: datetime) -> Said | None:
    t = _spelled(t)
    try:
        if early := _BEFORE.search(t):
            rest = re.sub(rf"\bde (?=las? {_N})", "a ", _without(t, early))  # «10 minutos antes de las 5»
            return _earlier(early, _read(rest, now), now)
        if _SKIP.search(t) and (_EVERY.search(t) or _repeat(_SKIP.sub(" ", t)) != "no"):  # «todos los días menos en agosto»
            return Said(problem=_GAPS)
        rest, period = _period(t, now)
        said = _moment(rest, now)
        if period == _Period():
            return said
        if period.each_day and (said is None or not (said.repeats or said.date)):
            said = _moment(f"cada dia {rest}", now)  # «a las 9 durante una semana», «del 2 al 8 de enero a las 9»
        if said is None or said.repeats:
            return said and period.limit(said, now)
        return _moment(t, now)  # si no se repite, «hasta el viernes» es parte de lo que hay que recordar
    except _Unable as reason:
        return Said(problem=str(reason))
    except (ValueError, OverflowError):  # 31 de febrero
        return Said(problem=_NO_DAY)


def _without(t: str, found: re.Match[str]) -> str:
    return re.sub(r"\s+", " ", f"{t[: found.start()]} {t[found.end() :]}")


def _moment(t: str, now: datetime) -> Said | None:
    """Cuándo, sin contar desde qué día ni hasta cuál se repite."""
    every = _EVERY.search(t)
    if _FEAST.search(t) or _OTHER.search(t):
        return Said(problem=_FEASTS if _FEAST.search(t) else _LIMIT)
    if _ANOTHER.search(t):
        return None
    if span := _span(t, now):
        return span if not every and len(list(_SPAN.finditer(t))) == 1 else None
    t, week = _weekly(t)
    if not (parts := _monthly(t, now)):
        return None
    t, on, monthly = parts
    if every:
        return _often(every, t, week, now)
    sooner, either = _DEADLINE.sub(" ", t), _EITHER.search(t)  # «antes del viernes», «el sábado o el domingo»: falta elegir el día
    sooner = _EITHER_HOUR.sub(" ", _BETWEEN.sub(" ", sooner))  # «entre las 9 y las 10» y «a las 9 o a las 10» no son una hora
    some = not on and not _NTH.search(sooner) and _SOME.search(_AT.sub(" ", sooner))
    repeat = "monthly" if on else "no" if either else _repeat(t)
    days = {monthly} if monthly else {_next(week, now)} if week else set[date]() if either or some else _days(sooner, now)
    times = _times(sooner, bool(days - {now.date()}) or bool(week) or repeat != "no", now)
    if len(days) > 1 or (repeat is None and not week) or (len(times) > 1 and not _in_a_list(sooner)):
        return None
    if several := _NUMBERS.search(sooner):  # «los días 1 y 15»: ¿de este mes o de todos?
        return None if several["month"] else Said(vague="si es todos los meses", time=next(iter(times), ("",))[0])
    clock, later, sure = next(iter(times), ("", 0, True))
    if week:
        repeat, on = _in_cron({(d + later - 1) % 7 + 1 for d in week})
    hours = tuple(sorted(int(c[:2]) for c, _, _ in times)) if len(times) > 1 else ()
    if hours:  # «a las 8 y a las 20» vale en algo que se repite; si no, son dos avisos
        if repeat == "no" or len({(c[3:], late) for c, late, _ in times}) > 1:
            return None
        clock, sure = min(c for c, _, _ in times), True
    day = next(iter(days), now.date() if later and repeat == "no" and not some else None)
    unsettled = (
        either or some or (repeat == "no" and _DEADLINE.search(t)) or _VAGUE.search(sooner) or repeat in ("weekly", "monthly", "yearly")
    )
    a_day = _DAILY.search(t)
    fewer = bool(times) and a_day is not None and a_day["n"] is not None and _number(a_day["n"]) > len(times)  # «dos veces al día, a las 9»
    return Said(
        date=(day + timedelta(days=later)).isoformat() if day and repeat not in ("daily", "weekdays") else "",
        time=clock,
        repeat=repeat or "no",
        sure=sure,
        vague="a qué otras horas" if fewer else "qué día" if not day and unsettled else "",
        hours=hours,
        on=on,
    )


def _in_a_list(t: str) -> bool:
    """«A las 8 y a las 20» son dos horas de lo mismo; «a las 9, y los domingos a las 11», dos avisos distintos."""
    return all(t[a.end() : b.start()].strip(" ,") in ("", "y") for a, b in pairwise(_AT.finditer(t)))


def _often(every: re.Match[str], t: str, week: set[int], now: datetime) -> Said | None:
    """«Cada media hora», «cada dos horas de 9 a 21», «cada hora de lunes a viernes»."""
    each = (_number(every["n"]) if every["n"] else 1) * (1 if every["unit"] == "min" else 60)
    gap = 30 if every["half"] else 15 if every["quarter"] else each + _and(every["more"])
    if gap == 1440:
        return _moment(t.replace(every[0], "cada dia"), now)
    hours = gap // 60 if gap % 60 == 0 else 0
    if gap not in (5, 10, 15, 20, 30) and (not hours or 24 % hours):
        return Said(problem=_UNEVEN)
    regular = _repeat(t)
    if not week and regular == "weekly":
        week = {day.isoweekday() for day in _days(t, now)}
    repeat, on = _in_cron(week) if week else ("weekdays" if regular == "weekdays" else "no", "")
    said = Said(every_hours=hours, every_minutes=0 if hours else gap, repeat="no" if repeat == "daily" else repeat, on=on)
    single = set[date]() if week else _days(_BELONGS.sub(" ", t), now)  # «mañana, cada dos horas»
    day, today = next(iter(single), None), now.date()
    if day:
        said = replace(said, since=f"{day}T00:00" if day > today else "", until=f"{day}T23:59")
    if stretches := [(m["minute"] or "00", stretch) for m in _BETWEEN.finditer(t) if (stretch := _between(m, gap))]:
        minute, inside = stretches[0][0], tuple(dict.fromkeys(h for _, stretch in stretches for h in stretch))  # «de 9 a 13 y de 16 a 19»
        if {m for m, _ in stretches} != {minute}:
            return Said(problem=_STRETCHES)
        return replace(said, hours=inside, time=f"{inside[0]:02}:{minute}")
    start, till = _START.search(t), next((m for m in _TILL.finditer(t) if _number(m["h"]) <= 24), None)
    spaced = gap >= 240  # «cada 8 horas a partir de las 9» es un horario de todo el día: a las diez, la próxima es a las 17
    times = _times(_TILL.sub(" ", t), spaced or not start, now)
    if len(times) > 1 or len(single) > 1:
        return None
    clock = next(iter(times), ("",))[0] or (f"{now + timedelta(hours=1):%H}:00" if "en punto" in t else "")
    if start and clock and (day or not spaced or clock > f"{now:%H:%M}"):
        said = replace(said, since=_from(now, day or today, clock))
    if till:
        clock_end, later, _ = _time(till, till[0], False, now)
        said = replace(said, until=_from(now, (day or today) + timedelta(days=later), clock_end))
    # «Todos los días, cada hora hasta las 8» y «cada hora por la tarde»: falta el principio o el final de cada día.
    every_day = bool(week) or regular != "no"
    partial = (every_day and bool(till or (start and not spaced))) or (not clock and bool(_DAYTIME.search(t) or (day and day > today)))
    return replace(said, time=clock, vague="de qué hora a qué hora" if partial else "")


def _from(now: datetime, day: date, clock: str) -> str:
    """Ese día a esa hora o, si ya ha pasado, al siguiente."""
    moment = datetime.combine(day, time.fromisoformat(clock), now.tzinfo)
    return f"{moment if moment > now else moment + timedelta(days=1):%Y-%m-%dT%H:%M}"


def _between(found: re.Match[str], gap: int) -> tuple[int, ...]:
    """Las horas de «de 9 a 18» en las que toca. Vacío si no son horas: «de 2 a 3 pastillas»."""
    if max(_number(found["a"]), _number(found["b"])) > 24:
        return ()
    start, end = _full_hour(found["a"], found["a_part"]), _full_hour(found["b"], found["b_part"])
    if not found["a_part"] and 1 <= start <= 6:
        start += 12
    if end <= start:
        end += 12 if not found["b_part"] and end <= 12 and end + 12 > start else 24  # «de 9 a 6» y «de 22 a 6»
    if (end - start) * 60 <= gap:
        return ()
    return tuple(h % 24 for h in (range(start, end + 1, gap // 60) if gap >= 60 else range(start, end)))


def _full_hour(word: str, part: str | None) -> int:
    hour = _number(word)
    if hour == 12 and part in ("noche", "madrugada"):
        return 24
    return hour + 12 if (part == "tarde" and hour < 12) or (part == "noche" and 6 <= hour < 12) else hour


def _named(text: str) -> set[int]:
    """Los días de la semana que nombra, de 1 (lunes) a 7."""
    return {_NAMES.index(d) + 1 for d in re.findall(rf"\b({_DAY})s?\b", text)} | ({6, 7} if re.search(_WEEKEND, text) else set())


def _weekly(t: str) -> tuple[str, set[int]]:
    """La frase sin los días de la semana en que se repite, y esos días. Ninguno si es solo uno: eso lo ven `_days` y `_repeat`."""
    out = _EXCEPT.search(t)
    rest = _without(t, out) if out else t
    found = _WEEK.search(rest)
    if found and found["first"]:
        first, last = _NAMES.index(found["first"]), _NAMES.index(found["last"])
        days = {(first + n) % 7 + 1 for n in range((last - first) % 7 + 1)} | _named(found["also"])
    elif found and (
        not found["once"] or re.search(r"\b(?:cada|todas las) semanas?\b", rest)
    ):  # si no, «el martes y el jueves» son dos avisos
        days = _named(found[0])
    elif not found and out and (_DAILY.search(rest) or _EVERY.search(rest)):
        days = set(range(1, 8))
    else:
        return t, set()
    return _without(rest, found) if found else rest, days - (_named(out[0]) if out else set())


def _next(week: set[int], now: datetime) -> date:
    return next(day for n in range(8) if (day := now.date() + timedelta(days=n)).isoweekday() in week)


def _in_cron(week: set[int]) -> tuple[str, str]:
    """Cómo se repite y, si hace falta, en qué días: {2, 4} → ("weekly", "* * 2,4")."""
    if len(week) == 7:
        return "daily", ""
    if week == {1, 2, 3, 4, 5}:
        return "weekdays", ""
    in_a_row = len(week) > 2 and max(week) - min(week) == len(week) - 1
    return "weekly", f"* * {f'{min(week)}-{max(week)}' if in_a_row else ','.join(str(d % 7) for d in sorted(week))}"


def _monthly(t: str, now: datetime) -> tuple[str, str, date | None] | None:
    """«El último viernes de cada mes», «los días 1 y 15 de cada mes»: la frase sin eso, los días en cron y la primera vez."""
    today = now.date()
    if (found := _NUMBERS.search(t)) and (found["each"] or (found["how"] != "los" and found["how"] != "el")):
        numbers = sorted({_number(n) for n in re.findall(rf"\b{_N}", found["days"])})
        first_time = next((day for n in range(62) if (day := today + timedelta(days=n)).day in numbers), None)
        if not first_time or numbers[0] < 1 or numbers[-1] > 31:
            raise ValueError
        return _without(t, found), f"{','.join(map(str, numbers))} * *", first_time
    found = _NTH.search(t)
    if not found or not (found["each"] or re.search(r"\b(?:cada|todos los) $", t[: found.start()])):
        return t, "", None
    which = {(found["nth"], found["what"])} | ({(found["first"], found["other"] or found["what"])} if found["first"] else set())
    in_order = sorted(which, key=lambda w: _ORDER.index(w[0]))
    if any(" " in what for _, what in in_order):  # «el último día laborable»
        if len(in_order) > 1 or in_order[0][0] != "ultimo":
            raise _Unable(_WORKDAY)
        on = "LW * *"
    elif all(what == "dia" for _, what in in_order):
        on = ",".join("L" if nth == "ultimo" else str(_ORDER.index(nth) + 1) for nth, _ in in_order) + " * *"
    elif any(what == "dia" for _, what in in_order):  # «el primer día y el último viernes» son dos horarios
        return None
    else:
        on = "* * " + ",".join(
            f"{(_NAMES.index(what) + 1) % 7}{'L' if nth == 'ultimo' else f'#{_ORDER.index(nth) + 1}'}" for nth, what in in_order
        )
    this_month, next_month = _calendar(today, "mes", 0)[0], _calendar(today, "mes", 1)[0]
    coming = [day for nth, what in in_order for month in (this_month, next_month) if (day := _ordinal(month, nth, what)) >= today]
    return _without(t, found), on, min(coming)


def _ordinal(month: date, nth: str, what: str) -> date:
    """El primer lunes, el último día o el último laborable del mes que empieza en `month`."""
    if " " in what:
        whole = [month + timedelta(days=n) for n in range(31)]
        workdays = [d for d in whole if d.month == month.month and d.weekday() < 5 and (d.month, d.day) != (1, 1)]
        return workdays[-1 if nth == "ultimo" else _ORDER.index(nth)]
    if nth == "ultimo":
        last = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return last if what == "dia" else last - timedelta(days=(last.weekday() - _NAMES.index(what)) % 7)
    weeks = _ORDER.index(nth)
    return month + timedelta(days=weeks if what == "dia" else (_NAMES.index(what) - month.weekday()) % 7 + 7 * weeks)


# ── Desde cuándo y hasta cuándo ──────────────────────────────────────
@dataclass(frozen=True)
class _Period:
    since: date | None = None
    until: str = ""  # AAAA-MM-DDTHH:MM
    lasting: tuple[int, str] | None = None  # (7, "dia")
    each_day: bool = False  # «del 2 al 8 de enero»: aunque no lo diga, se repite cada día
    open: bool = False  # «hasta el verano»: falta saber qué día
    turns: tuple[int, frozenset[int]] | None = None  # «los próximos tres lunes»: (3, {1})

    def limit(self, said: Said, now: datetime) -> Said:
        """La misma repetición, con su principio y su final."""
        often = said.every_minutes or said.every_hours * 60
        later = self.since if self.since and self.since > now.date() else None
        since = f"{later}T{said.time if often and said.time else '00:00'}" if later else said.since
        start = datetime.fromisoformat(since).replace(tzinfo=now.tzinfo) if since else now
        until = self.until or said.until
        gap = timedelta(minutes=often) if often else timedelta(days={"weekly": 7, "monthly": 28, "yearly": 365}.get(said.repeat, 1))
        # «Meditar durante diez minutos» es lo que hay que hacer, no hasta cuándo avisar.
        if self.lasting and (end := _later(start, *self.lasting)) - start >= gap:
            if often and since:  # la última vez que toca antes de que se cumpla el plazo
                until = f"{start + gap * ((end - start - timedelta(minutes=1)) // gap):%Y-%m-%dT%H:%M}"
            elif often or said.hours:
                until = f"{end - timedelta(minutes=bool(since)):%Y-%m-%dT%H:%M}"
            else:
                until = f"{end.date() - timedelta(days=f'{end:%H:%M}' < said.time)}T23:59"
        if self.turns and said.time:
            times, week = self.turns
            coming = (now.date() + timedelta(days=n) for n in range(8))
            begins = next(d for d in coming if d.isoweekday() in week and (d > now.date() or said.time > f"{now:%H:%M}"))
            until = f"{begins + timedelta(days=max(week) - begins.isoweekday() + 7 * (times - 1))}T23:59"
        vague = said.vague or ("hasta cuándo" if self.open else "a qué hora empieza" if often and later and not said.time else "")
        return replace(said, since=since, until=until, vague=vague)


def _period(t: str, now: datetime) -> tuple[str, _Period]:
    """Aparta de la frase «desde el lunes», «hasta el viernes», «durante una semana», «del 2 al 8 de enero», «en enero»."""
    since = until = lasting = turns = None
    clock, each_day, unclear = "23:59", False, False
    if found := _COUNTED.search(t):
        t, unclear = f"{t[: found.start()]}los {found['day']}{t[found.end() :]}", not found["n"]
        turns = (_number(found["n"]), frozenset(_named(found["day"]))) if found["n"] else None
    if found := _RANGE.search(t):
        t, (since, until), each_day = _without(t, found), _dates(found["a"], found["b"], now), True
    if found := _SINCE.search(t):
        t, since = _without(t, found), _date_of(found["date"], now)
    while found := _UNTIL.search(t):  # si lo ha corregido después, vale lo último
        until, clock, end = _date_of(found["date"], now), "23:59", found.end()
        if (at := _AT.match(t, end + 1)) and (_EVERY.search(t) or len(list(_AT.finditer(t))) > 1):  # «a las 9 hasta el viernes a las 12»
            clock, end = _time(at, at[0], True, now)[0], at.end()
        t = f"{t[: found.start()]} {t[end:]}"
    if found := _FOR.search(t):
        if found["workdays"]:
            return f"los dias laborables {_without(t, found)}", _Period(open=True)
        t, lasting = _without(t, found), (_number(found["n"]), found["unit"])
        each_day = each_day or found["unit"] not in ("minuto", "hora")
    if found := _WITHIN.search(t):
        first_day, last_day = _calendar(now.date(), found["this"] or found["next"], int(not found["this"]))
        t, since, until = _without(t, found), since or first_day, until or last_day
    for found in _IN_MONTH.finditer(t):
        if found["how"] == "de" and not found["head"] and found["join"] not in ("a", "hasta"):  # «el informe de enero»
            continue
        first_day, last_day = _month(found["month"], now), _month(found["last"] or found["month"], now)
        if first_day > last_day:  # «de noviembre a febrero», ya en diciembre
            first_day = first_day.replace(year=first_day.year - 1)
        unclear = unclear or (found["join"] == "y" and (first_day.month % 12) + 1 != last_day.month)  # «en enero y marzo»
        since, until = since or first_day, until or _calendar(last_day, "mes", 0)[1]
        t = f"{t[: found.end('head') if found['head'] else found.start()]} {t[found.end() :]}"
        break
    unclear = unclear or (bool(_ENDLESS.search(t) or _SEASONAL.search(t)) and not (until or lasting))
    return _ENDLESS.sub(" ", t), _Period(since, f"{until}T{clock}" if until else "", lasting, each_day, unclear, turns)


def _dates(a: str, b: str, now: datetime) -> tuple[date, date]:
    """Las dos puntas de «del 28 de diciembre al 3 de enero», «del 2 al 8 de marzo», «del lunes al viernes»."""
    since, until = _date_of(a, now), _date_of(b, now)
    if since is None or until is None:
        raise ValueError
    if a in _NAMES or b in _NAMES:
        return since, until + timedelta(days=-((until - since).days // 7) * 7 if until < since else 0)
    if " de " not in a:  # el número es del mismo mes que el final, o del anterior
        month = _calendar(until, "mes", -int(_number(a) > until.day))[0]
        since = month.replace(day=_number(a))
    elif since > until:  # ya ha empezado
        since = since.replace(year=since.year - 1)
    return since, until


def _date_of(text: str, now: datetime) -> date | None:
    """«El lunes», «10 de enero», «fin de mes», «enero», «la semana que viene»."""
    today = now.date()
    if unit := re.search(r"\b(semana|mes|ano)\b", text):
        first_day, last_day = _calendar(today, unit[1], int("fin" not in text))
        return last_day if "fin" in text else first_day
    if text in MONTHS:
        return _month(text, now)
    return next((min(days) for form in ("el {}", "el dia {}", "por {}") if (days := _days(form.format(text), now))), None)


def _month(name: str, now: datetime) -> date:
    """El primer día de ese mes: este, si es el actual; si no, el próximo."""
    month = MONTHS.index(name) + 1
    return date(now.year + (month < now.month), month, 1)


def _calendar(today: date, unit: str, ahead: int) -> tuple[date, date]:
    """El primer y el último día de esta semana, mes o año, o de los siguientes."""
    start = {"semana": today - timedelta(days=today.weekday()), "mes": today.replace(day=1), "ano": today.replace(month=1, day=1)}[unit]
    midnight = datetime.combine(start, time())
    return _later(midnight, ahead, unit).date(), _later(midnight, ahead + 1, unit).date() - timedelta(days=1)


def _later(start: datetime, amount: int, unit: str) -> datetime:
    if unit not in ("mes", "ano"):
        return start + timedelta(**{{"minuto": "minutes", "hora": "hours", "dia": "days", "semana": "weeks"}[unit]: amount})
    month = start.year * 12 + start.month - 1 + amount * (12 if unit == "ano" else 1)
    first_day = date(month // 12, month % 12 + 1, 1)
    length = ((first_day + timedelta(days=31)).replace(day=1) - first_day).days
    return start.replace(year=first_day.year, month=first_day.month, day=min(start.day, length))


# ── Días y horas ─────────────────────────────────────────────────────
def _times(t: str, another_day: bool, now: datetime) -> set[tuple[str, int, bool]]:
    found = {_time(m, t, another_day, now) for m in _AT.finditer(t) if _number(m["h"]) <= 24}  # «a las 25 personas»
    noon, midnight = re.search(r"\bal? mediodia\b", t), re.search(r"\ba medianoche\b", t)
    return found or ({("12:00", 0, True)} if noon else {("00:00", 1, True)} if midnight else set())


def _earlier(early: re.Match[str], event: Said | None, now: datetime) -> Said | None:
    """«La reunión del viernes a las 10, una hora antes»: el aviso no es a la hora de lo que ocurre."""
    if event is None or event.problem or event.in_minutes or event.every_hours or event.every_minutes or event.hours:
        return event if event and event.problem else None
    minutes = 30 if early["half"] else 15 if early["quarter"] else {"min": 1, "hora": 60}.get(early["unit"], 0) * _number(early["n"] or "0")
    if minutes:
        if not event.time:
            return replace(event, vague=event.vague or "cuándo es")
        occurs = datetime.fromisoformat(f"{event.date or now.date().isoformat()}T{event.time}")
        moment = occurs - timedelta(minutes=minutes)
        if moment.date() != occurs.date() and (event.on or event.repeat == "weekdays"):  # caería en otros días de la semana
            return None
        return replace(event, date=moment.date().isoformat() if event.date else "", time=f"{moment:%H:%M}")
    if not event.date:
        return replace(event, vague="qué día es")
    if event.repeat == "monthly" or event.on:  # el día antes del 1 no cae siempre en el mismo número
        return None
    days = _number(early["n"]) * (7 if early["unit"] == "semana" else 1) if early["n"] else 1
    return replace(event, date=(date.fromisoformat(event.date) - timedelta(days=days)).isoformat())


def _span(t: str, now: datetime) -> Said | None:
    found = _SPAN.search(t)
    if not found:
        return None
    if calendar := next((unit for unit in ("days", "weeks", "months", "years") if found[unit]), ""):
        ahead, times, more = _number(found[calendar]), _times(t, True, now), found["and_unit"]
        unit = {"days": "dia", "weeks": "semana", "months": "mes", "years": "ano"}[calendar]
        clock, _, sure = next(iter(times), ("", 0, True))
        if not ahead or len(times) > 1:
            return None
        if more == "hora" and unit == "dia":  # «dentro de dos días y tres horas»
            return Said(in_minutes=(ahead * 24 + _number(found["and"])) * 60)
        moment = _later(now, ahead, unit)
        if more and more != "hora":  # «una semana y dos días»
            moment = _later(moment, _number(found["and"]), more)
        elif found["and_half"] and unit in ("mes", "ano"):
            moment = _later(moment, *((15, "dia") if unit == "mes" else (6, "mes")))
        elif found["and_half"] or more:  # «una semana y media»
            return Said(time=clock, sure=sure, vague="qué día")
        day = _that_week(moment.date(), re.sub(rf"\bdel? (?:{_DAY})\b(?! en\b)", " ", t), unit, ahead, now)
        return Said(date=day.isoformat() if day else "", time=clock, sure=sure, vague="" if day else "qué día")
    if found["half"]:
        minutes = 30
    elif found["minutes"]:
        minutes = _number(found["minutes"])
    elif "cuarto" in found[0] and "hora y" not in found[0]:
        minutes = 45 if found["quarters"] == "tres" else 15
    else:
        minutes = 60 * (_number(found["hours"]) if found["hours"] else 1) + _and(found["more"])
    return Said(in_minutes=minutes) if minutes else None


def _that_week(day: date, t: str, unit: str, ahead: int, now: datetime) -> date | None:
    """«El lunes de dentro de dos semanas» es el lunes de esa semana; «el lunes en ocho días», el siguiente al próximo."""
    names = {m["name"] for m in _NAMED.finditer(t) if m["before"] not in _PEOPLE}
    if not names or names == {_NAMES[day.weekday()]}:
        return day
    wanted = _NAMES.index(names.pop())
    if names:
        return None
    if unit == "semana":
        return day + timedelta(days=wanted - day.weekday())
    if unit == "dia" and ahead in (8, 15):
        return now.date() + timedelta(days=((wanted - now.weekday()) % 7 or 7) + ahead // 7 * 7)
    return None


def _time(found: re.Match[str], t: str, another_day: bool, now: datetime) -> tuple[str, int, bool]:
    """Hora de 24 horas, si pasa al día siguiente («las 12 de la noche») y si no hay duda de que es esa."""
    hour, minute = _number(found["h"]), int(found["mm"] or 0) or _and(found["plus"])
    if minus := found["minus"]:
        hour, minute = hour - 1 or 12, 60 - (15 if minus == "cuarto" else _number(minus))
    around = re.search(rf"\b(?:esta|cada|por las?|todas las) ({_PART})s?\b", t)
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
    for ahead, form in (
        (2, r"\b(?:pasado manana|manana y pasado)\b"),
        (1, r"(?<!\bla )(?<!esta )(?<!cada )(?<!pasado )\bmanana\b"),
        (0, rf"\b(?:hoy|esta {_PART})\b"),
    ):
        if near := re.search(rf"{form}(?:,? (?:el )?({_DAY})\b)?", t):  # «mañana, jueves»
            day = today + timedelta(days=ahead)
            found.add(_agree(day, near[1]) if near[1] else day)
    fixed = [(m, int(m["y"] or 0), MONTHS.index(m["m"]) + 1, _number(m["d"])) for m in _WHOLE.finditer(t)]
    fixed += [(m, int(m["y"] or 0) + 2000 * (len(m["y"] or "") == 2), int(m["m"]), int(m["d"])) for m in _SLASH.finditer(t)]
    for m, year, month, number in fixed + [(m, 0, *_HOLIDAYS[m["name"]]) for m in _HOLIDAY.finditer(t)]:
        day = date(year or today.year + ("ano" in coming), month, number)
        day = day if year or day >= today else day.replace(year=day.year + 1)
        named = re.search(rf"\b({_DAY}),? (?:dia )?$", t[: m.start()])  # «viernes 2 de enero»
        found.add(_agree(day, named[1]) if named else day)
    for m in _DATED.finditer(t):
        if m["sure"] is not None or (0 < int(m["n"]) < 32 and _NAMES[_numbered(int(m["n"]), today, coming).weekday()] == m["name"]):
            found.add(_agree(_numbered(int(m["n"]), today, coming), m["name"]))  # si no, es «los lunes 2 pastillas»
    for m in _NTH.finditer(t):  # «el último día del mes», «el primer lunes de enero»
        starts = _calendar(today, "mes", int(bool(m["coming"])))[0]
        if m["month"]:
            starts = date(int(m["y"] or today.year), MONTHS.index(m["month"]) + 1, 1)
        if (day := _ordinal(starts, m["nth"], m["what"])) < today and not m["y"]:
            after = _later(datetime.combine(starts, time()), 1, "ano" if m["month"] else "mes")
            day = _ordinal(after.date(), m["nth"], m["what"])
        found.add(day)
    if not found:
        for m in _NUMBER.finditer(t):
            if not m["b"] or 0 < int(m["b"]) < 32:  # «coger el 45» es un autobús
                found.add(_numbered(_number(m["a"] or m["b"] or m["c"] or m["d"]), today, coming))
    names = {m["name"] for m in _NAMED.finditer(t) if m["before"] not in _PEOPLE}
    if found and names:  # «el viernes 1 de enero»: un solo día dicho de dos maneras
        return found if {_NAMES[d.weekday()] for d in found} == names else found | {date.min}
    if coming - {"semana"}:  # «un lunes del mes que viene»: falta saber cuál
        return found
    regular = bool(re.search(r"\b(?:los|cada) ", t))
    for name in names:
        ahead = (_NAMES.index(name) - today.weekday()) % 7 or (0 if regular else 7)
        if "semana" in coming:
            ahead = 7 - today.weekday() + _NAMES.index(name)
        elif re.search(r"\besta (?:misma )?semana\b", t):
            ahead = _NAMES.index(name) - today.weekday()
            if ahead < 0:
                raise _Unable(f"El {WEEKDAYS[_NAMES.index(name)]} de esta semana ya ha pasado")
        found.add(today + timedelta(days=ahead))
    return found


def _numbered(number: int, today: date, coming: set[str]) -> date:
    """El próximo día con ese número."""
    if not 1 <= number <= 31:
        raise ValueError
    first = today.replace(day=1)
    while ((number < today.day or "mes" in coming) and first == today.replace(day=1)) or (
        first + timedelta(days=number - 1)
    ).month != first.month:
        first = (first + timedelta(days=32)).replace(day=1)
    return first.replace(day=number)


def _agree(day: date, name: str) -> date:
    if _NAMES[day.weekday()] != name:
        raise _Unable(f"El {day.day} de {MONTHS[day.month - 1]} es {WEEKDAYS[day.weekday()]}, no {WEEKDAYS[_NAMES.index(name)]}")
    return day


def _repeat(t: str) -> str | None:
    if re.search(
        r"\bde lunes a viernes\b|\bentre semana\b|\b(?:cada dia laborable|dias laborables|cada dia habil|dias habiles|dias de diario)\b", t
    ):
        return "weekdays"
    if len(set(re.findall(rf"\b({_DAY})s?\b", t))) > 1:
        return None  # «el martes y el jueves» son dos recordatorios
    if re.search(
        rf"\b(?:todos los|cada|los) (?:{_DAY})s?\b|\b(?:cada|todas las) semanas?\b|\bsemanal(?:mente)?\b|\bve(?:z|ces) (?:a la|por) semana\b",
        t,
    ):
        return "weekly"
    if re.search(
        rf"\bcada ano\b|\btodos los anos\b|\banual(?:mente)?\b|\bvez al ano\b|\b(?:cada|todos los) (?:dia )?{_N} de (?:{_MONTH})\b", t
    ):
        return "yearly"
    if re.search(
        rf"\bcada mes\b|\btodos los meses\b|\bmensual(?:mente)?\b|\bve(?:z|ces) (?:al|por) mes\b|\b(?:cada|los)(?: dias?)? {_N}(?: del?)? mes\b|\b(?:cada dia|(?:todos )?los dias) {_N}(?= (?:a las?|por la|al? medi)\b| ?,| ?$)",
        t,
    ):
        return "monthly"
    if _DAILY.search(t):
        return "daily"
    return "no"


# ── De lo dicho a una cita ───────────────────────────────────────────
def first(said: Said, now: datetime) -> datetime:
    """La primera vez. Lo que falta no se inventa: se pregunta."""
    if said.in_minutes:
        return (now + timedelta(minutes=said.in_minutes, seconds=59)).replace(second=0, microsecond=0)  # nunca antes de lo pedido
    if (gap := said.every_minutes or said.every_hours * 60) and not said.time:
        return (now + timedelta(minutes=gap)).replace(second=0, microsecond=0)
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
    if moment <= now and not said.repeats:
        raise Invalid(f"Ese momento ya ha pasado. Ahora es {human_moment(now)} ({now:%Y-%m-%d})")
    return moment


def trigger(said: Said, now: datetime) -> tuple[str, dict[str, Any]]:
    """El disparador de una automatización que se cumple cuando se ha dicho."""
    moment = first(said, now)
    if not said.repeats:
        return "trigger.once", {"at": f"{moment:%Y-%m-%dT%H:%M}"}
    minute, hours, often = str(moment.minute), said.hours or (moment.hour,), said.every_hours or said.every_minutes
    if gap := said.every_minutes:
        minute = ",".join(str(m) for m in range(moment.minute % gap, 60, gap)) if moment.minute % gap else f"*/{gap}"
    if often and not said.hours:
        hours = tuple((moment.hour + n) % 24 for n in range(0, 24, said.every_hours or 1))
    days = {
        "daily": "* * *",
        "weekdays": "* * 1-5",
        "weekly": f"* * {moment.isoweekday() % 7}",
        "monthly": f"{moment.day} * *",
        "yearly": f"{moment.day} {moment.month} *",
    }["daily" if often and said.repeat != "weekdays" else said.repeat]
    cron = f"{minute} {'*' if len(hours) == 24 else ','.join(map(str, sorted(hours)))} {said.on or days}"
    return "trigger.schedule", {"cron": cron} | {k: v for k, v in (("since", said.since), ("until", said.until)) if v}
