"""Automatizaciones: disparadores, condiciones, ramas, reintentos, permisos, bucles y continuidad."""

import asyncio
import time
from datetime import timedelta

import pytest
from conftest import approval, until

from jarvis.automations.engine import AutomationIn
from jarvis.automations.graph import compare, render
from jarvis.automations.library import LIBRARY
from jarvis.bootstrap import Lifecycle, build
from jarvis.core.errors import Conflict, Invalid
from jarvis.core.util import iso, local_now
from jarvis.projects.service import ProjectIn


def flow(*steps, edges=None) -> dict:
    nodes = [{"id": f"n{i}", "type": kind, "config": config} for i, (kind, config) in enumerate(steps, 1)]
    links = edges or [(f"n{i}", f"n{i + 1}", "") for i in range(1, len(steps))]
    return {"nodes": nodes, "edges": [{"source": a, "target": b, "branch": c} for a, b, c in links]}


def add(jarvis, graph: dict, name="Prueba", *, enable=True, authorize=None, **extra) -> str:
    created = jarvis.automations.create(AutomationIn(name=name, graph=graph, **extra))
    if enable:
        jarvis.automations.enable(created["id"], authorize)
    return created["id"]


async def last_run(jarvis, automation: str, count: int = 1, timeout: float = 20) -> dict:
    await until(lambda: len(jarvis.automations.runs(automation)) >= count, timeout, "que arrancara la automatización")
    return await asyncio.wait_for(jarvis.automations.wait(jarvis.automations.runs(automation)[0]["id"]), timeout)


def notices(jarvis) -> list[str]:
    return [r["title"] for r in jarvis.db.all("SELECT title FROM notifications ORDER BY rowid")]


async def test_al_añadir_un_documento_un_agente_lo_analiza_y_avisa(jarvis, model):
    automation = jarvis.automations.create_from_library("analyze-document")
    jarvis.automations.enable(automation["id"])
    model.on("Eres el Investigador", "Trata de una caldera. Hay que revisarla en mayo.")
    document = jarvis.knowledge.add("caldera.txt", b"Revisar la caldera en mayo")
    await jarvis.knowledge.index(document["id"])
    run = await last_run(jarvis, automation["id"])
    assert run["status"] == "completed", run["error"]
    assert "Documento analizado: caldera" in " ".join(notices(jarvis))
    asked = next(r for r in model.requests if "Eres el Investigador" in r.messages[0].content)
    assert document["id"] in asked.messages[-1].content
    await jarvis.knowledge.reindex(document["id"]) if asyncio.iscoroutinefunction(jarvis.knowledge.reindex) else jarvis.knowledge.reindex(document["id"])
    await jarvis.knowledge.index(document["id"])
    await asyncio.sleep(0.05)
    assert len(jarvis.automations.runs(automation["id"])) == 1, "reindexar no es añadir"


async def test_horario_se_dispara_una_vez_a_su_hora(jarvis):
    automation = add(jarvis, flow(("trigger.schedule", {"cron": "*/5 * * * *"}), ("action.notify", {"title": "Toca"})))
    assert jarvis.automations.tick() == 0
    key = next(iter(jarvis.automations._next))
    jarvis.automations._next[key] = local_now() - timedelta(seconds=3)
    assert jarvis.automations.tick() == 1 and jarvis.automations.tick() == 0
    assert (await last_run(jarvis, automation))["status"] == "completed" and notices(jarvis) == ["Toca"]
    assert jarvis.automations.get(automation)["next_run_at"] > iso(local_now())


async def test_una_cita_muy_pasada_no_se_ejecuta_a_destiempo(jarvis):
    steps = ("trigger.schedule", {"cron": "0 9 * * *"}), ("action.agent", {"agent_id": "manager", "task": "Resume mi mañana"})
    automation = add(jarvis, flow(*steps))
    jarvis.automations._next[next(iter(jarvis.automations._next))] = local_now() - timedelta(hours=7)
    assert jarvis.automations.tick() == 0 and not jarvis.automations.runs(automation)
    assert jarvis.db.one("SELECT 1 AS yes FROM events WHERE type = 'automation.missed'")


