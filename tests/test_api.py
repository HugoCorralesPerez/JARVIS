"""La API de principio a fin, con la aplicación real: seguridad, persistencia tras reiniciar y canal en vivo."""

import re
import time
from collections.abc import Iterator

import pytest
from conftest import PLAN_FIELD, ScriptedProvider, call
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis.api.app import create_app
from jarvis.core.config import Config

HERE = "http://127.0.0.1:8420"


def client_for(config: Config, model: ScriptedProvider) -> TestClient:
    return TestClient(create_app(config, {"ollama": model}), base_url=HERE, headers={"origin": HERE}, raise_server_exceptions=False)


@pytest.fixture
def api(config: Config, model: ScriptedProvider) -> Iterator[TestClient]:
    with client_for(config, model) as client:
        client.get("/")  # la interfaz entrega la sesión
        yield client


def until(read, timeout: float = 10):
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        if value := read():
            return value
        time.sleep(0.02)
    raise AssertionError("No ocurrió a tiempo")


# ── Quién puede entrar ───────────────────────────────────────────────
def test_sin_sesion_no_se_ve_nada(config, model):
    with client_for(config, model) as stranger:
        paths = stranger.app.openapi()["paths"]
        assert len(paths) > 70
        for path, methods in paths.items():
            for method in methods:
                status = stranger.request(method, re.sub(r"\{[^}]+\}", "x", path)).status_code
                assert status == (200 if path == "/api/health" else 401), (method, path, status)
        assert stranger.get("/api/openapi.json").status_code == 401


