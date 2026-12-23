"""Detección de secretos y datos personales.

`redact` se aplica a todo lo que va a registros. `find_secrets` decide qué no puede
guardarse nunca en memoria, lo pida quien lo pida.
"""

from __future__ import annotations

import re
from typing import Any

_ALWAYS = r"(?:contraseñ[ao]s?|passwords?|passwd|pwd|passphrase)"
_MAYBE = r"(?:claves?|api[_\s-]?key|secret|token|pin|cvv|cvc|c[oó]digo\s+de\s+(?:acceso|seguridad|verificaci[oó]n))"
_ABOUT = r"(?:\s+(?!(?:es|is|son)\b)[\w.@/'’-]+){0,6}?"  # «del banco», «de acceso a la tienda»
_IS = r"\s*(?:\b(?:es|is|son|era)\b|=|:)\s*[\"']?"
_MIXED = r"(?=[^\s\"',;]*\d)(?=[^\s\"',;]*[^\W\d_])[^\s\"',;]{6,}"  # letras y cifras juntas
_LOOKS_SECRET = rf"(?:{_MIXED}|\d{{3,8}}\b(?!\s*(?:[^\W\d_]|%|€|\$)|[.,]\d)|[^\s\"',;]*[^\w\s\"',;.()][^\s\"',;]{{3,}})"

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)),
    ("token", re.compile(r"\b(?:sk|pk|rk)[-_](?:[A-Za-z0-9]+[-_])*[A-Za-z0-9_-]{16,}")),
    ("token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("clave AWS", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("clave Google", re.compile(r"\bAIza[A-Za-z0-9_-]{30,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("credencial en URL", re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)")),
    # «mi contraseña del banco es …»: tras esta palabra, cualquier valor lo es.
    ("contraseña", re.compile(rf"(?i)\b{_ALWAYS}{_ABOUT}{_IS}(?P<value>[^\s\"',;]{{4,}})")),
    # «la clave del wifi es …»: la palabra tiene otros usos («la clave del éxito es trabajar»), así que el valor debe parecerlo.
    ("contraseña", re.compile(rf"(?i)\b{_MAYBE}{_ABOUT}{_IS}(?P<value>{_LOOKS_SECRET})")),
    ("contraseña", re.compile(rf"(?i)\b(?:{_ALWAYS}|{_MAYBE})\s+[\"']?(?P<value>{_MIXED})")),
    # «Gato-2026 es mi contraseña», «uso Gato-2026 como clave»
    (
        "contraseña",
        re.compile(rf"(?i)(?P<value>{_MIXED})[\"']?\s+(?:es|is|como|as)\s+(?:(?:mi|la|su|my|the|una|a)\s+)?(?:{_ALWAYS}|{_MAYBE})\b"),
    ),
]
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_DNI = re.compile(r"\b(?:\d{8}|[XYZ]\d{7})-?[A-Z]\b")

_SENSITIVE_TOPICS = re.compile(
    r"(?i)\b(?:diagn[oó]stic\w*|enfermedad\w*|depresi[oó]n|ansiedad|embaraz\w*|vih|c[aá]ncer|medicaci[oó]n|"
    r"religi[oó]n|cat[oó]lic\w*|musulm[aá]n\w*|jud[ií][oa]s?|ate[oa]s?|partido pol[ií]tico|voto a|afiliad\w+|sindicat\w+|"
    r"homosexual\w*|bisexual\w*|orientaci[oó]n sexual|antecedentes penales|salario|sueldo|n[oó]mina|deuda\w*|hipoteca)\b"
)


def _luhn(digits: str) -> bool:
    total = 0
    for i, char in enumerate(reversed(digits)):
        n = int(char)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def find_secrets(text: str) -> list[str]:
    """Tipos de secreto presentes en el texto (vacío si no hay ninguno)."""
    found = [label for label, pattern in _SECRET_PATTERNS if pattern.search(text)]
    if any(_luhn(re.sub(r"\D", "", m.group())) for m in _CARD.finditer(text)):
        found.append("tarjeta bancaria")
    if _IBAN.search(text):
        found.append("cuenta bancaria")
    if _DNI.search(text):
        found.append("documento de identidad")
    return sorted(set(found))


def is_sensitive(text: str) -> bool:
    """Salud, ideología, finanzas personales…: solo se recuerda con confirmación."""
    return bool(_SENSITIVE_TOPICS.search(text))


def redact(text: str) -> str:
    for label, pattern in _SECRET_PATTERNS:
        if "value" in pattern.groupindex:
            text = pattern.sub(lambda m: m.group().replace(m.group("value"), "[oculto]"), text)
        else:
            text = pattern.sub(f"[{label} oculto]", text)
    return _CARD.sub(lambda m: "[tarjeta oculta]" if _luhn(re.sub(r"\D", "", m.group())) else m.group(), text)


def redact_data(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_data(v) for v in value]
    return value