async def test_cuando_termina_un_agente_empieza_otro(jarvis, model):
    automation = jarvis.automations.create_from_library("chain-agents")
    jarvis.automations.enable(automation["id"])
    model.on("Eres el Investigador", "Hallazgo: el mercado crece un 9 %.")
    model.on("Eres el Estratega", "Plan de acción en tres pasos basado en el hallazgo.")
    jarvis.missions.assign("researcher", "Investiga el mercado de bicicletas")
    run = await last_run(jarvis, automation["id"])
    assert run["status"] == "completed", run["error"]
    asked = next(r for r in model.requests if "Eres el Estratega" in r.messages[0].content)
    assert "crece un 9 %" in asked.messages[-1].content


async def test_si_algo_falla_avisa(jarvis, model):
    jarvis.automations.enable(jarvis.automations.create_from_library("notify-errors")["id"])
    model.on("Eres el Investigador", "No.")
    model.wants("action", {"action": "abort", "reason": "Imposible"})
    jarvis.missions.assign("researcher", "Encargo que va a fallar")
    await until(lambda: any("Ha fallado" in t for t in notices(jarvis)))


async def test_al_completar_un_proyecto_se_guarda_su_informe(jarvis):
    automation = jarvis.automations.create_from_library("project-report")
    jarvis.automations.enable(automation["id"])
    project = jarvis.projects.create(ProjectIn(name="Boda de Marta"))
    jarvis.projects.update(project["id"], {"status": "completed"})
    run = await last_run(jarvis, automation["id"])
    assert run["status"] == "completed", run["error"]
    reports = list((jarvis.projects.workspace(project["id"]) / "informes").glob("*.md"))
    assert len(reports) == 1 and "Boda de Marta" in reports[0].read_text()


@pytest.mark.parametrize(("word", "expected"), [("urgente", "Rama sí"), ("tranquilo", "Rama no")])
async def test_condicion_elige_una_sola_rama(jarvis, word, expected):
    graph = flow(("trigger.manual", {}), ("logic.condition", {"left": "{{trigger.text}}", "op": "contains", "right": "URGENTE"}),
                 ("action.notify", {"title": "Rama sí"}), ("action.notify", {"title": "Rama no"}),
                 edges=[("n1", "n2", ""), ("n2", "n3", "true"), ("n2", "n4", "false")])
    run = jarvis.automations.run_now(add(jarvis, graph, enable=False), {"text": f"Es {word}"})
    done = await jarvis.automations.wait(run["id"])
    assert done["status"] == "completed" and notices(jarvis) == [expected]
    assert {n["node_id"]: n["status"] for n in done["nodes"]}["n4" if word == "urgente" else "n3"] == "skipped"


@pytest.mark.parametrize("answer", [True, False])
async def test_espera_tu_visto_bueno(jarvis, answer):
    graph = flow(("trigger.manual", {}), ("logic.approval", {"message": "¿Publico el informe?"}),
                 ("action.notify", {"title": "Publicado"}), ("action.notify", {"title": "Descartado"}),
                 edges=[("n1", "n2", ""), ("n2", "n3", "approved"), ("n2", "n4", "denied")])
    run = jarvis.automations.run_now(add(jarvis, graph, enable=False))
    ask = await approval(jarvis)
    assert jarvis.automations.run(run["id"])["status"] == "waiting_approval" and ask["automation_run_id"] == run["id"]
    jarvis.approvals.decide(ask["id"], answer)
    await jarvis.automations.wait(run["id"])
    assert notices(jarvis)[-1] == ("Publicado" if answer else "Descartado")


