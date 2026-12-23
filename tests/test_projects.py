"""Proyectos: dependencias, fechas, avance, retrasos y conversión de una idea en un plan."""

from datetime import date, timedelta

import pytest

from jarvis.core.errors import Conflict, Invalid
from jarvis.core.util import today
from jarvis.projects.service import ProjectIn, TaskIn


def day(offset: int) -> str:
    return (date.fromisoformat(today()) + timedelta(days=offset)).isoformat()


@pytest.fixture
def project(jarvis):
    return jarvis.projects.create(ProjectIn(name="Reforma del local", start_date=today(), due_date=day(60)))


def test_dependencias_bloquean_y_se_liberan(jarvis, project):
    p = jarvis.projects
    a = p.create_task(project["id"], TaskIn(title="Pedir licencia"))
    b = p.create_task(project["id"], TaskIn(title="Tirar tabique", depends_on=[a["id"]], status="blocked"))
    assert b["waiting_for"] == ["Pedir licencia"]
    p.update_task(a["id"], {"status": "done"})
    after = p.task(b["id"])
    assert after["waiting_for"] == [] and after["status"] == "todo"
    assert jarvis.db.one("SELECT * FROM events WHERE type = 'task.unblocked'")


@pytest.mark.parametrize("how", ["cancelar", "borrar", "borrar la que la contiene"])
def test_cancelar_o_borrar_una_tarea_libera_a_las_que_la_esperaban(jarvis, project, how):
    p = jarvis.projects
    whole = p.create_task(project["id"], TaskIn(title="Permisos"))
    a = p.create_task(project["id"], TaskIn(title="Pedir licencia", parent_id=whole["id"]))
    other = p.create_task(project["id"], TaskIn(title="Pagar la tasa", depends_on=[a["id"]], parent_id=whole["id"]))
    b = p.create_task(project["id"], TaskIn(title="Tirar tabique", depends_on=[a["id"]], status="blocked"))
    c = p.create_task(project["id"], TaskIn(title="Pintar", depends_on=[a["id"], b["id"]], status="blocked"))
    if how == "cancelar":
        p.update_task(a["id"], {"status": "cancelled"})
    else:
        p.delete_task(a["id"] if how == "borrar" else whole["id"])
    assert p.task(b["id"])["waiting_for"] == [] and p.task(b["id"])["status"] == "todo"
    assert p.task(c["id"])["waiting_for"] == ["Tirar tabique"] and p.task(c["id"])["status"] == "blocked"
    told = {e["message"] for e in jarvis.db.all("SELECT message FROM events WHERE type = 'task.unblocked'")}
    assert told == {"Ya se puede empezar: Tirar tabique"} | (set() if how == "borrar la que la contiene" else {f"Ya se puede empezar: {other['title']}"})


def test_no_se_permiten_ciclos_ni_dependencias_de_otro_proyecto(jarvis, project):
    p = jarvis.projects
    a = p.create_task(project["id"], TaskIn(title="A"))
    b = p.create_task(project["id"], TaskIn(title="B", depends_on=[a["id"]]))
    with pytest.raises(Invalid, match="ciclo"):
        p.update_task(a["id"], {"depends_on": [b["id"]]})
    with pytest.raises(Invalid):
        p.update_task(a["id"], {"parent_id": a["id"]})
    other = p.create_task(p.create(ProjectIn(name="Otro"))["id"], TaskIn(title="Ajena"))
    with pytest.raises(Invalid):
        p.create_task(project["id"], TaskIn(title="C", depends_on=[other["id"]]))


def test_avance_ponderado_y_retrasos_calculados_con_datos(jarvis, project):
    p = jarvis.projects
    p.create_task(project["id"], TaskIn(title="Grande", estimate_hours=30, status="done"))
    p.create_task(project["id"], TaskIn(title="Pequeña", estimate_hours=10, due_date=day(-2)))
    health = p.health(project["id"])
    assert health["summary"]["progress"] == 75 and health["summary"]["overdue"] == 1
    assert health["state"] == "retrasado" and any("Vencida" in x for x in health["problems"])


def test_cronograma_respeta_dependencias_y_marca_la_ruta_critica(jarvis, project):
    p = jarvis.projects
    a = p.create_task(project["id"], TaskIn(title="A", estimate_hours=12))
    b = p.create_task(project["id"], TaskIn(title="B", estimate_hours=18, depends_on=[a["id"]]))
    c = p.create_task(project["id"], TaskIn(title="C", estimate_hours=6))
    slots = {t["id"]: t for t in p.timeline(project["id"])["tasks"]}
    assert slots[b["id"]]["start"] > slots[a["id"]]["finish"]
    assert slots[a["id"]]["critical"] and slots[b["id"]]["critical"] and not slots[c["id"]]["critical"]


