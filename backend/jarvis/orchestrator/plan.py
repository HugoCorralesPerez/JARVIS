"""Formas estructuradas que el coordinador y el auditor deben devolver, y comprobaciones que no dependen de ningún modelo."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, create_model, model_validator

FILE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:md|docx|html|txt|py|js|ts|json|csv|xlsx|svg|png|sql|css))\b")

# «He creado informe.md», «Archivos generados: a.csv». No cuenta «crea tu config.json», que es una instrucción.
# «No.», «Hecho», «Lo siento, no puedo»: por escrito, pero sin contenido. Una cifra o una frase corta sí valen.
HOLLOW = re.compile(r"(?i)(?:\W|\b(?:no|s[ií]|ok|vale|hecho|listo|terminado|completado|lo siento|puedo|pude|lo s[eé]|s[eé]|hacerlo)\b)*")
CLAIM = r"\b(?:(?:cread|guardad|generad|exportad|añadid|redactad)[oa]s?|escrit[oa]s?|creé|guardé|generé|exporté|escribí)\b"


class MissionTask(BaseModel):
    title: str = Field(description="Qué se hace, en menos de 10 palabras", min_length=3, max_length=120)
    agent: str = Field(description="Identificador del agente que la hace")
    instructions: str = Field(description="Encargo completo: qué hacer, con qué datos y con qué calidad", min_length=15, max_length=2500)
    deliverable: str = Field(
        description="Resultado comprobable. Si es un archivo, su nombre exacto, por ejemplo informe.md", min_length=3, max_length=400
    )
    depends_on: list[int] = Field(default_factory=list, description="Números de tareas anteriores cuyo resultado necesita")


class MissionPlan(BaseModel):
    summary: str = Field(description="Cómo se va a conseguir, en una o dos frases", max_length=700)
    success_criteria: list[str] = Field(description="Condiciones comprobables para darlo por bueno", min_length=1, max_length=6)
    tasks: list[MissionTask] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _order(self) -> MissionPlan:
        for number, task in enumerate(self.tasks, 1):
            if wrong := [d for d in task.depends_on if not 1 <= d < number]:
                raise ValueError(f"La tarea {number} solo puede depender de tareas anteriores, no de {wrong}")
        return self


def plan_shape(agents: list[str]) -> type[MissionPlan]:
    """El mismo plan, pero el esquema solo admite agentes que existen: el modelo no puede inventarse uno."""
    choice = Literal[tuple(agents)]  # type: ignore[valid-type]
    task = create_model("MissionTask", __base__=MissionTask, agent=(choice, Field(description="Identificador del agente que la hace")))  # type: ignore[arg-type]
    return create_model("MissionPlan", __base__=MissionPlan, tasks=(list[task], Field(min_length=1, max_length=8)))  # type: ignore[valid-type]


class Audit(BaseModel):
    approved: bool = Field(description="true solo si cumple lo pedido sin errores importantes")
    score: int = Field(description="Calidad de 0 a 100", ge=0, le=100)
    issues: list[str] = Field(default_factory=list, description="Problemas concretos y dónde están", max_length=8)
    corrections: str = Field("", description="Qué debe cambiar exactamente quien lo hizo", max_length=1500)


class Recovery(BaseModel):
    action: Literal["retry", "reassign", "skip", "abort"] = Field(
        description="retry: el mismo agente con instrucciones mejores; reassign: otro agente; skip: seguir sin esta tarea; abort: no tiene sentido seguir"
    )
    agent: str = Field("", description="Nuevo agente si action es reassign")
    instructions: str = Field("", description="Encargo corregido si action es retry o reassign", max_length=2500)
    reason: str = Field(description="Por qué, en una frase", max_length=400)


def expected_files(deliverable: str) -> list[str]:
    return list(dict.fromkeys(FILE.findall(deliverable)))


def _locate(root: Path, files: list[Path], name: str) -> Path | None:
    direct = root / name
    if direct.is_file():
        return direct
    return next((f for f in files if f.name == Path(name).name), None)


def verify(
    root: Path, files: list[Path], deliverable: str, output: str, artifacts: list[dict[str, Any]], calls: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Hechos comprobables antes de pedir opinión a nadie: ¿existe?, ¿tiene contenido?, ¿es válido?, ¿pasan las pruebas?"""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    for name in expected_files(deliverable):
        path = _locate(root, files, name)
        check(
            f"Existe {name}",
            path is not None and path.stat().st_size > 0,
            "" if path else "el archivo prometido no está en el espacio de trabajo",
        )
    produced = {Path(a["path"]).name for a in artifacts}
    present = {f.name for f in files}
    claimed = {Path(n).name for n in FILE.findall(output) if re.search(rf"(?i){CLAIM}[^.]{{0,80}}{re.escape(n)}", output)}
    for name in sorted(claimed - present - produced):
        check(f"Afirma haber creado {name}", False, "ese archivo no existe")
    for artifact in artifacts:
        path = next((f for f in files if f.name == Path(artifact["path"]).name), None)
        if path is None:
            continue
        try:
            if path.suffix == ".py":
                ast.parse(path.read_text(encoding="utf-8"))
                check(f"{path.name} es Python válido", True)
            elif path.suffix == ".json":
                json.loads(path.read_text(encoding="utf-8"))
                check(f"{path.name} es JSON válido", True)
        except (SyntaxError, ValueError) as error:
            check(f"{path.name} es válido", False, str(error)[:160])
    tests = [c for c in calls if c["tool"] == "tests_run" and c["status"] == "ok"]
    if tests:
        check("Pruebas automáticas", "TODAS LAS PRUEBAS PASAN" in tests[-1]["summary"], tests[-1]["summary"][:160])
    elif any(f.name.startswith("test_") for f in files if f.name in produced):
        check("Pruebas ejecutadas", False, "hay pruebas escritas pero no se han ejecutado")
    if HOLLOW.fullmatch(output) and not artifacts:
        check("Hay respuesta", False, "la respuesta está vacía o no dice nada")
    return checks
