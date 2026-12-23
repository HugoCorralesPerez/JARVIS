"""Errores del dominio. Todos llevan código estable, mensaje legible y estado HTTP."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


class JarvisError(Exception):
    code = "error"
    status = 500

    def __init__(self, message: str, *, details: Any = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            body["details"] = self.details
        return body


class NotFound(JarvisError):
    code, status = "not_found", 404


class Invalid(JarvisError):
    code, status = "invalid", 422


class Conflict(JarvisError):
    code, status = "conflict", 409


class Denied(JarvisError):
    code, status = "denied", 403


class Unavailable(JarvisError):
    """Una dependencia local (modelo, voz, entorno aislado) no está lista."""

    code, status = "unavailable", 503


class ModelError(JarvisError):
    code, status = "model_error", 502


class BudgetExceeded(JarvisError):
    code, status = "budget_exceeded", 429


class RunCancelled(JarvisError):
    code, status = "cancelled", 409


class RunPaused(JarvisError):
    code, status = "paused", 409


_VALIDATION = {
    "missing": "falta este dato",
    "extra_forbidden": "no se reconoce",
    "greater_than_equal": "debe ser {ge} o más",
    "less_than_equal": "debe ser {le} o menos",
    "greater_than": "debe ser mayor que {gt}",
    "less_than": "debe ser menor que {lt}",
    "string_too_short": "es demasiado corto (mínimo {min_length})",
    "string_too_long": "es demasiado largo (máximo {max_length})",
    "string_pattern_mismatch": "no tiene el formato esperado",
    "string_type": "debe ser un texto",
    "int_type": "debe ser un número entero",
    "int_parsing": "debe ser un número entero",
    "int_from_float": "debe ser un número entero",
    "float_type": "debe ser un número",
    "float_parsing": "debe ser un número",
    "bool_type": "debe ser sí o no",
    "bool_parsing": "debe ser sí o no",
    "literal_error": "debe ser uno de estos valores: {expected}",
    "list_type": "debe ser una lista",
    "dict_type": "debe ser un objeto",
    "model_type": "debe ser un objeto",
    "model_attributes_type": "debe ser un objeto",
    "too_short": "necesita al menos {min_length}",
    "too_long": "admite como máximo {max_length}",
    "json_invalid": "no es JSON válido",
}


def explain(errors: Sequence[Mapping[str, Any]], names: Mapping[str, str] | None = None) -> list[dict[str, str]]:
    """Traduce los errores de validación de Pydantic a algo que se pueda leer: [{field, message}]."""
    found = []
    for error in errors:
        path = ".".join(str(part) for part in error["loc"] if part != "body")
        template = _VALIDATION.get(error["type"])
        values = {k: str(v).replace(" or ", " o ") for k, v in error.get("ctx", {}).items()}
        reason = template.format(**values) if template else str(error["msg"]).removeprefix("Value error, ")
        label = (names or {}).get(path, path)
        found.append({"field": path, "message": f"«{label}» {reason}" if template and label else reason})
    return found
