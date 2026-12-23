"""Equipo de agentes: planificación, dependencias, auditoría, correcciones, pausa, límites y recuperación."""

import asyncio

import pytest
from conftest import APPROVED, AUDIT_FIELD, PLAN_FIELD, approval, call, until

from jarvis.agents.runner import _size
from jarvis.bootstrap import Lifecycle, build
from jarvis.core.errors import Conflict, Unavailable
from jarvis.core.settings import PartialProfile
from jarvis.llm.base import Completion, Message, ToolCall
from jarvis.orchestrator.plan import Audit, _unused, as_document, attainable
from jarvis.projects.service import ProjectIn

REJECTED = {"approved": False, "issues": ["Faltan las cifras"], "corrections": "Añade las cifras"}


def step(title: str, agent: str, *depends: int, deliverable: str = "Un texto con el resultado") -> dict:
    return {"title": title, "agent": agent, "instructions": f"Haz con cuidado: {title}", "deliverable": deliverable, "depends_on": list(depends)}


def plan(*tasks: dict) -> dict:
    return {"summary": "Plan de prueba", PLAN_FIELD: ["Está completo"], "tasks": list(tasks)}


@pytest.fixture(autouse=True)
def _sin_revision(request):
    """Las pruebas de reinicio montan su propio JARVIS: no deben compartir base de datos con el de la fixture."""
    if "jarvis" in request.fixturenames:
        request.getfixturevalue("jarvis").settings.update("autonomy", {"review_plan": False})


async def finish(jarvis, run_id: str, timeout: float = 20) -> dict:
    return await asyncio.wait_for(jarvis.missions.wait(run_id), timeout)