def test_avisa_si_no_llega_a_la_fecha_limite(jarvis):
    p = jarvis.projects
    project = p.create(ProjectIn(name="Imposible", start_date=today(), due_date=day(1)))
    p.create_task(project["id"], TaskIn(title="Enorme", estimate_hours=200))
    assert p.timeline(project["id"])["late"] and p.health(project["id"])["state"] == "retrasado"


async def test_una_instruccion_se_convierte_en_proyecto_con_tareas_enlazadas(jarvis, model):
    model.wants("objectives", {
        "name": "Abrir la cafetería", "description": "Local en el centro", "objectives": ["Abrir en marzo"],
        "tasks": [
            {"title": "Buscar local", "description": "Tres opciones", "estimate_hours": 20, "agent": "researcher", "depends_on": []},
            {"title": "Pedir licencia", "description": "Ayuntamiento", "estimate_hours": 8, "agent": "inventado", "depends_on": [1], "subtasks": ["Plano", "Tasa"]},
        ]})
    plan = await jarvis.projects.propose("Quiero abrir una cafetería", jarvis.agents.workers())
    project = jarvis.projects.create_from_plan(plan, due_date=day(90))
    tasks = {t["title"]: t for t in jarvis.projects.tasks(project["id"])}
    assert len(tasks) == 4 and tasks["Pedir licencia"]["depends_on"] == [tasks["Buscar local"]["id"]]
    assert tasks["Plano"]["parent_id"] == tasks["Pedir licencia"]["id"]
    assert tasks["Pedir licencia"]["agent_id"] is None, "un agente inventado por el modelo no se asigna"


async def test_un_plan_con_dependencias_imposibles_se_devuelve_para_corregir(jarvis, model):
    bad = {"name": "X plan", "description": "d", "objectives": ["o"], "tasks": [
        {"title": "Uno", "description": "d", "estimate_hours": 1, "depends_on": [2]}, {"title": "Dos", "description": "d", "estimate_hours": 1, "depends_on": []}]}
    good = {**bad, "tasks": [{**bad["tasks"][0], "depends_on": []}, {**bad["tasks"][1], "depends_on": [1]}]}
    model.wants("objectives", bad, good)
    plan = await jarvis.projects.propose("Algo con dos pasos", jarvis.agents.workers())
    assert plan.tasks[1].depends_on == [1]
    assert "solo puede depender de tareas anteriores" in model.requests[-1].messages[-1].content


def test_el_informe_solo_contiene_datos_registrados(jarvis, project):
    p = jarvis.projects
    p.create_task(project["id"], TaskIn(title="Pintar | fachada", status="done", result="Dos manos de blanco"))
    report = p.report(project["id"])
    assert "Reforma del local" in report and "Dos manos de blanco" in report and "Pintar / fachada" in report and "100 %" in report


def test_completar_avisa_y_borrar_conserva_los_archivos(jarvis, project):
    folder = jarvis.projects.workspace(project["id"])
    (folder / "plano.txt").write_text("x")
    jarvis.projects.update(project["id"], {"status": "completed"})
    event = jarvis.db.one("SELECT data FROM events WHERE type = 'project.completed'")
    assert "Reforma del local" in event["data"]
    jarvis.projects.delete(project["id"])
    assert (folder / "plano.txt").exists()


def test_no_se_borra_un_proyecto_con_una_mision_en_marcha(jarvis, project):
    from conftest import run_row

    run = run_row(jarvis, "mission")
    jarvis.db.update("runs", run, {"project_id": project["id"]})
    with pytest.raises(Conflict):
        jarvis.projects.delete(project["id"])
    jarvis.db.update("runs", run, {"status": "completed"})


def test_fechas_incoherentes_se_rechazan(jarvis):
    with pytest.raises(ValueError):
        ProjectIn(name="X", start_date="2026-05-02", due_date="2026-05-01")
    with pytest.raises(ValueError):
        TaskIn(title="X", due_date="mañana")


def test_nombres_iguales_no_comparten_carpeta(jarvis):
    a, b = (jarvis.projects.create(ProjectIn(name="Web")) for _ in range(2))
    assert jarvis.projects.workspace(a["id"]) != jarvis.projects.workspace(b["id"])