async def test_reintenta_registra_cada_intento_y_puede_seguir_por_la_rama_de_error(jarvis, monkeypatch):
    tries = 0

    def flaky(*_args, **_kwargs):
        nonlocal tries
        tries += 1
        raise RuntimeError("disco lleno")

    monkeypatch.setattr(jarvis.projects, "create_task", flaky)
    project = jarvis.projects.create(ProjectIn(name="P"))
    graph = flow(("trigger.manual", {}), ("action.task", {"project_id": project["id"], "title": "T", "retries": 2, "retry_delay_s": 1}),
                 ("action.notify", {"title": "Plan B: {{nodes.n2.error}}"}), edges=[("n1", "n2", ""), ("n2", "n3", "error")])
    monkeypatch.setattr("jarvis.automations.engine.asyncio.sleep", _quick(asyncio.sleep))
    run = await jarvis.automations.wait(jarvis.automations.run_now(add(jarvis, graph, enable=False))["id"])
    assert tries == 3 and [n["attempt"] for n in run["nodes"] if n["node_id"] == "n2"] == [1, 2, 3]
    assert run["status"] == "completed" and "disco lleno" in notices(jarvis)[-1]


def _quick(real):
    async def sleep(seconds, *args):
        await real(min(seconds, 0.01), *args)
    return sleep