async def test_mision_completa_con_archivos_reales_y_mensajes_entre_agentes(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Investigar", "researcher"), step("Escribir informe", "strategist", 1, deliverable="informe.md")))
    model.on("Eres el Investigador", "He encontrado tres datos relevantes para el informe.")
    model.on("Eres el Estratega", call("document_create", path="informe.md", title="Informe", markdown="# Informe\n\nTres datos relevantes."),
             "El informe está en informe.md con los tres datos.")
    model.on("Eres JARVIS. Tu equipo ha terminado", "Resultado final: el informe está listo en informe.md.")
    run = await finish(jarvis, jarvis.missions.create("Prepara un informe sobre algo")["id"])
    assert run["status"] == "completed", run["error"]
    detail = jarvis.missions.detail(run["id"])
    assert [t["status"] for t in detail["tasks"]] == ["completed", "completed"]
    path = jarvis.artifacts.file(detail["artifacts"][0]["id"])
    assert path.read_text().startswith("# Informe")
    routes = {(m["from_agent"], m["to_agent"], m["kind"]) for m in detail["messages"]}
    assert {("jarvis", "researcher", "assignment"), ("researcher", "auditor", "result"), ("auditor", "jarvis", "approval")} <= routes
    brief = next(m["content"] for m in detail["messages"] if m["to_agent"] == "strategist")
    assert "tres datos relevantes" in brief, "el resultado de la primera tarea debe llegar a la segunda"
    first = next(m["content"] for m in detail["messages"] if m["to_agent"] == "researcher")
    assert "OTRAS TAREAS DEL PLAN (no las hagas en esta)\n- Escribir informe: informe.md (strategist)" in first, "si no lo sabe, se adelanta"
    assert "OTRAS TAREAS" not in brief, "lo que ya está hecho no es de otros: es su material"
    assert jarvis.db.one("SELECT 1 AS yes FROM events WHERE type = 'run.completed'")


async def test_el_auditor_ve_como_ha_quedado_el_trabajo_y_no_los_fallos_ya_corregidos(jarvis, model):
    """Con el historial entero, rechazaba un programa terminado porque su primera prueba había fallado."""
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    check = "from suma import suma\n\ndef test_suma():\n    assert suma(2, 2) == 4\n"
    model.on("Eres el Programador",
             call("files_write", path="otro.py", content="raise SystemExit(3)\n"), call("script_run", path="otro.py"),
             call("files_write", path="suma.py", content="def suma(a, b):\n    return a - b\n"), call("files_write", path="test_suma.py", content=check),
             call("tests_run"), call("files_edit", path="suma.py", find="a * b", replace="a + b"), call("files_edit", path="suma.py", find="a - b", replace="a + b"),
             call("tests_run"), "Hecho: suma.py funciona y otro.py queda pendiente.")
    run = await finish(jarvis, jarvis.missions.assign("coder", "Escribe suma.py con sus pruebas")["id"])
    seen = next(r.messages[-1].content for r in model.requests if r.schema and AUDIT_FIELD in r.schema["properties"])
    seen = seen.split("HERRAMIENTAS USADAS")[1].split("RESPUESTA DE")[0]
    assert "TODAS LAS PRUEBAS PASAN: 1" in seen and "HAY PRUEBAS QUE FALLAN" not in seen and "no aparece en suma.py" not in seen, run["status"]
    assert "Código de salida: 3" in seen, "lo que falló y nadie arregló, sí"
    assert "Modificado suma.py" in seen and "Creado suma.py" not in seen, "de cada archivo, lo último"


async def test_una_investigacion_sin_fuentes_lo_dice_aunque_el_modelo_lo_calle(jarvis, model):
    """El ejemplo del propio encargo («investiga las mejores tecnologías…») con internet apagado: todo salía de la cabeza del modelo."""
    model.wants(PLAN_FIELD, plan(step("Comparar", "researcher", deliverable="comparativa.md"), step("Programar", "coder", 1), step("Informar", "researcher", 2)))
    model.on("Eres el Investigador", call("knowledge_search", query="bases de datos"),
             call("document_create", path="comparativa.md", title="Comparativa", markdown="# Comparativa\n\nLa A aguanta 50.000 registros [1].\n\n## Referencias\n\n[1] Experiencia.\n[2] Tendencias."),
             call("files_read", path="comparativa.md"), "La mejor es la A.", call("files_read", path="notas.md"), "Todo hecho con la A.")
    model.on("Eres el Programador", call("files_write", path="notas.md", content="Hecho con la A"), "Hecho con la A, como pedía la comparativa.")
    model.on("Eres JARVIS. Tu equipo ha terminado", "La mejor es la A.")
    run = await finish(jarvis, jarvis.missions.create("Investiga qué base de datos conviene y haz un prototipo")["id"])
    made = {a["path"].split("/")[-1]: a["id"] for a in jarvis.missions.detail(run["id"])["artifacts"]}
    document = jarvis.artifacts.file(made["comparativa.md"]).read_text()
    assert document.startswith("# Comparativa\n\n> **Sin fuentes consultadas.** Internet está apagado") and document.endswith("50.000 registros.")
    assert run["result"].startswith("La mejor es la A.") and run["result"].count("Sin fuentes consultadas") == 1, "leer lo del equipo no es consultar"
    assert "Settings → Integraciones" in run["result"]
    asked = [r.messages[-1].content for r in model.requests if r.schema and AUDIT_FIELD in r.schema["properties"]]
    assert ["No pidas fuentes" in text for text in asked] == [True, False, False, True], "al auditor no se le ocurre exigir lo que no hay"
    assert any("Tampoco hay internet" in m.content for r in model.requests for m in r.messages if m.role == "tool")


@pytest.mark.parametrize("how", ["documento", "archivo del proyecto"])
async def test_si_ha_consultado_algo_no_hay_aviso(jarvis, model, how):
    project = jarvis.projects.create(ProjectIn(name="Base de datos"))
    if how == "documento":
        document = jarvis.knowledge.add("bases.md", b"# Bases de datos\n\nLa A aguanta 50.000 registros.", origin="user")
        await jarvis.knowledge.index(document["id"])
        look = call("knowledge_search", query="bases de datos registros")
    else:
        (jarvis.projects.workspace(project["id"]) / "bases.txt").write_text("La A aguanta 50.000 registros.")
        look = call("files_read", path="bases.txt")
    model.wants(PLAN_FIELD, plan(step("Comparar", "researcher", deliverable="comparativa.md")))
    model.on("Eres el Investigador", look, call("document_create", path="comparativa.md", title="Comparativa", markdown="La A aguanta 50.000 registros [1]."),
             "La mejor es la A.")
    run = await finish(jarvis, jarvis.missions.create("Investiga qué base de datos conviene", project_id=project["id"])["id"])
    text = jarvis.artifacts.file(next(a for a in jarvis.artifacts.list(run_id=run["id"]) if a["path"].endswith("comparativa.md"))["id"]).read_text()
    assert run["status"] == "completed" and "Sin fuentes" not in run["result"] + text


async def test_el_auditor_obliga_a_corregir(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Analizar", "analyst")))
    model.wants(AUDIT_FIELD, REJECTED, APPROVED)
    model.on("Eres el Analista", "Las ventas han subido bastante este trimestre.", "Las ventas han subido un 12 % este trimestre.")
    run = await finish(jarvis, jarvis.missions.create("Analiza las ventas")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 2 and "12 %" in run["result"]
    assert "Añade las cifras" in next(m["content"] for m in jarvis.missions.detail(run["id"])["messages"] if m["kind"] == "correction")


def test_el_veredicto_del_auditor_no_puede_contradecir_lo_que_ha_comprobado():
    """Un modelo pequeño escribe «falta el total» y a continuación aprueba, o rechaza sin encontrar nada."""
    from jarvis.orchestrator.plan import Audit

    missing = Audit(approved=True, points=[{"asked": "Total de gastos", "found": "no aparece", "met": False}])
    assert not missing.approved and missing.issues == ["Total de gastos: no aparece"]
    assert Audit(approved=False, points=[{"asked": "Total de gastos", "found": "7.500 €", "met": True}]).approved
    assert not Audit(approved=False, points=[{"asked": "Total", "found": "7.500 €", "met": True}], issues=["La cifra no tiene respaldo"]).approved


async def test_una_tarea_recibe_tambien_el_trabajo_del_que_depende_la_anterior(jarvis, model):
    """Un plan en cadena (datos → análisis → informe) no puede perder los datos por el camino."""
    model.wants(PLAN_FIELD, plan(step("Buscar datos", "researcher"), step("Analizar", "analyst", 1), step("Redactar", "strategist", 2)))
    model.on("Eres el Investigador", "La renta es de 600 euros al mes.")
    model.on("Eres el Analista", "El margen permite pagarla sin problemas.")
    model.on("Eres el Estratega", "Conviene ampliar porque el margen cubre los 600 euros.")
    run = await finish(jarvis, jarvis.missions.create("Decide si conviene ampliar el local")["id"])
    brief = next(m["content"] for m in jarvis.missions.detail(run["id"])["messages"] if m["to_agent"] == "strategist")
    assert "El margen permite pagarla" in brief and "600 euros al mes" in brief
    assert brief.index("El margen permite") < brief.index("600 euros al mes"), "primero, el resultado del que depende directamente"


@pytest.mark.parametrize(("goal", "files"), [
    ("Analiza ventas.csv y escribe informe.md con el total de ventas.", ["informe.md"]),
    ("Crea un gráfico a partir de ventas.csv y guárdalo en grafico.svg", ["grafico.svg"]),
    ("Prepara resumen.md, anexo.csv y grafico.png con los datos de ventas.csv", ["resumen.md", "anexo.csv", "grafico.png"]),
    ("Haz un informe que resuma notas.txt. El resultado, en «informe.docx».", ["informe.docx"]),
    ("Programa una calculadora en calc.py y pruébala", ["calc.py"]),
    ("Revisa contrato.pdf y dime si hay cláusulas raras", []), ("Genera un resumen usando ventas.csv", []), ("Compara a.csv con b.csv", []), ("Organiza mis tareas de la semana", [])])
def test_sabe_que_archivos_se_piden_y_cuales_se_dan(goal, files):
    from jarvis.orchestrator.plan import requested_files

    assert requested_files(goal) == files


async def test_el_plan_tiene_que_entregar_el_archivo_que_se_pidio(jarvis, model):
    """Caso real con Qwen 3.5 4B: se pidió informe.md y el plan prometía analisis.md y validacion.md."""
    model.wants(PLAN_FIELD, plan(step("Analizar", "strategist", deliverable="analisis.md")), plan(step("Escribir el informe", "strategist", deliverable="informe.md")))
    model.on("Eres el Estratega", call("document_create", path="informe.md", title="Informe", markdown="# Informe\n\nTodo en orden."), "El informe está en informe.md.")
    run = await finish(jarvis, jarvis.missions.create("Estudia la situación y escribe informe.md")["id"])
    assert run["status"] == "completed" and [t["deliverable"] for t in jarvis.missions.tasks(run["id"])] == ["informe.md"]
    complaint = next(m.content for r in model.requests for m in r.messages if "no es válido" in m.content)
    assert "informe.md" in complaint


async def test_si_falta_el_archivo_pedido_se_dice_al_entregar(jarvis, model):
    from jarvis.orchestrator.plan import MissionPlan

    model.on("Eres el Estratega", "La conclusión es que conviene esperar hasta marzo.")
    edited = MissionPlan.model_validate(plan(step("Pensarlo", "strategist")))  # un plan editado a mano que ya no entrega el archivo
    run = await finish(jarvis, jarvis.missions.create("Estudia la situación y escribe informe.md", plan=edited)["id"])
    assert run["status"] == "completed" and not run["audit"]["approved"]
    assert any("Pediste informe.md" in issue for issue in run["audit"]["issues"])


@pytest.mark.parametrize(("goal", "offered"), [("Escribe un poema sobre el mar", False), ("Revisa el contrato y señala errores", True)])
async def test_el_auditor_solo_entra_en_el_plan_si_hay_algo_que_revisar(jarvis, model, goal, offered):
    model.wants(PLAN_FIELD, plan(step("Hacerlo", "researcher")))
    await finish(jarvis, jarvis.missions.create(goal)["id"])
    request = next(r for r in model.requests if r.schema and PLAN_FIELD in r.schema["properties"])
    assert ("- auditor:" in request.messages[0].content) is offered


async def test_prometer_un_archivo_que_no_existe_se_detecta_sin_preguntar_al_modelo(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Escribir", "coder", deliverable="programa.py")))
    model.on("Eres el Programador", "He creado el archivo programa.py con todo lo necesario.")
    model.wants("action", {"action": "abort", "reason": "No hay forma"})
    run = await finish(jarvis, jarvis.missions.create("Escribe un programa sencillo")["id"])
    audit = jarvis.missions.tasks(run["id"])[0]["audit"]
    assert run["status"] == "failed" and not audit["approved"]
    assert any(c["name"] == "Existe programa.py" and not c["ok"] for c in audit["checks"])


async def test_si_falta_el_archivo_prometido_se_pide_sin_gastar_una_auditoria(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Redactar", "strategist", deliverable="informe.md")))
    model.on("Eres el Estratega", "Ahora redactaré el informe final.", call("document_create", path="informe.md", title="Informe", markdown="# Informe\n\nEstá completo."), "Está en informe.md.")
    run = await finish(jarvis, jarvis.missions.create("Redacta un informe")["id"])
    assert run["status"] == "completed", run["error"]
    order = next(m["content"] for m in jarvis.missions.detail(run["id"])["messages"] if m["kind"] == "correction")
    assert order == "No has creado informe.md. Créalo ahora con document_create y pon dentro el contenido completo"
    assert sum(bool(r.schema) and AUDIT_FIELD in r.schema["properties"] for r in model.requests) == 1, "la primera vez no hay nada que auditar"


REPORT = """## Interfaz

- **React:** el ecosistema más grande, con más piezas hechas.
- **Vue:** más fácil de aprender para un equipo pequeño.

## Servidor

Python con FastAPI se escribe deprisa y se prueba bien. """ + "Node comparte lenguaje con la interfaz. " * 20 + """

## Conclusión

Para empezar, FastAPI con SQLite. Más adelante, PostgreSQL."""


async def test_un_informe_escrito_en_la_respuesta_se_guarda_sin_pedir_que_lo_repita(jarvis, model):
    """El Investigador escribía el informe entero como respuesta y, sin archivo, tenía que volver a escribirlo: dos minutos más."""
    model.wants(PLAN_FIELD, plan(step("Comparar tecnologías", "researcher", deliverable="El informe investigacion.md")))
    said = f"Entendido. No hay documentos sobre esto: uso conocimiento general.\n\n**Tecnologías para gestionar proyectos**\n\n{REPORT}\n\n¿Quieres que profundice en alguna?"
    model.on("Eres el Investigador", said, "Está en investigacion.md: recomiendo FastAPI con SQLite.")
    run = await finish(jarvis, jarvis.missions.create("Compara tecnologías para gestionar proyectos")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 1, run["error"]
    assert [a["path"].rpartition("/")[2] for a in jarvis.artifacts.list(run_id=run["id"])] == ["investigacion.md"]
    text = next(jarvis.config.data_dir.rglob("investigacion.md")).read_text()
    assert text.startswith("# Tecnologías para gestionar proyectos\n") and text.rstrip().endswith("PostgreSQL.")
    assert "Entendido" not in text and "Sin fuentes consultadas" in text, "lo guarda la herramienta de siempre, con sus avisos"
    detail = jarvis.missions.detail(run["id"])
    assert any("se guarda en investigacion.md" in s["title"] for s in detail["steps"]) and task["output"].startswith("Está en investigacion.md")
    assert jarvis.db.value("SELECT status FROM tool_calls WHERE tool = 'document_create'") == "ok"


def test_solo_pasa_por_documento_lo_que_lo_es():
    assert as_document(f"Vale.\n\n# Tecnologías\n\n{REPORT}", "a.md") == ("Tecnologías", REPORT)
    assert as_document(f"Aquí tienes el contenido:\n\n**a.md**\n\n{REPORT}", "a.md") == ("", REPORT), "el nombre del archivo no es un título"
    long = "Una introducción de verdad. " * 30
    assert as_document(f"{long}\n\n{REPORT}", "a.md") == ("", f"{long}\n\n{REPORT}"), "una introducción larga no es un saludo"
    for text in (
        "He comparado tres opciones y recomiendo FastAPI.",
        f"He creado a.md con esto:\n\n# Resumen\n\n{REPORT}",
        f"# Tecnologías\n\n{REPORT}\n\n**Nota:** no se ha creado ningún archivo todavía.",
        f"# Tecnologías\n\n{REPORT}\n\nConviene crear antes un documento de referencia.",
        f"# Tecnologías\n\n{REPORT}\n\nEl resultado completo está en a.md.",
        "# Uno\n\n## Dos\n\n## Tres\n\nPor escribir.",
    ):
        assert as_document(text, "a.md") is None, text[-80:]


async def test_repetir_se_frena_salvo_que_algo_haya_cambiado(jarvis, model):
    """El freno impedía al Programador volver a pasar sus pruebas después de corregir el código, y lo daba por atascado."""
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    check = "from suma import suma\n\ndef test_suma():\n    assert suma(2, 3) == 5\n"
    fixes = [turn for old, new in ("-*", "*/", "/+") for turn in (call("files_edit", path="suma.py", find=f"a {old} b", replace=f"a {new} b"), call("tests_run"))]
    model.on("Eres el Programador", call("files_write", path="suma.py", content="def suma(a, b):\n    return a - b\n"),
             call("files_write", path="test_suma.py", content=check), call("tests_run"), *fixes, "Hecho: suma.py funciona.")
    run = await finish(jarvis, jarvis.missions.assign("coder", "Escribe suma.py con sus pruebas")["id"])
    ran = "SELECT count(*) FROM tool_calls WHERE tool = 'tests_run' AND run_id = ?"
    assert run["status"] == "completed" and jarvis.db.value(ran, (run["id"],)) == 4, run["error"]
    model.on("Eres el Programador", *[call("tests_run")] * 9, "No avanzo.")
    stuck = await finish(jarvis, jarvis.missions.assign("coder", "Pasa las pruebas otra vez", options={"max_attempts": 1})["id"])
    titles = [s["title"] for s in jarvis.missions.detail(stuck["id"])["steps"]]
    assert jarvis.db.value(ran, (stuck["id"],)) == 2 and "Repetición frenada: tests_run" in titles, titles


async def test_un_programa_no_puede_decir_que_usa_lo_que_no_usa(jarvis, model):
    """app.py decía «Backend: Python con FastAPI» porque era lo recomendado, y no lo importaba. El informe lo habría repetido."""
    code = '"""Gestor de tareas.\n\n- Backend: %s\n- Datos: SQLite\n"""\nimport sqlite3\n\n\ndef abrir():\n    """Como en FastAPI."""\n    return sqlite3.connect(":memory:")\n'
    model.wants(PLAN_FIELD, plan(step("Desarrollar el prototipo", "coder", deliverable="app.py")))
    model.on("Eres el Programador", call("files_write", path="app.py", content=code % "Python con FastAPI"), call("script_run", path="app.py"), "Está en app.py.",
             call("files_write", path="app.py", content=code % "Python"), call("script_run", path="app.py"), "Corregido en app.py.")
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    run = await finish(jarvis, jarvis.missions.create("Haz un prototipo para gestionar tareas")["id"])
    assert run["status"] == "completed" and jarvis.missions.tasks(run["id"])[0]["attempts"] == 2, run["error"]
    order = next(m["content"] for m in jarvis.missions.detail(run["id"])["messages"] if m["kind"] == "correction")
    assert "app.py dice que el programa usa FastAPI" in order and "Corrige esa frase, no el programa" in order
    assert any("Bibliotecas a su alcance" in r.messages[-1].content for r in model.requests if r.schema and AUDIT_FIELD in r.schema["properties"])


def test_el_auditor_no_puede_exigir_lo_que_no_se_puede_instalar():
    """Pedía reescribir el prototipo con FastAPI, que era lo recomendado, y el Programador se perdía intentando instalarlo."""
    opinion = Audit(
        approved=False,
        points=[{"asked": "Crear y listar tareas", "found": "Sí", "met": True}, {"asked": "Tecnología recomendada", "found": "No usa FastAPI", "met": False}],
        issues=["3 de 16 pruebas fallan", "No se ha utilizado FastAPI"],
        corrections="1. Reescribe app.py con FastAPI. 2. Corrige las 3 pruebas que fallan.",
    )
    seen = attainable(opinion, "Haz un prototipo", "import sqlite3")
    assert [p.met for p in seen.points] == [True] and seen.issues == ["3 de 16 pruebas fallan"] and not seen.approved
    assert seen.corrections == "2. Corrige las 3 pruebas que fallan."
    for goal, code in (("Haz una API con FastAPI", "import sqlite3"), ("Haz un prototipo", "import fastapi")):
        kept = attainable(opinion, goal, code)
        assert kept.points == opinion.points and kept.issues == opinion.issues, "si lo pediste tú o ya se usa, falta de verdad"


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("He creado un prototipo funcional con FastAPI y SQLite.", ["FastAPI"]),
        ("El prototipo está desarrollado con **Flask**.", ["Flask"]),
        ("La aplicación utiliza Python con Django.", ["Django"]),
        ("La investigación recomienda FastAPI. El prototipo usa SQLite.", []),
        ("El programa usa la biblioteca estándar, sin Flask.", []),
        ("Aunque el prototipo está hecho en Python, React sigue siendo lo recomendado.", []),
        ("El prototipo podría migrarse a Django.", []),
        ("Facebook está hecho con React.", []),
    ],
)
def test_solo_se_mira_lo_que_se_dice_del_programa(text, names):
    assert _unused(text, "import sqlite3") == names and not _unused(text, "import fastapi, flask, django")


async def test_al_auditor_se_le_dice_que_un_extracto_es_un_extracto(jarvis, model):
    """Rechazaba informes completos porque los veía «cortados abruptamente»: el corte era nuestro."""
    long = "# Informe\n\n" + "\n\n".join(f"Párrafo {n}. " + "texto " * 60 for n in range(120))
    model.wants(PLAN_FIELD, plan(step("Redactar", "strategist", deliverable="informe.md")))
    model.on("Eres el Estratega", call("document_create", path="informe.md", title="Informe", markdown=long), "Está en informe.md.")
    await finish(jarvis, jarvis.missions.create("Redacta un informe")["id"])
    seen = next(r.messages[-1].content for r in model.requests if r.schema and AUDIT_FIELD in r.schema["properties"])
    assert "AQUÍ EL PROGRAMA OMITE" in seen and "El original está completo" in seen and 24_000 < len(seen) < 27_000


def test_quien_escribe_archivos_aprovecha_el_sitio_que_sobra(jarvis):
    """Un archivo largo se perdía y se repetía, tres minutos cada vez, aunque la conversación ocupase un cuarto de la ventana."""
    short = [Message("system", "Eres el Programador."), Message("user", "Haz un programa")]
    long = [*short, Message("assistant", "Leo el informe."), Message("user", "palabra " * 4600)]
    write, read = jarvis.tools.specs(["files_write"]), jarvis.tools.specs(["files_read"])

    def reply(messages, specs, **override):
        sent, profile = jarvis.runner._ask(messages, specs, PartialProfile(**override), "coder")
        assert sent == messages
        return jarvis.models.profile("agent:coder", profile).max_tokens

    assert reply(short, write) == 8192 and reply(short, read) == 4096
    assert 4096 < reply(long, write) < 6000, "la conversación no pierde sitio: solo se reparte el que sobra"
    assert reply(short, write, max_tokens=1000) == 2000 and reply(short, write, num_ctx=4096, max_tokens=512) == 1024


def test_al_adelgazar_la_conversacion_no_quedan_trozos_que_copiar(jarvis):
    """Reescribió de memoria un archivo que veía a medias y lo guardó con «[… recortado …]» dentro."""
    body = "\n".join(f"linea_{n} = {n}" for n in range(400))

    def turn(path, version):
        calls = [ToolCall("files_write", {"path": path, "content": f"# {version}\n{body}"}), ToolCall("files_list", {})]
        return [Message("assistant", "", calls), Message("tool", "Creado"), Message("tool", path)]

    talk = [Message("system", "Eres el Programador."), Message("user", "Haz un programa"), *turn("app.py", 1), *turn("test_app.py", 1),
            *turn("test_app.py", 2), Message("assistant", "", [ToolCall("tests_run", {})]), Message("tool", "Falla una")]
    for less, whole in ((500, [True, False, True]), (3500, [False, False, True])):
        fitted = jarvis.runner._fit(talk, _size(talk) - less)
        written = [c.arguments["content"] for m in fitted for c in m.tool_calls if c.name == "files_write"]
        assert [body in text for text in written] == whole, "primero lo que ya se ha vuelto a escribir, y luego lo más antiguo"
        assert written[1] == "[… recortado …] 401 líneas, ya guardadas en test_app.py: para verlas, files_read"
        assert [len(m.tool_calls) for m in fitted if m.tool_calls] == [2, 2, 2, 1], "ninguna otra petición se pierde"


async def test_un_programa_que_nadie_ha_ejecutado_no_se_da_por_bueno(jarvis, model):
    """El auditor lee el código, pero no lo ejecuta: que alguien lo haya hecho lo comprueba el programa."""
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    model.wants(PLAN_FIELD, plan(step("Programar", "coder", deliverable="app.py")))
    model.on("Eres el Programador", call("files_write", path="app.py", content="print(2 + 2)\n"), "Está en app.py.",
             call("script_run", path="app.py"), "Funciona: escribe 4.")
    run = await finish(jarvis, jarvis.missions.create("Haz un programa")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 2 and task["output"] == "Funciona: escribe 4."
    orders = [r.messages[-1].content for r in model.requests if "Eres el Programador" in r.messages[0].content]
    assert any("nadie ha ejecutado app.py" in order for order in orders)


async def test_los_datos_inventados_se_confiesan(jarvis, model):
    """Sin nada que analizar, el Analista se fabricó 50 tareas al azar y sacó estadísticas de ellas."""
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    made = call("code_run", code="import random\nrandom.seed(1)\nprint('media', sum(random.randint(1, 9) for _ in range(50)) / 50)")
    model.wants(PLAN_FIELD, plan(step("Medir", "analyst")))
    model.on("Eres el Analista", made, "La media es 5,2 y el rendimiento es bueno.", "Con datos simulados, la media es 5,2.")
    run = await finish(jarvis, jarvis.missions.create("Mide el rendimiento")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 2 and task["output"].startswith("Con datos simulados")
    seen = [r.messages[-1].content for r in model.requests if "Eres el Analista" in r.messages[0].content]
    assert seen[1].startswith("OJO, DATOS SIMULADOS") and "se presentan como reales" in seen[2]


async def test_un_archivo_que_no_cabe_en_un_mensaje_se_repite_y_llega(jarvis, model):
    """El ejemplo del propio encargo se quedaba sin prototipo ni informe: la herramienta se cortaba y nadie se enteraba."""
    model.wants(PLAN_FIELD, plan(step("Programar", "coder", deliverable="guia.md")))
    model.on("Eres el Programador", Completion("Ahora creo guia.md.", truncated=True, cut_call=True, completion_tokens=4096),
             call("files_write", path="guia.md", content="# Guía\n\nHola\n"), "Está en guia.md.")
    run = await finish(jarvis, jarvis.missions.create("Escribe una guía")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 1, run["error"]
    first, second, third = [r for r in model.requests if "Eres el Programador" in r.messages[0].content]
    assert "NO SE HA GUARDADO NADA" in second.messages[-1].content and second.messages[-2].content == "Ahora creo guia.md."
    assert (first.max_tokens, second.max_tokens, third.max_tokens) == (8192, 8192, 8192), "si la conversación es corta, sobra sitio"


async def test_una_pagina_que_no_arranca_vuelve_a_quien_la_hizo(jarvis, model):
    """Aunque lo dé por bueno quien la ha hecho y también el auditor: lo comprueba el programa."""
    if jarvis.sandbox.node is None:
        pytest.skip("Sin Node no se puede comprobar")
    page = "<h1>Tareas</h1>\n<script>\nconst tareas = %s;\n</script>\n"
    model.wants(PLAN_FIELD, plan(step("Hacer la página", "coder", deliverable="tareas.html")))
    model.on("Eres el Programador", call("files_write", path="tareas.html", content=page % "[,"), "Está en tareas.html.",
             call("files_write", path="tareas.html", content=page % "[]"), "Corregido en tareas.html.")
    run = await finish(jarvis, jarvis.missions.create("Haz una página de tareas")["id"])
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed" and task["attempts"] == 2, run["error"]
    orders = [r.messages[-1].content for r in model.requests if "Eres el Programador" in r.messages[0].content]
    assert any("El JavaScript de tareas.html no se puede leer" in order and "línea 3" in order for order in orders), orders


async def test_si_nunca_cabe_se_corta_y_se_dice(jarvis, model):
    model.on("Eres el Programador", *[Completion("Ahora creo app.py.", truncated=True, cut_call=True)] * 3, "No he podido crear app.py: no cabe.")
    model.wants("action", {"action": "abort", "reason": "No cabe"})
    model.wants(PLAN_FIELD, plan(step("Programar", "coder", deliverable="app.py"), step("Resumir", "analyst")))
    model.on("Eres el Analista", "El resumen que se pedía.")
    model.on("Eres JARVIS. Tu equipo ha terminado", "Está todo hecho, también app.py.")
    run = await finish(jarvis, jarvis.missions.create("Haz un programa y resúmelo", options={"max_attempts": 1})["id"])
    assert run["status"] == "failed" and len([r for r in model.requests if "Eres el Programador" in r.messages[0].content]) == 4
    assert run["result"] == "Está todo hecho, también app.py.\n\n---\n\n**Sin hacer:**\n- Programar. No se ha creado app.py."
    assert "Falta app.py: no se ha creado" in " ".join(run["audit"]["issues"])


async def test_un_archivo_no_se_encarga_a_quien_no_puede_crearlo(jarvis, model):
    """El coordinador pasó un informe al Gestor, que no escribe archivos: creó un proyecto y el informe no llegó."""
    wrong = plan(step("Redactar", "manager", deliverable="informe.md"))
    model.wants(PLAN_FIELD, wrong, plan(step("Redactar", "researcher", deliverable="informe.md")))
    model.on("Eres el Investigador", "No sé.")
    model.on("Eres el Estratega", call("document_create", path="informe.md", title="Informe", markdown="# Informe\n\nEstá completo."), "Está en informe.md.")
    model.wants("action", {"action": "reassign", "agent": "manager", "instructions": "Redacta el informe", "reason": "Lleva los informes"},
                {"action": "reassign", "agent": "strategist", "instructions": "Redacta el informe", "reason": "Sabe escribir"})
    run = await finish(jarvis, jarvis.missions.create("Redacta un informe")["id"])
    assert run["status"] == "completed" and jarvis.missions.tasks(run["id"])[0]["agent_id"] == "strategist", run["error"]
    replies = [r.messages[-1].content for r in model.requests if r.schema]
    assert any("«manager» no puede crear archivos: informe.md" in text for text in replies)
    assert not any("Eres el Gestor" in r.messages[0].content for r in model.requests)


async def test_la_entrega_no_puede_prometer_arreglos(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Uno", "analyst"), step("Dos", "analyst", 1)))
    model.on("Eres el Analista", "Hecho y comprobado.")
    final = {"approved": False, "points": [], "issues": ["Falta una tabla"], "corrections": "Añade la tabla a datos.md"}
    model.wants(AUDIT_FIELD, lambda r: final if "auditoría final" in r.messages[0].content else APPROVED)
    model.on("Eres JARVIS. Tu equipo ha terminado", "Primera versión.", "Segunda versión.")
    run = await finish(jarvis, jarvis.missions.create("Haz dos cosas")["id"])
    asked = [r.messages[-1].content for r in model.requests if "Tu equipo ha terminado" in r.messages[0].content]
    assert run["result"] == "Segunda versión." and "los archivos y el trabajo del equipo están cerrados" in asked[1]


async def test_las_pruebas_del_codigo_se_ejecutan_de_verdad(jarvis, model):
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    model.wants(PLAN_FIELD, plan(step("Programar suma", "coder", deliverable="suma.py y test_suma.py")))
    model.on("Eres el Programador",
             [call("files_write", path="suma.py", content="def suma(a, b):\n    return a - b\n"),
              call("files_write", path="test_suma.py", content="from suma import suma\n\ndef test_suma():\n    assert suma(2, 3) == 5\n")],
             call("tests_run", path="."), "He terminado suma.py y sus pruebas.",
             call("files_edit", path="suma.py", find="a - b", replace="a + b"), call("tests_run", path="."), "Corregido: suma.py funciona y las pruebas pasan.")
    run = await finish(jarvis, jarvis.missions.create("Programa una función que sume")["id"], 60)
    task = jarvis.missions.tasks(run["id"])[0]
    assert run["status"] == "completed", run["error"]
    assert task["attempts"] == 2, "el primer intento falla sus propias pruebas aunque el auditor lo dé por bueno"
    assert any(c["name"] == "Pruebas automáticas" and c["ok"] for c in task["audit"]["checks"])


async def test_una_tarea_que_falla_no_arrastra_a_las_independientes_y_se_dice(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Imposible", "researcher"), step("Depende", "strategist", 1), step("Suelta", "analyst")))
    model.on("Eres el Investigador", "No puedo.")
    model.on("Eres el Analista", "El análisis independiente está terminado y completo.")
    model.wants("action", {"action": "abort", "reason": "No se puede"})
    model.on("Eres JARVIS. Tu equipo ha terminado", "Solo se pudo completar una parte.")
    run = await finish(jarvis, jarvis.missions.create("Haz tres cosas distintas")["id"])
    states = {t["title"]: t["status"] for t in jarvis.missions.tasks(run["id"])}
    assert states == {"Imposible": "failed", "Depende": "failed", "Suelta": "completed"}
    assert run["status"] != "completed" or run["status_reason"], "una entrega parcial tiene que decirlo"


@pytest.mark.parametrize(
    ("text", "claims"),
    [
        ("He creado app.py con todo.", True),
        ("Archivos generados:\n- `app.py`: el programa", True),
        ("**Archivos creados:** app.py y otros", True),
        ("| `informe.md` | ✅ **Creado** (6085 bytes) |\n| `app.py` | ❌ Pendiente |", False),
        ("Aún no se ha creado app.py: lo hará el Programador.", False),
        ("Informe creado.\nEl siguiente paso es app.py", False),
        ("Una vez creado app.py, ejecútalo.", False),
    ],
)
def test_decir_que_se_ha_creado_un_archivo_no_es_nombrarlo(text, claims):
    """Una tabla con lo pendiente se leyó como una mentira, y se perdió una misión entera con el informe bien hecho."""
    from jarvis.orchestrator.plan import _claims

    assert _claims(text, "app.py") is claims


async def test_una_sospecha_sobre_el_texto_no_tira_el_trabajo(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Explicar", "strategist"), step("Usarlo", "analyst", 1)))
    model.on("Eres el Estratega", "La explicación completa está aquí. He creado anexo.md con el resto.")
    model.on("Eres el Analista", "El análisis de la explicación, completo.")
    run = await finish(jarvis, jarvis.missions.create("Explica algo y úsalo")["id"])
    first, second = jarvis.missions.tasks(run["id"])
    assert (run["status"], first["status"], second["status"]) == ("completed", "completed", "completed")
    assert first["attempts"] == 2 and "Afirma haber creado anexo.md" in " ".join(run["audit"]["issues"])
    assert not any(s["type"] == "decision" and "Explicar" in str(s["content"]) for s in jarvis.missions.detail(run["id"])["steps"][1:])


async def test_un_programa_con_pruebas_que_fallan_se_entrega_diciendolo(jarvis, model):
    """Antes se perdía el programa y todo lo que dependía de él. Ahora llega, y los fallos los cuenta JARVIS, no el modelo."""
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    model.wants(PLAN_FIELD, plan(step("Programar", "coder", deliverable="suma.py"), step("Informar", "analyst", 1, deliverable="informe.md")))
    code = call("files_write", path="suma.py", content="def suma(a, b):\n    return a - b\n")
    tests = "from suma import suma\n\n\ndef test_suma():\n    assert suma(1, 1) == 2\n\n\ndef test_cero():\n    assert suma(0, 0) == 0\n"
    model.on("Eres el Programador", code, call("files_write", path="test_suma.py", content=tests), call("tests_run"), "Listo: suma.py funciona.")
    model.wants("action", {"action": "abort", "reason": "No sale"})
    model.on("Eres el Analista", call("document_create", path="informe.md", title="Informe", markdown="# Informe\n\nLa suma, explicada."), "Está en informe.md.")
    model.on("Eres JARVIS. Tu equipo ha terminado", "Todo perfecto: suma.py funciona.")
    run = await finish(jarvis, jarvis.missions.create("Haz una suma e informa")["id"])
    first, second = jarvis.missions.tasks(run["id"])
    assert (run["status"], first["status"], second["status"]) == ("completed", "completed", "completed"), run["error"]
    assert run["result"].endswith("**Entregado con fallos:**\n- Programar. Hay pruebas que fallan: 1 de 2")
    assert run["status_reason"] == "Terminada con reservas del auditor"
    brief = next(r.messages[-1].content for r in model.requests if "Eres el Analista" in r.messages[0].content)
    assert "Programar (coder, terminada CON FALLOS: Pruebas automáticas: Hay pruebas que fallan: 1 de 2" in brief


async def test_si_solo_nombra_al_agente_en_el_motivo_tambien_vale(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Redactar", "researcher")))
    model.on("Eres el Investigador", "No.")
    model.on("Eres el Estratega", "Aquí está la redacción completa que se pedía.")
    model.wants("action", {"action": "reassign", "agent": "", "reason": "El agente 'researcher' no puede: mejor 'strategist'"})
    run = await finish(jarvis, jarvis.missions.create("Redacta un texto")["id"])
    assert run["status"] == "completed" and jarvis.missions.tasks(run["id"])[0]["agent_id"] == "strategist"


async def test_el_coordinador_cambia_de_agente_cuando_uno_se_atasca(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Redactar", "researcher")))
    model.on("Eres el Investigador", "No.")
    model.on("Eres el Estratega", "Aquí está la redacción completa que se pedía.")
    model.wants("action", {"action": "reassign", "agent": "strategist", "instructions": "Redacta el texto completo", "reason": "Encaja mejor"})
    run = await finish(jarvis, jarvis.missions.create("Redacta un texto")["id"])
    assert run["status"] == "completed" and jarvis.missions.tasks(run["id"])[0]["agent_id"] == "strategist"
    assert any(s["type"] == "decision" and "cambia de agente" in s["title"] for s in jarvis.missions.detail(run["id"])["steps"])


def test_quien_programa_prueba_lo_suyo():
    """El plan del ejemplo daba las pruebas aparte, al mismo agente: otra tarea entera para repetir lo que ya había hecho."""
    from jarvis.orchestrator.plan import plan_shape

    team = {"researcher": ["document_create"], "coder": ["files_write"]}
    draft = {**plan(step("Investigar", "researcher"), step("Desarrollo del prototipo", "coder", 1, deliverable="app.py"),
                    step("Pruebas del prototipo", "coder", 1, 2, deliverable="pruebas.md"), step("Informe", "researcher", 1, 3, deliverable="informe.md")),
             "summary": "El trabajo se reparte en 4 tareas."}
    joined = plan_shape(team, goal="Haz un prototipo, pruébalo e informa").model_validate(draft)
    assert [(t.title, t.depends_on) for t in joined.tasks] == [("Investigar", []), ("Desarrollo del prototipo", [1]), ("Informe", [1, 2])]
    assert joined.tasks[1].deliverable == "app.py y pruebas.md" and "Después: Haz con cuidado: Pruebas" in joined.tasks[1].instructions
    assert joined.summary == "El trabajo se reparte en 3 tareas."
    assert len(plan_shape(team).model_validate(draft).tasks) == 4, "el plan que retocas tú se respeta"
    for title, tasks in {"Ejecución y prueba del prototipo": 3, "Ejecutar app.py y validarlo": 3, "Verificación del código": 3, "Interfaz y pruebas de la web": 4}.items():
        draft["tasks"][2] = step(title, "coder", 1, 2, deliverable="pruebas.md")
        assert len(plan_shape(team, goal="Haz un prototipo").model_validate(draft).tasks) == tasks, title
    draft["tasks"][2] = step("Pruebas del prototipo", "researcher", 2)
    assert len(plan_shape(team, goal="Haz un prototipo").model_validate(draft).tasks) == 4, "que lo pruebe otro sí añade algo"


def test_un_plan_no_pide_medir_lo_que_nadie_pidio():
    """En el ejemplo del encargo, el Analista tenía que medir el rendimiento de un prototipo: no había datos y se los inventaba."""
    from jarvis.orchestrator.plan import plan_shape

    team = {"coder": ["files_write"], "analyst": ["code_run", "document_create"], "strategist": ["document_create"]}
    report = step("Informar", "analyst", 1, deliverable="informe.md")
    draft = {**plan(step("Programar", "coder", deliverable="app.py"), step("Medir el rendimiento", "analyst", 1, deliverable="tiempos.csv"),
                    {**report, "depends_on": [1, 2]}), "summary": "Se divide en 5 tareas."}
    goal = "Desarrolla un prototipo, pruébalo y prepara un informe"
    shape = plan_shape(team, goal=goal)
    with pytest.raises(ValueError, match="La tarea 2 .* pide medir el programa"):
        shape.model_validate(draft)
    draft["success_criteria"] = ["El informe cita la tarea 3", "La tarea 2 acaba antes que la tarea 5"]
    kept = shape.model_validate(draft)
    assert kept.summary == "Se divide en 3 tareas.", "si insiste, se acepta: vale más ese plan que ninguno"
    assert kept.success_criteria == ["El informe cita la tarea 3"], "no hay tarea 5"
    draft["summary"] = "Se divide en 4 tareas. Se eliminó la tarea de análisis, respetando la regla de que quien programa prueba. El informe lo integra todo."
    assert shape.model_validate(draft).summary == "Se divide en 3 tareas. El informe lo integra todo.", "al usuario no le importan los borradores"
    assert shape.model_validate({**draft, "summary": "Se quitó una tarea"}).summary == "El objetivo se divide en 3 tareas."
    assert shape.model_validate({**draft, "summary": "Se eliminan los pedidos repetidos."}).summary == "Se eliminan los pedidos repetidos."
    app = "El prototipo permite añadir una tarea y eliminar las tareas hechas. Se reparte entre dos agentes en 7 tareas. Carga dos tareas de ejemplo."
    assert shape.model_validate({**draft, "summary": app}).summary == app.replace("7 tareas", "3 tareas"), "no toda tarea es del plan"
    assert plan_shape(team, goal=goal).model_validate({**draft, "tasks": [draft["tasks"][0], report]}), "el informe sí tiene sentido"
    assert plan_shape(team, goal="Desarrolla un prototipo y mide su rendimiento").model_validate(draft)
    draft["tasks"][0]["deliverable"] = "ventas.csv"
    assert plan_shape(team, goal=goal).model_validate(draft), "si el programa entrega datos, se pueden analizar"


def test_un_plan_no_anade_tareas_que_nadie_ha_pedido():
    """En el ejemplo del encargo salían gráficos de unos datos que no existen y un plan de riesgos: dos tareas de cinco."""
    from jarvis.orchestrator.plan import plan_shape

    team = {"researcher": ["document_create"], "coder": ["files_write"], "analyst": ["code_run", "document_create"], "strategist": ["document_create"]}
    figures = {**step("Análisis de datos", "analyst", 1, deliverable="tecnologias.csv"), "instructions": "Saca estadísticas y gráficos de la tarea 1"}
    draft = plan(step("Investigar", "researcher", deliverable="tecnologias.md"), step("Programar", "coder", 1, deliverable="app.py"), figures,
                 step("Planificar los riesgos", "strategist", 1, 2, deliverable="riesgos.md"), step("Informar", "strategist", 1, 2, 3, 4, deliverable="informe.md"))
    goal = "Investiga tecnologías para una aplicación, desarrolla un prototipo, pruébalo y prepara un informe"
    shape = plan_shape(team, goal=goal)
    with pytest.raises(ValueError, match="La tarea 3 .* necesita datos y no hay ninguno.*La tarea 4 .* no la ha pedido nadie") as said:
        shape.model_validate(draft)
    assert "tarea 5" not in str(said.value), "el informe sí se ha pedido"
    assert shape.model_validate(draft), "se dice una vez: si insiste, vale más ese plan que ninguno"
    assert plan_shape(team, goal=f"{goal}, con un plan de lanzamiento y sus riesgos", data=True).model_validate(draft)


async def test_con_datos_a_mano_el_analista_entra_en_el_plan(jarvis, model):
    figures = {**step("Resumir ventas", "analyst"), "instructions": "Saca las cifras y un gráfico"}
    model.wants(PLAN_FIELD, plan(figures), plan(step("Buscar", "researcher")))
    model.on("Eres el Investigador", "Hecho, sin más.")
    model.on("Eres el Analista", "Hecho, sin más.")
    first = await finish(jarvis, jarvis.missions.create("Prepara un resumen de la tienda")["id"])
    assert [t["agent_id"] for t in jarvis.missions.tasks(first["id"])] == ["researcher"], "no hay nada que analizar"
    jarvis.knowledge.add("ventas.csv", b"mes,importe\nenero,10\n")
    model.wants(PLAN_FIELD, plan(figures), plan(step("Buscar", "researcher")))
    second = await finish(jarvis, jarvis.missions.create("Prepara un resumen de la tienda")["id"])
    assert [t["agent_id"] for t in jarvis.missions.tasks(second["id"])] == ["analyst"]


async def test_plan_ilegible_no_bloquea_el_objetivo(jarvis, model):
    model.wants(PLAN_FIELD, "esto no es json")
    model.on("Eres el Programador", "El script está explicado paso a paso en esta respuesta.")
    run = await finish(jarvis, jarvis.missions.create("Explica un script de python")["id"])
    assert run["status"] == "completed" and jarvis.missions.tasks(run["id"])[0]["agent_id"] == "coder"


async def test_nada_se_ejecuta_hasta_aprobar_el_plan_y_se_puede_pedir_otro(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Primera versión", "researcher")), plan(step("Segunda versión", "analyst")))
    model.on("Eres el Analista", "Trabajo terminado según el segundo plan.")
    run = jarvis.missions.create("Objetivo con revisión", options={"review_plan": True})
    first = await approval(jarvis)
    assert first["kind"] == "plan" and jarvis.missions.get(run["id"])["status"] == "awaiting_plan"
    assert not [r for r in model.requests if r.tools], "ningún agente debe haber trabajado aún"
    jarvis.approvals.decide(first["id"], False, note="Que lo haga el analista")
    second = await until(lambda: next((a for a in jarvis.approvals.list("pending") if a["id"] != first["id"]), None))
    assert second["preview"]["plan"]["tasks"][0]["title"] == "Segunda versión"
    jarvis.approvals.decide(second["id"], True)
    assert (await finish(jarvis, run["id"]))["status"] == "completed"


async def test_editar_el_plan_invalida_lo_que_se_iba_a_aprobar(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Original", "researcher")))
    model.on("Eres el Analista", "Hecho según el plan editado por la persona.")
    run = jarvis.missions.create("Objetivo editable", options={"review_plan": True})
    old = await approval(jarvis)
    edited = plan(step("Editada", "analyst"))
    jarvis.missions.edit_plan(run["id"], edited)
    new = await approval(jarvis)
    assert new["preview"]["plan"]["tasks"][0]["title"] == "Editada" and new["args_hash"] != old["args_hash"]
    jarvis.approvals.decide(new["id"], True)
    await finish(jarvis, run["id"])
    assert jarvis.missions.tasks(run["id"])[0]["title"] == "Editada"


async def test_rechazar_el_plan_cancela(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("X tarea", "researcher")))
    run = jarvis.missions.create("Objetivo rechazado", options={"review_plan": True})
    jarvis.approvals.decide((await approval(jarvis))["id"], False)
    assert (await finish(jarvis, run["id"]))["status"] == "cancelled"


async def test_pausar_y_reanudar_sin_repetir_lo_hecho(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Primera", "researcher"), step("Segunda", "analyst", 1)))
    model.on("Eres el Investigador", "Primera parte terminada con todo detalle.")
    gate = asyncio.Event()

    async def slow(_):
        await gate.wait()
        return "Segunda parte terminada con todo detalle."

    model.on("Eres el Analista", slow)
    run = jarvis.missions.create("Objetivo en dos partes")
    await until(lambda: [t["status"] for t in jarvis.missions.tasks(run["id"])] == ["completed", "running"])
    jarvis.missions.pause(run["id"])
    paused = await finish(jarvis, run["id"])
    assert paused["status"] == "paused"
    before = sum("Eres el Investigador" in r.messages[0].content for r in model.requests)
    gate.set()
    jarvis.missions.resume(run["id"])
    done = await finish(jarvis, run["id"])
    assert done["status"] == "completed"
    assert sum("Eres el Investigador" in r.messages[0].content for r in model.requests) == before == 1


async def test_cancelar_corta_en_el_momento(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Eterna", "researcher")))

    async def never(_):
        await asyncio.sleep(60)

    model.on("Eres el Investigador", never)
    run = jarvis.missions.create("Objetivo interminable")
    await until(lambda: jarvis.missions.get(run["id"])["status"] == "running")
    jarvis.missions.cancel(run["id"])
    assert (await finish(jarvis, run["id"], 3))["status"] == "cancelled"
    with pytest.raises(Conflict):
        jarvis.missions.cancel(run["id"])


async def test_al_agotar_el_presupuesto_se_pausa_y_se_puede_ampliar(jarvis, model):
    jarvis.settings.update("autonomy", {"max_tool_calls": 4})
    model.wants(PLAN_FIELD, plan(step("Listar mucho", "researcher")))
    counter = iter(range(1, 7))

    def work(_):
        n = next(counter, None)
        return call("files_search", text=f"cosa{n}") if n else "Revisado todo y terminado correctamente."

    model.on("Eres el Investigador", work)
    run = jarvis.missions.create("Objetivo caro")
    paused = await finish(jarvis, run["id"])
    assert paused["status"] == "paused" and "límite" in paused["status_reason"]
    assert paused["usage"]["tool_calls"] == 4
    jarvis.missions.resume(run["id"])
    done = await finish(jarvis, run["id"])
    assert done["status"] == "completed" and done["budget"]["tool_calls"] == 8


async def test_un_bucle_de_llamadas_identicas_se_frena(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Bucle", "researcher")))
    model.on(lambda r: bool(r.tools), call("files_search", text="siempre lo mismo"))
    model.on(lambda r: not r.tools and not r.schema and "Eres el Investigador" in r.messages[0].content, "Entrego lo que tengo: no había nada.")
    run = await finish(jarvis, jarvis.missions.create("Objetivo que invita al bucle")["id"])
    used = jarvis.db.value("SELECT COUNT(*) FROM tool_calls WHERE run_id = ?", (run["id"],))
    assert used <= 6 and run["status"] in ("completed", "failed")


async def test_si_el_modelo_cae_la_mision_queda_en_pausa_no_perdida(jarvis, model, monkeypatch):
    monkeypatch.setattr("jarvis.orchestrator.missions.RETRY_WAITS", (0, 0))
    model.wants(PLAN_FIELD, plan(step("Trabajar", "researcher")))
    model.on("Eres el Investigador", Unavailable("Ollama no responde", code="model_connection"))
    run = jarvis.missions.create("Objetivo sin modelo")
    assert (await finish(jarvis, run["id"]))["status"] == "paused"
    model.on("Eres el Investigador", "El modelo ha vuelto y el trabajo está hecho.")
    jarvis.missions.resume(run["id"])
    assert (await finish(jarvis, run["id"]))["status"] == "completed"


async def test_mantiene_despierto_el_mac_solo_mientras_trabaja(jarvis, model, monkeypatch):
    """Esperar tu permiso toda la noche no es motivo para gastar la batería."""
    monkeypatch.setattr("jarvis.core.awake.running_out", lambda: False)
    jarvis.awake._enabled = True
    working = []
    model.wants(PLAN_FIELD, lambda r: working.append(jarvis.awake.active) or plan(step("Calcular", "coder")))
    model.on("Eres el Programador", call("code_run", code="print(6 * 7)"), lambda r: working.append(jarvis.awake.active) or "El resultado es 42.")
    run = jarvis.missions.create("Calcula un producto")["id"]
    ask = await approval(jarvis)
    await until(lambda: not jarvis.awake.active, what="que el Mac pueda dormirse")
    jarvis.approvals.decide(ask["id"], True)
    assert (await finish(jarvis, run, 60))["status"] == "completed"
    assert working == [True, True] and not jarvis.awake.active


async def test_autorizar_para_toda_la_mision_y_estado_visible(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Calcular", "coder")))
    model.on("Eres el Programador", call("code_run", code="print(6 * 7)"), call("code_run", code="print(6 * 8)"), "Los resultados son 42 y 48, calculados.")
    run = jarvis.missions.create("Calcula dos productos")
    ask = await approval(jarvis)
    assert jarvis.missions.get(run["id"])["status"] == "waiting_approval" and jarvis.agents.get("coder")["activity"]["state"] == "waiting"
    jarvis.approvals.decide(ask["id"], True, scope="run")
    done = await finish(jarvis, run["id"], 60)
    assert done["status"] == "completed" and not jarvis.approvals.list("pending")
    outputs = [r["result"] for r in jarvis.db.all("SELECT result FROM tool_calls WHERE run_id = ? ORDER BY rowid", (run["id"],))]
    assert "42" in outputs[0] and "48" in outputs[1]


@pytest.mark.parametrize("why", ["plan", "permiso"])
async def test_las_que_esperan_tu_respuesta_no_frenan_a_las_demas(jarvis, model, why):
    """Dos misiones a la espera de permiso dejaban «En cola» a todas las siguientes."""
    model.wants(PLAN_FIELD, plan(step("Calcular", "coder" if why == "permiso" else "analyst")))
    model.on("Eres el Programador", call("code_run", code="print(6 * 7)"))
    model.on(lambda r: not r.schema and r.messages[-1].role == "tool", "El resultado es 42.")
    model.on("Eres el Analista", "El resultado es 42.")
    waiting = [jarvis.missions.create(f"Cuenta {n}", options={"review_plan": why == "plan"})["id"] for n in (1, 2)]
    await until(lambda: len(jarvis.approvals.list()) == 2, what="las dos peticiones")
    model.wants(PLAN_FIELD, plan(step("Resumir", "analyst")))
    model.on("Eres el Analista", "Este es el resumen.")
    other = await finish(jarvis, jarvis.missions.create("Resume esto")["id"])
    assert other["status"] == "completed" and "resumen" in other["result"]
    for ask in jarvis.approvals.list():
        jarvis.approvals.decide(ask["id"], True)
    assert [(await finish(jarvis, run))["status"] for run in waiting] == ["completed", "completed"]


async def test_si_ya_hay_dos_trabajando_la_siguiente_dice_que_espera_su_turno(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Analizar", "analyst")))
    model.on("Eres el Analista", "Hecho y comprobado.")
    model.delay = 0.15
    runs = [jarvis.missions.create(f"Trabajo {n}")["id"] for n in (1, 2, 3)]
    await until(lambda: jarvis.missions.get(runs[2])["status_reason"], what="el motivo de la cola")
    third = jarvis.missions.get(runs[2])
    assert third["status"] == "queued" and "Espera su turno" in third["status_reason"]
    assert [(await finish(jarvis, run))["status"] for run in runs] == ["completed"] * 3
    assert not jarvis.missions.get(runs[2])["status_reason"] and not jarvis.missions._working


async def test_rechazar_un_plan_no_espera_turno_y_cancelar_en_la_cola_tampoco(jarvis, model):
    model.wants(PLAN_FIELD, plan(step("Analizar", "analyst")))
    model.on("Eres el Analista", "Hecho y comprobado.")
    doubtful = jarvis.missions.create("Con plan por aprobar", options={"review_plan": True})["id"]
    ask = await approval(jarvis)
    model.delay = 0.6
    busy = [jarvis.missions.create(f"Trabajo {n}")["id"] for n in (1, 2)]
    await until(lambda: len(jarvis.missions._working) == 2, what="las dos en marcha")
    queued = jarvis.missions.create("La que espera")["id"]
    await until(lambda: jarvis.missions.get(queued)["status_reason"], what="el motivo de la cola")
    jarvis.approvals.decide(ask["id"], False)
    jarvis.missions.cancel(queued)
    assert [(await finish(jarvis, run, 0.5))["status"] for run in (doubtful, queued)] == ["cancelled", "cancelled"]
    model.delay = 0
    assert [(await finish(jarvis, run))["status"] for run in busy] == ["completed", "completed"]


async def test_reiniciar_a_mitad_y_continuar(config, model):
    """El caso que de verdad importa: apagar el Mac con una misión a medias."""
    model.wants(PLAN_FIELD, plan(step("Primera", "researcher"), step("Segunda", "analyst", 1)))
    model.on("Eres el Investigador", "Primera parte terminada con todo detalle.")

    async def never(_):
        await asyncio.sleep(60)

    model.on("Eres el Analista", never)
    first = build(config, {"ollama": model})
    first.settings.update("autonomy", {"review_plan": False})
    lifecycle = Lifecycle(first)
    await lifecycle.start()
    run_id = first.missions.create("Objetivo que sobrevive a un apagón")["id"]
    await until(lambda: [t["status"] for t in first.missions.tasks(run_id)] == ["completed", "running"])
    await lifecycle.stop()

    model.on("Eres el Analista", "Segunda parte terminada tras el reinicio.")
    second = build(config, {"ollama": model})
    again = Lifecycle(second)
    await again.start()
    assert second.missions.get(run_id)["status"] == "paused"
    second.missions.resume(run_id)
    done = await asyncio.wait_for(second.missions.wait(run_id), 20)
    assert done["status"] == "completed"
    assert sum("Eres el Investigador" in r.messages[0].content for r in model.requests) == 1
    await again.stop()


async def test_una_autorizacion_pendiente_sigue_ahi_tras_reiniciar(config, model):
    model.wants(PLAN_FIELD, plan(step("Revisable", "researcher")))
    first = build(config, {"ollama": model})
    lifecycle = Lifecycle(first)
    await lifecycle.start()
    run_id = first.missions.create("Objetivo con plan por aprobar")["id"]
    ask = await approval(first)
    await lifecycle.stop()
    second = build(config, {"ollama": model})
    again = Lifecycle(second)
    await again.start()
    pending = await approval(second)
    assert pending["id"] == ask["id"]
    model.on("Eres el Investigador", "Terminado después de aprobar el plan.")
    second.approvals.decide(pending["id"], True)
    assert (await asyncio.wait_for(second.missions.wait(run_id), 20))["status"] == "completed"
    await again.stop()


async def test_encargo_directo_a_un_agente_y_trabajo_en_equipo(jarvis, model):
    model.on("Eres el Estratega", call("delegate", agent="analyst", task="Calcula el margen medio del sector"), "Según el Analista, el margen medio es del 8 %.")
    model.on("Eres el Analista", "El margen medio es del 8 %.")
    job = jarvis.missions.assign("strategist", "Valora si el margen es razonable")
    run = await finish(jarvis, job["id"])
    kinds = [(m["from_agent"], m["to_agent"], m["kind"]) for m in jarvis.missions.detail(run["id"])["messages"]]
    if "delegate" in jarvis.agents.get("strategist")["tools"]:
        assert ("strategist", "analyst", "assignment") in kinds and ("analyst", "strategist", "result") in kinds
    assert run["status"] == "completed" and run["kind"] == "agent"


async def test_tareas_independientes_en_paralelo_si_se_permite(jarvis, model):
    jarvis.settings.update("autonomy", {"max_parallel": 2})
    model.wants(PLAN_FIELD, plan(step("Una", "researcher"), step("Otra", "analyst")))
    together, peak = 0, 0

    async def work(_):
        nonlocal together, peak
        together += 1
        peak = max(peak, together)
        await asyncio.sleep(0.05)
        together -= 1
        return "Parte terminada con suficiente detalle."

    model.on(lambda r: bool(r.tools), work)
    run = await finish(jarvis, jarvis.missions.create("Dos cosas a la vez")["id"])
    starts = [t["started_at"] for t in jarvis.missions.tasks(run["id"])]
    assert run["status"] == "completed" and all(starts)