def test_la_sesion_no_la_puede_leer_ningun_script(config, model):
    with client_for(config, model) as client:
        cookie = client.get("/").headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
        assert client.get("/api/overview").status_code == 200
        assert (config.data_dir / "session.key").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("headers", [
    {"origin": "https://malvada.example"}, {"origin": "null"}, {"origin": "http://localhost:3000"},
    {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"},
])
def test_otras_webs_no_pueden_usar_tu_sesion(api, headers):
    assert api.get("/api/overview", headers=headers).status_code == 403
    assert api.post("/api/conversations", json={}, headers=headers).status_code == 403


def test_nombre_de_servidor_ajeno(api):
    assert api.get("/api/overview", headers={"host": "malvada.example"}).status_code == 421
    assert api.get("/", headers={"host": "malvada.example:8420"}).status_code == 421


def test_escribir_exige_origen(api):
    del api.headers["origin"]
    assert api.get("/api/overview").status_code == 200
    assert api.post("/api/conversations", json={}).status_code == 403


def test_politica_de_contenido(api):
    policy = api.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in policy and "unsafe-eval" not in policy and "connect-src 'self' ws://127.0.0.1:8420" in policy
    assert api.get("/api/overview").headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/../../data/jarvis.db", "/..%2f..%2fdata%2fsession.key", "/assets/../../../data/session.key", "/%2e%2e/%2e%2e/.env"])
def test_la_interfaz_no_sirve_archivos_de_fuera(api, config, path):
    body = api.get(path).content
    assert (config.data_dir / "session.key").read_bytes() not in body and b"SQLite" not in body


def test_envio_demasiado_grande(api):
    assert api.post("/api/conversations", content=b"x" * 5_000_000).status_code == 413


# ── Canal en vivo ────────────────────────────────────────────────────
def live(api) -> dict[str, str]:
    """El cliente de pruebas se conecta a otro nombre de servidor: hay que decirle el de verdad."""
    return {"host": "127.0.0.1:8420", "origin": HERE, "cookie": f"jarvis_session={api.cookies['jarvis_session']}"}


def test_canal_en_vivo(api):
    with api.websocket_connect("/api/ws", headers=live(api)) as socket:
        assert socket.receive_json()["type"] == "system.hello"
        api.post("/api/projects", json={"name": "Huerto"})
        assert socket.receive_json()["type"] == "project.created"


@pytest.mark.parametrize("wrong", [{"origin": "https://malvada.example"}, {"cookie": "jarvis_session=falsa"}, {"host": "malvada.example"}])
def test_canal_en_vivo_cerrado_a_otros(api, wrong):
    with pytest.raises(WebSocketDisconnect), api.websocket_connect("/api/ws", headers=live(api) | wrong) as socket:
        socket.receive_json()


# ── Uso real ─────────────────────────────────────────────────────────
def test_conversar_buscar_y_exportar(api, model):
    model.on("Eres JARVIS", "Tu cita es el martes.")
    chat = api.post("/api/conversations", json={}).json()
    sent = api.post(f"/api/conversations/{chat['id']}/messages", json={"text": "¿Cuándo es mi cita?"})
    assert sent.status_code == 201 and sent.json()["assistant"]["status"] == "streaming"
    done = until(lambda: (m := api.get(f"/api/conversations/{chat['id']}").json()["items"][-1])["status"] == "complete" and m)
    assert done["content"] == "Tu cita es el martes." and done["meta"]["usage"]
    assert api.get("/api/conversations", params={"text": "martes"}).json()[0]["id"] == chat["id"]
    export = api.get(f"/api/conversations/{chat['id']}/export")
    assert "Tu cita es el martes." in export.text and "attachment" in export.headers["content-disposition"]


def test_documentos_uno_malo_no_estropea_el_resto(api):
    files = [("files", ("notas.md", "# Riego\n\nLos tomates se riegan cada dos días.".encode())), ("files", ("virus.exe", b"MZ"))]
    result = api.post("/api/documents", files=files, data={"folder": "Huerto"}).json()
    assert len(result["documents"]) == 1 and "exe" in result["rejected"][0]["message"]
    document = result["documents"][0]["id"]
    services = api.app.state.services
    api.portal.call(services.knowledge.index, document)
    found = api.get("/api/knowledge/search", params={"q": "regar tomates"}).json()["items"]
    assert found[0]["document_id"] == document
    assert "tomates" in api.get(f"/api/documents/{document}/file").text
    assert api.get("/api/documents").json()["folders"] == [{"folder": "Huerto", "documents": 1}]


def test_una_mision_completa_con_tu_visto_bueno(api, model):
    model.wants(PLAN_FIELD, {"summary": "Escribir", "success_criteria": ["Existe hola.html"], "tasks": [
        {"id": "t1", "title": "Escribir", "agent": "coder", "instructions": "Crea hola.html con un saludo", "deliverable": "hola.html", "depends_on": []}]})
    model.on("Eres el Programador", call("files_write", path="hola.html", content="<script>alert(1)</script><h1>Hola</h1>"), "Creado hola.html")
    model.on("Eres JARVIS. Tu equipo ha terminado", "Listo: hola.html")
    run = api.post("/api/runs", json={"goal": "Crea un saludo en un archivo"}).json()
    wait = until(lambda: api.get("/api/approvals").json())[0]
    assert wait["kind"] == "plan" and wait["run_id"] == run["id"]
    assert api.post(f"/api/approvals/{wait['id']}", json={"approve": True}).status_code == 200
    assert api.post(f"/api/approvals/{wait['id']}", json={"approve": True}).status_code == 409
    until(lambda: api.get(f"/api/runs/{run['id']}").json()["status"] == "completed")
    detail = api.get(f"/api/runs/{run['id']}").json()
    assert [t["status"] for t in detail["tasks"]] == ["completed"] and detail["artifacts"]
    artifact = detail["artifacts"][0]["id"]
    shown = api.get(f"/api/artifacts/{artifact}/file")
    assert "sandbox" in shown.headers["content-security-policy"] and "script-src" not in shown.headers["content-security-policy"]
    assert "<h1>Hola</h1>" in api.get(f"/api/artifacts/{artifact}").json()["text"]
    assert api.get("/api/tool-calls", params={"tool": "files_write"}).json()[0]["status"] == "ok"


def test_ejecutar_una_tarea_del_proyecto(api, model):
    model.on("Eres el Analista", "Análisis terminado: 3 hallazgos.")
    project = api.post("/api/projects", json={"name": "Estudio", "objectives": ["Entender"]}).json()
    task = api.post(f"/api/projects/{project['id']}/tasks", json={"title": "Analizar", "agent_id": "analyst"}).json()
    after = api.post(f"/api/projects/{project['id']}/tasks", json={"title": "Después", "depends_on": [task["id"]]}).json()
    assert api.post(f"/api/tasks/{after['id']}/run", json={}).status_code == 409
    assert api.post(f"/api/tasks/{task['id']}/run", json={}).status_code == 201
    done = until(lambda: (t := api.get(f"/api/tasks/{task['id']}").json())["status"] == "done" and t)
    assert "3 hallazgos" in done["result"]
    timeline = api.get(f"/api/projects/{project['id']}/timeline").json()
    assert len(timeline["tasks"]) == 2
    assert api.post(f"/api/projects/{project['id']}/report").json()["path"].endswith(".md")


def test_automatizacion_desde_la_biblioteca(api, model):
    catalog = api.get("/api/automations/catalog").json()
    assert len(catalog["nodes"]) == 15 and len(catalog["library"]) == 7
    created = api.post("/api/automations/library/daily-brief").json()
    assert created["enabled"] is False
    enabled = api.post(f"/api/automations/{created['id']}/enable", json={}).json()
    assert enabled["enabled"] and enabled["next_run_at"]
    model.on("Eres el Gestor", "Hoy: nada urgente.")
    run = api.post(f"/api/automations/{created['id']}/run", json={}).json()
    until(lambda: api.get(f"/api/automation-runs/{run['id']}").json()["status"] == "completed")
    assert "Hoy: nada urgente." in api.get("/api/notifications").json()[0]["body"]
    broken = api.post("/api/automations/check", json={"graph": {"nodes": [{"id": "a", "type": "action.notify", "config": {}}], "edges": []}}).json()
    assert broken["problems"]


def test_todo_sigue_ahi_tras_reiniciar(config, model):
    model.on("Eres JARVIS", "Anotado.")
    with client_for(config, model) as api:
        api.get("/")
        api.post("/api/memories", json={"content": "Prefiero los informes en tablas", "type": "preference"})
        project = api.post("/api/projects", json={"name": "Reforma"}).json()["id"]
        api.post(f"/api/projects/{project}/tasks", json={"title": "Pedir presupuesto"})
        chat = api.post("/api/conversations", json={}).json()["id"]
        api.post(f"/api/conversations/{chat}/messages", json={"text": "Hola, apunta esto"})
        until(lambda: api.get(f"/api/conversations/{chat}").json()["items"][-1]["status"] == "complete")
        api.patch("/api/settings/general", json={"user_name": "Hugo"})
    with client_for(config, model) as api:
        api.get("/")
        assert api.get("/api/memories").json()["items"][0]["content"] == "Prefiero los informes en tablas"
        assert api.get(f"/api/projects/{project}").json()["tasks"][0]["title"] == "Pedir presupuesto"
        assert api.get(f"/api/conversations/{chat}").json()["items"][-1]["content"] == "Anotado."
        assert api.get("/api/settings").json()["general"]["user_name"] == "Hugo"
        assert "system.stopped" in [e["type"] for e in api.get("/api/events").json()["items"]]


# ── Errores y límites ────────────────────────────────────────────────
def test_los_errores_se_entienden(api):
    bad = api.post("/api/projects", json={"name": "", "inventado": 1}).json()
    assert bad["code"] == "invalid" and "demasiado corto" in bad["message"]
    assert api.get("/api/projects/nada").json() == {"code": "not_found", "message": "Ese proyecto no existe"}
    assert api.get("/api/nada").json()["message"] == "Esa dirección no existe"
    assert api.patch("/api/projects/x", json=[1]).status_code == 422


def test_un_fallo_interno_no_filtra_detalles(api, monkeypatch):
    monkeypatch.setattr(api.app.state.services.observer, "overview", lambda: 1 / 0)
    broken = api.get("/api/overview")
    assert broken.status_code == 500 and broken.json()["code"] == "internal" and "Zero" not in broken.text
    assert "ZeroDivisionError" in api.get("/api/events", params={"group": "errors"}).json()["items"][0]["message"]


def test_permisos_que_no_se_pueden_rebajar(api, tmp_path):
    assert api.patch("/api/settings/permissions", json={"levels": {"4": "auto"}}).status_code == 422
    for folder in ("~", "/", "~/.ssh", "~/Library", str(api.app.state.services.config.data_dir)):
        assert api.patch("/api/settings/permissions", json={"read_folders": [folder]}).status_code == 422, folder


def test_el_microfono_necesita_consentimiento(api):
    refused = api.post("/api/voice/transcribe", content=b"RIFFxxxx")
    assert refused.status_code == 403 and refused.json()["code"] == "microphone_disabled"


def test_metricas_recursos_y_diagnostico(api, model):
    chat = api.post("/api/conversations", json={}).json()["id"]
    api.post(f"/api/conversations/{chat}/messages", json={"text": "Hola"})
    until(lambda: api.get("/api/metrics").json()["calls"])
    metrics = api.get("/api/metrics", params={"hours": 24}).json()
    assert len(metrics["series"]) == 24 and metrics["tokens"]["input"] >= 100
    assert sum(p["calls"] for p in metrics["series"]) == metrics["calls"]
    assert len(api.get("/api/metrics", params={"hours": 24 * 7}).json()["series"]) == 7
    assert api.get("/api/resources").json()["memory"]["total"] > 0
    checks = {c["name"]: c["ok"] for c in api.get("/api/doctor").json()}
    assert checks["Base de datos"] and not checks["Búsqueda semántica"]
    overview = api.get("/api/overview").json()
    assert len(overview["agents"]) == 7 and overview["today"]["calls"] >= 1


def test_busqueda_global_y_copias(api):
    project = api.post("/api/projects", json={"name": "Boda de Ana"}).json()["id"]
    assert api.get("/api/search", params={"q": "boda"}).json()[0]["link"] == f"/projects/{project}"
    assert api.post("/api/backups").json()["size"] > 10_000
    assert len(api.get("/api/backups").json()) == 1


def test_olvidarlo_todo_exige_escribirlo(api):
    api.post("/api/memories", json={"content": "Vivo en Vigo desde 2019"})
    assert api.post("/api/memories/forget", json={"confirm": "si"}).status_code == 422
    assert api.post("/api/memories/forget", json={"confirm": "OLVIDAR"}).json() == {"forgotten": 1}