async def test_repetir_continua_desde_el_nodo_que_fallo(jarvis, monkeypatch):
    project = jarvis.projects.create(ProjectIn(name="P"))
    graph = flow(("trigger.manual", {}), ("action.notify", {"title": "Una vez"}), ("action.task", {"project_id": project["id"], "title": "Tarea"}))
    original = jarvis.projects.create_task
    monkeypatch.setattr(jarvis.projects, "create_task", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fallo pasajero")))
    failed = await jarvis.automations.wait(jarvis.automations.run_now(add(jarvis, graph, enable=False))["id"])
    assert failed["status"] == "failed" and "fallo pasajero" in failed["error"]
    monkeypatch.setattr(jarvis.projects, "create_task", original)
    done = await jarvis.automations.wait(jarvis.automations.retry(failed["id"])["id"])
    assert done["status"] == "completed" and notices(jarvis).count("Una vez") == 1


async def test_un_flujo_no_se_dispara_a_si_mismo(jarvis):
    project = jarvis.projects.create(ProjectIn(name="Bucle"))
    graph = flow(("trigger.event", {"event": "task.completed", "filters": []}),
                 ("action.tool", {"tool": "task_create", "args": {"project": project["id"], "title": "Otra"}}),
                 ("action.tool", {"tool": "task_update", "args": {"task_id": "{{nodes.n2.data.task_id}}", "status": "done"}}))
    automation = add(jarvis, graph)
    from jarvis.projects.service import TaskIn

    seed = jarvis.projects.create_task(project["id"], TaskIn(title="Semilla"))
    jarvis.projects.update_task(seed["id"], {"status": "done"})
    assert (await last_run(jarvis, automation))["status"] == "completed"
    await until(lambda: jarvis.db.one("SELECT 1 AS yes FROM events WHERE type = 'automation.loop'"), what="el freno de bucles")
    assert len(jarvis.automations.runs(automation)) == 1


async def test_dos_flujos_que_se_llaman_entre_si_tambien_se_frenan(jarvis, model):
    model.on("Eres el Investigador", "Investigación terminada con detalle suficiente.")
    model.on("Eres el Analista", "Análisis terminado con detalle suficiente.")

    def when(agent, other):
        return flow(("trigger.event", {"event": "run.completed", "filters": [{"field": "run.agent_id", "value": agent}]}),
                    ("action.agent", {"agent_id": other, "task": "Continúa el trabajo", "audit": False}))

    a, b = add(jarvis, when("researcher", "analyst"), "A"), add(jarvis, when("analyst", "researcher"), "B")
    jarvis.missions.assign("researcher", "Empieza la cadena de trabajo")
    await until(lambda: jarvis.db.one("SELECT 1 AS yes FROM events WHERE type = 'automation.loop'"), what="el freno de bucles")
    assert len(jarvis.automations.runs(a)) == 1 and len(jarvis.automations.runs(b)) == 1


async def test_limite_por_hora(jarvis):
    automation = add(jarvis, flow(("trigger.event", {"event": "project.created", "filters": []}), ("action.notify", {"title": "x"})), max_runs_per_hour=2)
    for i in range(5):
        jarvis.projects.create(ProjectIn(name=f"P{i}"))
    await asyncio.sleep(0.1)
    assert len(jarvis.automations.runs(automation)) == 2
    assert jarvis.db.value("SELECT COUNT(*) FROM events WHERE type = 'automation.throttled'") == 1


async def test_una_accion_sensible_pide_permiso_salvo_que_la_autorices_exactamente(jarvis):
    project = jarvis.projects.create(ProjectIn(name="Sitio"))
    target = jarvis.projects.workspace(project["id"]) / "aviso.txt"
    target.write_text("viejo")
    graph = flow(("trigger.manual", {}), ("action.tool", {"tool": "files_write", "args": {"path": "aviso.txt", "content": "nuevo"}, "project_id": project["id"]}))
    automation = add(jarvis, graph)
    waiting = jarvis.automations.run_now(automation)
    ask = await approval(jarvis)
    assert ask["automation_run_id"] == waiting["id"] and target.read_text() == "viejo"
    jarvis.approvals.decide(ask["id"], False)
    assert (await jarvis.automations.wait(waiting["id"]))["status"] == "failed" and target.read_text() == "viejo"

    jarvis.automations.enable(automation, ["n2"])
    done = await jarvis.automations.wait(jarvis.automations.run_now(automation)["id"])
    assert done["status"] == "completed" and target.read_text() == "nuevo" and not jarvis.approvals.list("pending")

    # Cambiar la acción invalida la autorización: hay que volver a darla.
    target.write_text("viejo")
    edited = jarvis.automations.get(automation)["graph"]
    edited["nodes"][1]["config"]["args"]["content"] = "otra cosa"
    jarvis.automations.update(automation, {"graph": edited})
    again = jarvis.automations.run_now(automation)
    jarvis.approvals.decide((await approval(jarvis))["id"], False)
    await jarvis.automations.wait(again["id"])
    assert target.read_text() == "viejo"


async def test_no_se_puede_autorizar_por_adelantado_lo_variable_ni_lo_externo(jarvis):
    variable = flow(("trigger.manual", {}), ("action.tool", {"tool": "files_write", "args": {"path": "a.txt", "content": "{{trigger.x}}"}}))
    external = flow(("trigger.manual", {}), ("action.tool", {"tool": "web_read", "args": {"url": "https://example.com"}}))
    for graph in (variable, external):
        automation = add(jarvis, graph, enable=False)
        assert not jarvis.automations.sensitive(AutomationIn(name="x", graph=graph).graph)[0]["can_authorize"]
        with pytest.raises(Invalid):
            jarvis.automations.enable(automation, ["n2"])


async def test_no_se_activa_un_flujo_mal_construido(jarvis):
    cases = {
        "disparador": flow(("action.notify", {"title": "x"})),
        "acción": flow(("trigger.manual", {})),
        "bucle": flow(("trigger.manual", {}), ("action.notify", {"title": "a"}), ("action.notify", {"title": "b"}), edges=[("n1", "n2", ""), ("n2", "n3", ""), ("n3", "n2", "")]),
        "Horario": flow(("trigger.schedule", {"cron": "cada rato"}), ("action.notify", {"title": "x"})),
        "agente": flow(("trigger.manual", {}), ("action.agent", {"agent_id": "nadie", "task": "haz algo"})),
        "variable": flow(("trigger.manual", {}), ("action.notify", {"title": "{{secretos.clave}}"})),
        "antes": flow(("trigger.manual", {}), ("action.notify", {"title": "{{nodes.n3.text}}"}), ("action.notify", {"title": "x"})),
        "herramienta": flow(("trigger.manual", {}), ("action.tool", {"tool": "formatear_disco"})),
        "título": flow(("trigger.manual", {}), ("action.notify", {"title": ""})),
    }
    for word, graph in cases.items():
        with pytest.raises(Invalid) as failure:
            add(jarvis, graph)
        assert word in " ".join(p["message"] for p in failure.value.details), (word, failure.value.details)


async def test_cancelar_una_ejecucion_retira_lo_que_esperaba(jarvis):
    run = jarvis.automations.run_now(add(jarvis, flow(("trigger.manual", {}), ("logic.approval", {"message": "¿Sigo?"}),
                                                      ("action.notify", {"title": "Seguí"}), edges=[("n1", "n2", ""), ("n2", "n3", "approved")]), enable=False))
    await approval(jarvis)
    assert jarvis.automations.cancel(run["id"])["status"] == "cancelled"
    assert not jarvis.approvals.list("pending")
    with pytest.raises(Conflict):
        jarvis.automations.cancel(run["id"])
    await asyncio.sleep(0.05)
    assert "Seguí" not in notices(jarvis)


async def test_tras_reiniciar_el_flujo_sigue_donde_estaba(config, model):
    first = build(config, {"ollama": model})
    life = Lifecycle(first)
    await life.start()
    graph = flow(("trigger.manual", {}), ("action.notify", {"title": "Antes"}), ("logic.approval", {"message": "¿Continúo?"}),
                 ("action.notify", {"title": "Después"}), edges=[("n1", "n2", ""), ("n2", "n3", ""), ("n3", "n4", "approved")])
    run = first.automations.run_now(add(first, graph, enable=False))["id"]
    ask = await approval(first)
    await life.stop()
    second = build(config, {"ollama": model})
    again = Lifecycle(second)
    await again.start()
    pending = await approval(second)
    assert pending["id"] == ask["id"]
    second.approvals.decide(pending["id"], True)
    assert (await asyncio.wait_for(second.automations.wait(run), 10))["status"] == "completed"
    titles = notices(second)
    assert titles.count("Antes") == 1 and titles[-1] == "Después"
    await again.stop()


async def test_de_una_frase_a_un_flujo_desactivado(jarvis, model):
    model.wants("trigger", {"name": "Resumen semanal", "description": "Cada lunes", "trigger": "schedule", "cron": "0 8 * * 1", "event": "",
                            "steps": [{"kind": "agent", "agent": "manager", "text": "Resume la semana del equipo"}, {"kind": "notify", "agent": "", "text": "{{nodes.n2.text}}"}]})
    draft = await jarvis.automations.draft("Cada lunes a las 8 resúmeme la semana")
    assert not draft["enabled"] and [n["type"] for n in draft["graph"]["nodes"]] == ["trigger.schedule", "action.agent", "action.notify"]
    jarvis.automations.enable(draft["id"])


def test_la_biblioteca_es_valida_salvo_lo_que_debe_elegir_el_usuario(jarvis):
    for template in LIBRARY:
        wrong = jarvis.automations.check(AutomationIn(name="x", graph=template["graph"]).graph)
        assert all("proyecto" in p["message"] or "día y hora" in p["message"] for p in wrong), (template["id"], wrong)


def test_plantillas_y_comparaciones():
    scope = {"trigger": {"a": {"b": [10, 20]}}, "nodes": {}, "now": {}}
    assert render("{{trigger.a.b.1}}", scope) == 20
    assert render("Vale {{trigger.a.b.0}} y {{trigger.nada}}.", scope) == "Vale 10 y ."
    assert render("{{trigger.a.__class__}}", scope) == ""
    assert compare("Mañana", "contains", "manana") and compare("3,5", "gt", "3") and compare("factura-12.pdf", "matches", "factura-*.pdf")
    assert not compare("a" * 5000, "matches", "*b" * 20)
    started = time.monotonic()
    assert not compare("a" * 5000, "matches", "*a" * 40 + "*b") and compare("a" * 5000, "matches", "*a" * 40 + "*")
    assert time.monotonic() - started < 2, "un texto preparado no puede colgar una condición"
    assert compare("informe final.md", "matches", "informe*.m?") and not compare("informe.mdx", "matches", "informe*.m?")
