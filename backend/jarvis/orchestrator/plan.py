"""Formas estructuradas que el coordinador y el auditor deben devolver, y comprobaciones que no dependen de ningún modelo."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from ..core.util import all_required, clip, plain
from ..tools.python import unknown_names
from ..tools.registry import MADE_UP

FILE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:md|docx|html|txt|py|js|ts|json|csv|xlsx|svg|png|sql|css))\b")

# «He creado informe.md», «Archivos generados: a.csv». No cuenta «crea tu config.json», que es una instrucción.
# «No.», «Hecho», «Lo siento, no puedo»: por escrito, pero sin contenido. Una cifra o una frase corta sí valen.
HOLLOW = re.compile(r"(?i)(?:\W|\b(?:no|s[ií]|ok|vale|hecho|listo|terminado|completado|lo siento|puedo|pude|lo s[eé]|s[eé]|hacerlo)\b)*")
# Lo que se pide crear («escribe informe.md», «guárdalo en datos.csv»), no lo que se da para leer («analiza ventas.csv», «a partir de notas.txt»).
MAKE = re.compile(
    r"(?i)\b(?:escrib|cre[aeé]|gener|gu[aá]rd|redact|prepar|entreg|export|haz\b|hag|hacer|produc|elabor|dibuj|desarroll|program|constru|resultado|llam)"
)
SOURCE = re.compile(
    r"(?i)\b(?:de|del|desde|con|sobre|según|contra|(?:us|le|anali[zc]|resum|revis|mir|consult|abr|compar|proces|carg|interpret|explic|traduc|corrig|audit|extra)\w*)"
    r"\s+(?:(?:el|la|los|las|mi|mis|archivo|fichero|datos|tabla)\s+)*[«\"'`(]*$"
)
TESTS, ANSWER = "Pruebas automáticas", "Hay respuesta"
SIMULATED = re.compile(r"(?i)\b(?:simulad|simulaci|aleatori|al azar|fictici|inventad|de ejemplo|de muestra|de prueba)")
CLAIM = r"\b(?:(?:cread|guardad|generad|exportad|añadid|redactad)[oa]s?|escrit[oa]s?|creé|guardé|generé|exporté|escribí)\b"
SECTION = re.compile(r"(?m)^(?:#{1,4}[ \t]+(\S.*?)|\*\*([^*\n]+)\*\*:?)[ \t]*$")
# Un texto que habla de guardar un archivo es un mensaje sobre el documento, no el documento.
ABOUT_FILE = re.compile(r"(?i)\b(?:cre|guard|gener|redact|entreg|escri|adjunt)\w*\b[^.\n]{0,60}\b(?:archivo|fichero|documento|informe)\b")
OFFER = re.compile(r"\n+[^\n]*¿(?:quieres|deseas|necesitas|prefieres|te gustaría)\b[^\n]*\?\W*$", re.I)


class MissionTask(BaseModel):
    title: str = Field(description="Qué se hace, en menos de 10 palabras", min_length=3, max_length=120)
    agent: str = Field(description="Identificador del agente que la hace")
    instructions: str = Field(description="Encargo completo: qué hacer, con qué datos y con qué calidad", min_length=15, max_length=2500)
    deliverable: str = Field(
        description="Resultado comprobable. Si es un archivo, su nombre exacto, por ejemplo informe.md", min_length=3, max_length=400
    )
    depends_on: list[int] = Field(default_factory=list, description="Números de tareas anteriores cuyo resultado necesita")


class MissionPlan(BaseModel):
    summary: str = Field(description="Cómo se va a conseguir, en una o dos frases y sin decir cuántas tareas son", max_length=700)
    success_criteria: list[str] = Field(description="Condiciones comprobables para darlo por bueno", min_length=1, max_length=6)
    tasks: list[MissionTask] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _order(self) -> MissionPlan:
        for number, task in enumerate(self.tasks, 1):
            if wrong := [d for d in task.depends_on if not 1 <= d < number]:
                raise ValueError(f"La tarea {number} solo puede depender de tareas anteriores, no de {wrong}")
        self._tidy()
        return self

    def _tidy(self) -> None:
        """Lo que el resumen y los criterios dicen de las tareas tiene que coincidir con las que hay."""
        count = f"{len(self.tasks)} tareas" if len(self.tasks) > 1 else "una sola tarea"
        kept = [sentence for sentence in re.split(r"(?<=[.;])\s+", self.summary) if not RECAST.search(sentence)]
        self.summary = COUNTED.sub(lambda said: said[1] + count, " ".join(kept) or f"El objetivo se divide en {count}.", count=1)
        numbers = {c: [int(n) for n in re.findall(r"(?i)\btarea\s+(\d+)", c)] for c in self.success_criteria}
        self.success_criteria = [
            c for c, cited in numbers.items() if all(1 <= n <= len(self.tasks) for n in cited)
        ] or self.success_criteria


# Medir un programa solo tiene sentido si el objetivo habla de datos o de rendimiento. Si no, los agentes acaban inventando las cifras.
ABOUT_DATA = re.compile(
    r"(?i)\bdatos|\banal[ií]|estad[ií]stic|m[eé]tric|\bmid[ae]|\bmedi[rc]|rendimiento|gr[aá]fic|benchmark|csv|excel|cifras"
)
MEASURING = re.compile(
    r"(?i)rendimiento|tiempos? de (?:respuesta|ejecuci|carga)|uso de (?:la )?(?:memoria|cpu|recursos)|m[eé]tric|estad[ií]stic|benchmark"
)
TESTING = re.compile(
    r"(?i)^\W*(?:prob|prueb|test|valid|verific|ejecu\w+\s+(?:(?:y|del?|las?|el|los|una?s?|sus)\s+)*"
    r"(?:prob|prueb|test|valid|verific|prototip|program|script|aplicaci|c[oó]dig|[\w-]+\.(?:py|js|html)\b))"
)
DATA = re.compile(r"\.(?:csv|tsv|xlsx|json|db|sqlite)\b")
# Frases sobre cómo se ha rehecho el plan: a quien tiene que aprobarlo no le dicen nada. «Una aplicación para crear y eliminar
# tareas» no es una de ellas: tiene que hablar de algo ya hecho («se eliminó la tarea…») o de las reglas del plan.
RECAST = re.compile(
    r"(?i)\b(?:se|he|ha|han|hemos)\s+(?:han?\s+)?(?:elimin|suprim|descart|quit)(?:ad[oa]s?|[oó]|aron|an?)\s+(?:la|las|una|dos|esa|esas)\s+tareas?\b"
    r"|\b(?:cumpl|respet|sig)\w+\s+(?:con\s+)?(?:todas\s+)?(?:la|las)\s+reglas?\s+(?:de\s+(?:que|la\s+planificaci[oó]n|los?\s+planes?)|del\s+plan|indicad|dad|fijad|establecid)"
)
# En cuántas tareas se divide el trabajo, no cualquier número de tareas: «permite añadir una tarea» no habla del plan.
COUNTED = re.compile(
    r"(?i)(\bplan de\s+|\b(?:divid|repart|organiz|estructur|descomp|consta|compuest|compon)\w*\b[^.;\n]{0,60}?\b)"
    r"(?:\d+|una|dos|tres|cuatro|cinco|seis|siete|ocho)\s+tareas?\b"
)

MAKERS = {
    ".md": ("document_create", "files_write", "code_run"),
    ".html": ("document_create", "files_write", "code_run"),
    ".docx": ("document_create", "code_run"),
    ".svg": ("data_chart", "files_write", "code_run"),
    ".png": ("code_run",),
    ".xlsx": ("code_run",),
}


def as_document(text: str, name: str) -> tuple[str, str] | None:
    """Título y texto de un documento escrito entero en la respuesta en lugar de en su archivo.

    Un modelo pequeño lo hace a menudo, y pedirle que lo repita cuesta lo mismo que la primera vez. Ante la duda no se da por
    documento: un resumen, un aviso o algo a medias no pueden acabar guardados como si fueran el trabajo.
    """
    sections = list(SECTION.finditer(text))
    if len(sections) < 3:
        return None
    lead, body = text[: sections[0].start()].strip(), text[sections[0].end() :].strip()
    if re.search(CLAIM, lead, re.I) or ABOUT_FILE.search(body) or Path(name).name in body or len(body) < 800:
        return None
    title = plain(sections[0][1] or sections[0][2]).strip(" :")
    if len(lead) > 600:  # no es un saludo: el documento empieza ahí
        title, body = "", text
    elif FILE.fullmatch(title):
        title = ""
    return title, OFFER.sub("", body)


def writes(name: str, tools: Iterable[str]) -> str:
    """La herramienta con la que se puede crear ese archivo, o nada si no hay ninguna."""
    own = set(tools)
    return next((t for t in MAKERS.get(Path(name).suffix, ("files_write", "code_run")) if t in own), "")


def _joined(tasks: list[MissionTask]) -> list[MissionTask]:
    """Quien programa prueba lo suyo: si el plan pone aparte las pruebas de su programa, las dos tareas son una."""
    for number, task in enumerate(tasks, 1):
        own = max(task.depends_on, default=0)
        maker = tasks[own - 1]
        if not own or not (task.agent == maker.agent == "coder" and TESTING.match(task.title)):
            continue
        maker.instructions = clip(f"{maker.instructions}\n\nDespués: {task.instructions}", 2500)
        maker.deliverable = clip(f"{maker.deliverable} y {task.deliverable}", 400)
        maker.depends_on = sorted({*maker.depends_on, *(d for d in task.depends_on if d != own)})
        rest = [t for t in tasks if t is not task]
        for t in rest:
            t.depends_on = sorted({own if d == number else d - (d > number) for d in t.depends_on})
        return _joined(rest)
    return tasks


FIGURES = re.compile(r"(?i)gr[aá]fic|estad[ií]stic|m[eé]tric|\bdatos\b|\bcifras\b")
CHART = re.compile(r"\.(?:svg|png)\b")
STRATEGY = re.compile(r"(?i)\b(?:plan|estrateg|riesg|prior|deci[sd]|recom|ruta|viab|negoci|mercad|cost|presup|lanza)")


def _uncalled(tasks: list[MissionTask], goal: str, data: bool) -> list[str]:
    """Lo que el plan añade por su cuenta. Alarga el trabajo y, si hacen falta cifras que nadie tiene, acaban inventadas."""
    if ABOUT_DATA.search(goal):
        return []
    found = []
    for number, t in enumerate(tasks, 1):
        name, text = f"La tarea {number} ({t.title})", f"{t.title} {t.instructions} {t.deliverable}"
        before = [tasks[d - 1] for d in t.depends_on]
        given = any(DATA.search(b.deliverable) for b in before)
        if any(b.agent == "coder" for b in before) and not given and t.agent != "coder" and MEASURING.search(text):
            found.append(
                f"{name} pide medir el programa. Nadie lo ha pedido, no hay datos y habría que inventarlos: quien programa ya prueba lo que hace. "
                "Quita esas mediciones, y la tarea entera si solo consiste en eso."
            )
        elif (
            t.agent == "analyst"
            and not data
            and not given
            and (FIGURES.search(text) or DATA.search(t.deliverable) or CHART.search(t.deliverable))
        ):
            found.append(f"{name} necesita datos y no hay ninguno: habría que inventarlos. Quítala.")
        elif t.agent == "strategist" and number < len(tasks) and not STRATEGY.search(goal):
            found.append(f"{name} no la ha pedido nadie. Quítala.")
    return found


def plan_shape(agents: Mapping[str, Iterable[str]], files: Sequence[str] = (), goal: str = "", data: bool = False) -> type[MissionPlan]:
    """El mismo plan, pero solo admite agentes que existen y pueden hacerlo, y tiene que entregar los archivos que se pidieron por su nombre.

    `agents`: cada agente con las herramientas que puede usar ahora mismo. `goal`: el objetivo, para no añadirle mediciones que nadie pidió.
    """
    told: list[str] = []
    choice = Literal[tuple(agents)]  # type: ignore[valid-type]
    task = create_model("MissionTask", __base__=MissionTask, agent=(choice, Field(description="Identificador del agente que la hace")))  # type: ignore[arg-type]

    class Plan(MissionPlan):
        @model_validator(mode="after")
        def _delivers(self) -> Plan:
            if goal:  # si el plan lo escribes tú, se queda como lo has escrito
                self.tasks = _joined(self.tasks)
                self._tidy()
            promised = {Path(name).name for t in self.tasks for name in expected_files(t.deliverable)}
            if missing := [name for name in files if Path(name).name not in promised]:
                raise ValueError(f"Se ha pedido {' y '.join(missing)}: tiene que ser el «deliverable» de la tarea que lo escribe")
            for t in self.tasks:
                for name in expected_files(t.deliverable):
                    able = [a for a, tools in agents.items() if writes(name, tools)]
                    if able and t.agent not in able:
                        raise ValueError(f"«{t.agent}» no puede crear archivos: {name} se lo tienes que encargar a {' o '.join(able)}")
            if goal and not told and (extra := _uncalled(self.tasks, goal, data)):
                told.extend(extra)  # se le dice una vez: si insiste, vale más ese plan que ninguno
                raise ValueError(" ".join(extra))
            return self

    return create_model("MissionPlan", __base__=Plan, tasks=(list[task], Field(min_length=1, max_length=8)))  # type: ignore[valid-type]


class Point(BaseModel):
    asked: str = Field(description="Algo concreto que se pidió", max_length=200)
    found: str = Field(description="Qué hay en el resultado sobre eso: la cifra, la frase o que falta", max_length=300)
    met: bool = Field(description="true si está y es correcto")


class Audit(BaseModel):
    model_config = ConfigDict(json_schema_extra=all_required)  # primero comprueba y solo después decide

    points: list[Point] = Field(default_factory=list, description="Lo que se pidió, comprobado punto por punto", max_length=8)
    issues: list[str] = Field(default_factory=list, description="Problemas importantes y dónde están. Vacío si no hay", max_length=8)
    corrections: str = Field("", description="Qué debe cambiar exactamente quien lo hizo. Vacío si nada", max_length=1500)
    approved: bool = Field(description="true si todos los puntos se cumplen y no hay errores importantes")

    @model_validator(mode="after")
    def _coherent(self) -> Audit:
        """Un modelo pequeño puede contradecirse en el veredicto: manda lo que ha comprobado punto por punto."""
        missing = [p for p in self.points if not p.met]
        if missing:
            self.approved = False
            self.issues = self.issues or [f"{p.asked}: {p.found}" for p in missing]
        elif self.points and not self.issues:
            self.approved = True
        return self


class Recovery(BaseModel):
    action: Literal["retry", "reassign", "skip", "abort"] = Field(
        description="retry: el mismo agente con instrucciones mejores; reassign: otro agente; skip: seguir sin esta tarea; abort: no tiene sentido seguir"
    )
    agent: str = Field("", description="Nuevo agente si action es reassign")
    instructions: str = Field("", description="Encargo corregido si action es retry o reassign", max_length=2500)
    reason: str = Field(description="Por qué, en una frase", max_length=400)


def recovery_shape(agents: Iterable[str]) -> type[Recovery]:
    """La misma decisión, pero solo se puede pasar la tarea a quien es capaz de hacerla."""
    choice = Literal[("", *agents)]  # type: ignore[valid-type]
    return create_model("Recovery", __base__=Recovery, agent=(choice, Field("", description="Nuevo agente si action es reassign")))  # type: ignore[arg-type]


def expected_files(deliverable: str) -> list[str]:
    return list(dict.fromkeys(FILE.findall(deliverable)))


def requested_files(goal: str) -> list[str]:
    """Archivos que el objetivo pide crear por su nombre. Ante la duda no se incluye: exigir un dato de partida llevaría a inventarlo."""
    found: list[str] = []
    for sentence in re.split(r"(?<=[.;:!?])\s+|\n+", goal):
        end, making = 0, False
        for match in FILE.finditer(sentence):
            lead = sentence[end : match.start()]
            if not re.fullmatch(r"[\s,«»\"'`()]*(?:y|e|o|además de)?[\s«\"'`(]*", lead) or not end:  # «a.md y b.md» comparten verbo
                making = bool(MAKE.search(lead)) and not SOURCE.search(lead)
            if making:
                found.append(match.group(1))
            end = match.end()
    return list(dict.fromkeys(found))


def _locate(root: Path, files: list[Path], name: str) -> Path | None:
    direct = root / name
    if direct.is_file():
        return direct
    return next((f for f in files if f.name == Path(name).name), None)


def _claims(output: str, name: str) -> bool:
    """¿Dice que ha creado ese archivo? «No he creado app.py» o una tabla con «app.py · Pendiente» no lo dicen."""
    for match in re.finditer(rf"(?i){CLAIM}(?:[^.\n|]{{0,80}}|[^.\n|]{{0,40}}:\s*\n[\s>*•`-]*){re.escape(name)}", output):
        line = output[output.rfind("\n", 0, match.start()) + 1 : match.start()]
        if not re.search(r"(?i)\b(?:no|ni|sin|nunca|tampoco|falta|pendiente|cuando|una vez)\b[^.;:]*$", line):
            return True
    return False


# Bibliotecas que un modelo da por usadas porque la investigación las recomendaba: cómo se citan y qué las delata en el código.
LIBRARIES = {
    "fastapi": "fastapi",
    "flask": "flask",
    "django": "django",
    "streamlit": "streamlit",
    "sqlalchemy": "sqlalchemy",
    "postgresql": "psycopg|asyncpg|postgres",
    "mysql": "mysql",
    "mongodb": "mongo",
    "react": "react",
    "next.js": r"\bnext\b",
    "angular": "angular",
    "vue": r"\bvue\b",
}
_LIBRARY = rf"\b({'|'.join(map(re.escape, LIBRARIES))})\b"
_MADE = r"(?:desarrollad|implementad|constru[ií]d|hech|cread|escrit|programad)[oa]s?"
USES = re.compile(
    rf"(?i)\b(?:us[aó]|utiliz[aó]|{_MADE}\s+(?:con|en|sobre|usando|mediante)|(?:he|hemos|han?)\s+{_MADE}\b[^.;\n]{{0,60}}?\bcon)\b"
    rf"[^.;\n]{{0,40}}?{_LIBRARY}"
)
PROGRAM = re.compile(r"(?i)\b(?:prototipo|programa|aplicaci[oó]n|app|backend|servidor|[\w-]+\.(?:py|js|html))\b")
# «Sin Flask», «en producción se usaría React», «inspirado en Django»: habla de ella, pero no dice que esté.
HEDGED = re.compile(
    r"(?i)\b(?:sin|no|ni|aunque|en (?:lugar|vez) de|podr|futur|migra|sustitu|recomend|inspir|similar|equivalent|estilo|producci)"
)


def code_of(files: Iterable[Path]) -> str:
    """Lo que hacen los programas, sin lo que cuentan de sí mismos en descripciones y comentarios."""
    parts = []
    for file in files:
        if file.suffix not in (".py", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".html"):
            continue
        text = file.read_text(encoding="utf-8", errors="replace")[:200_000]
        if file.suffix == ".py":
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node):
                    node.body = node.body[1:] or [ast.Pass()]
            text = ast.unparse(tree)
        parts.append(text)
    return "\n".join(parts)


def _about(source: str) -> str:
    """La descripción con la que empieza un programa."""
    try:
        return ast.get_docstring(ast.parse(source)) or ""
    except (SyntaxError, ValueError):
        return ""


def _unused(text: str, code: str, *, own: bool = False) -> list[str]:
    """Bibliotecas que el texto dice que el programa usa y no usa. `own`: es la descripción del propio programa."""
    names: list[str] = []
    for line in re.split(r"(?<=[.;])\s+|\n", text):
        if not HEDGED.search(line) and (own or PROGRAM.search(line)):
            names += re.findall(f"(?i){_LIBRARY}", line) if own else USES.findall(line)
    return [name for name in dict.fromkeys(names) if not re.search(LIBRARIES[name.lower()], code, re.I)]


def attainable(opinion: Audit, goal: str, code: str) -> Audit:
    """El dictamen sin lo que no se puede hacer: usar una biblioteca que aquí no se puede instalar y que el objetivo no nombra.

    La investigación recomendaba FastAPI, el auditor exigía reescribir el prototipo con ella y el Programador se perdía intentándolo.
    """

    def beyond(text: str) -> bool:
        names = {name.lower() for name in re.findall(f"(?i){_LIBRARY}", text)}
        return any(not re.search(rf"\b{re.escape(name)}\b", goal, re.I) and not re.search(LIBRARIES[name], code, re.I) for name in names)

    orders = re.split(r"\n+|(?<=\D[.;])\s+", opinion.corrections)
    return Audit(
        points=[p for p in opinion.points if p.met or not beyond(f"{p.asked} {p.found}")],
        issues=[issue for issue in opinion.issues if not beyond(issue)],
        corrections="\n".join(o.strip() for o in orders if o.strip() and not beyond(o)),
        approved=opinion.approved,
    )


def verify(
    root: Path, files: list[Path], deliverable: str, output: str, artifacts: list[dict[str, Any]], calls: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Hechos comprobables antes de pedir opinión a nadie: ¿existe?, ¿tiene contenido?, ¿es válido?, ¿pasan las pruebas?"""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "", *, sure: bool = True) -> None:
        """`sure`: es un hecho. Lo que solo se deduce del texto puede pedir una corrección, pero no tirar el trabajo."""
        checks.append({"name": name, "ok": ok, "detail": detail, "sure": sure})

    expected = expected_files(deliverable)
    for name in expected:
        path = _locate(root, files, name)
        check(
            f"Existe {name}",
            path is not None and path.stat().st_size > 0,
            "" if path else "el archivo prometido no está en el espacio de trabajo",
        )
    produced = {Path(a["path"]).name for a in artifacts}
    present = {f.name for f in files}
    claimed = {Path(n).name for n in FILE.findall(output) if _claims(output, n)}
    for name in sorted(claimed - present - produced - {Path(n).name for n in expected}):  # si se esperaba, ya consta que falta
        check(f"Afirma haber creado {name}", False, "ese archivo no existe", sure=False)
    for artifact in artifacts:
        path = next((f for f in files if f.name == Path(artifact["path"]).name), None)
        if path is None:
            continue
        try:
            if path.suffix == ".py":
                ast.parse(text := path.read_text(encoding="utf-8"))
                check(f"{path.name} es Python válido", True)
                if odd := list(unknown_names(text).values()):
                    check(f"{path.name} usa nombres que no existen", False, "; ".join(odd[:8]), sure=False)
            elif path.suffix == ".json":
                json.loads(path.read_text(encoding="utf-8"))
                check(f"{path.name} es JSON válido", True)
        except (SyntaxError, ValueError) as error:
            check(f"{path.name} tiene un error de escritura", False, str(error)[:160])
    tests = [c for c in calls if c["tool"] in ("tests_run", "shell_run") and c["status"] == "ok" and "PRUEBAS" in c["summary"][:30]]
    if tests:
        said = tests[-1]["summary"].split(" Código de salida")[0][:160].capitalize()
        check(TESTS, said.startswith("Todas las pruebas pasan"), said)
    elif any(f.name.startswith("test_") for f in files if f.name in produced):
        check("Pruebas ejecutadas", False, "hay pruebas escritas pero no se han ejecutado")
    if any(c["summary"].startswith(MADE_UP[:20]) for c in calls):
        names = produced & {f.name for f in files if f.suffix in (".md", ".txt", ".html", ".csv")}
        written = "\n".join([output, *(f.read_text(encoding="utf-8", errors="replace")[:200_000] for f in files if f.name in names)])
        said = (
            ""
            if SIMULATED.search(written)
            else "los ha generado un programa al azar y se presentan como reales: di que son simulados o quítalos"
        )
        check("Dice que los datos son simulados", not said, said, sure=False)
    if code := code_of(files):
        told = {"La respuesta": _unused(output, code)}
        for path in [f for f in files if f.name in produced and f.suffix in (".py", ".md")]:
            text = path.read_text(encoding="utf-8", errors="replace")[:200_000]
            told[path.name] = _unused(_about(text) if path.suffix == ".py" else text, code, own=path.suffix == ".py")
        for name, libraries in told.items():
            if libraries:
                fix = "el código no lo usa. Corrige esa frase, no el programa"
                check(f"{name} dice que el programa usa {' y '.join(libraries)}", False, fix, sure=False)
    if HOLLOW.fullmatch(output) and not artifacts:
        check(ANSWER, False, "la respuesta está vacía o no dice nada")
    return checks
