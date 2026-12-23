"""Arranca un JARVIS completo con el modelo simulado y datos de ejemplo, en una carpeta temporal.

    backend/.venv/bin/python tests/demo.py --port 8431 [--vacio] [--sin-modelos]

Lo usan las pruebas de la interfaz y sirve para desarrollarla sin tocar tus datos. Al cerrarlo se borra todo.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
NOTES = """# Plan de lanzamiento

## Fechas
El lanzamiento está previsto para el 15 de marzo de 2027. La reunión de revisión es cada martes a las 10:00.

## Presupuesto
El presupuesto aprobado es de 4.200 euros: 1.800 para fotografía, 1.400 para la tienda y 1.000 para envíos.

## Riesgos
El proveedor de embalaje puede retrasarse dos semanas. Hay que tener una alternativa antes de febrero.
"""
SALES = "mes,ventas,gastos\n" + "\n".join(f"2026-{m:02d},{900 + m * 140 + (m % 3) * 90},{600 + m * 35}" for m in range(1, 13)) + "\n"


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def wait(url: str, limit: float = 30) -> None:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise SystemExit(f"{url} no responde")


def seed(api: httpx.Client) -> None:
    def post(path: str, body: dict | None = None) -> dict:
        response = api.post(f"/api{path}", json=body or {})
        if response.status_code >= 400:
            raise SystemExit(f"{path}: {response.text}")
        return response.json()

    shop = post("/projects", {"name": "Tienda de cerámica", "description": "Vender en línea las piezas del taller, sin intermediarios.", "objectives": ["Catálogo publicado", "Primeras diez ventas"], "priority": "high", "start_date": day(-12), "due_date": day(26), "agents": ["researcher", "strategist"]})["id"]
    tasks = {}
    for key, title, status, priority, start, due, agent, after in (
        ("piezas", "Elegir las veinte piezas del catálogo", "done", "high", -12, -6, None, []),
        ("fotos", "Fotografiar las piezas", "in_progress", "high", -5, 2, None, ["piezas"]),
        ("plataformas", "Comparar plataformas de venta", "review", "medium", -8, 0, "researcher", []),
        ("fichas", "Redactar las fichas de producto", "todo", "medium", 1, 8, "strategist", ["piezas"]),
        ("embalaje", "Buscar un segundo proveedor de embalaje", "blocked", "critical", -3, -1, "researcher", []),
        ("envios", "Calcular los gastos de envío por zona", "todo", "medium", 3, 9, "analyst", ["embalaje"]),
        ("publicar", "Publicar el catálogo", "backlog", "high", 12, 20, None, ["fotos", "fichas"]),
    ):
        tasks[key] = post(f"/projects/{shop}/tasks", {"title": title, "status": status, "priority": priority, "start_date": day(start), "due_date": day(due), "agent_id": agent, "depends_on": [tasks[a] for a in after]})["id"]
    for title, status in (("Reservar el estudio", "done"), ("Fotografiar los jarrones", "todo"), ("Retocar las imágenes", "todo")):
        post(f"/projects/{shop}/tasks", {"title": title, "status": status, "parent_id": tasks["fotos"]})
    course = post("/projects", {"name": "Curso de torno", "description": "Taller presencial de ocho semanas para principiantes.", "objectives": ["Programa cerrado", "Doce plazas cubiertas"], "due_date": day(48)})["id"]
    for title, due in (("Escribir el programa", 6), ("Reservar la sala", 11), ("Abrir la inscripción", 20)):
        post(f"/projects/{course}/tasks", {"title": title, "due_date": day(due)})
    files = [("files", ("plan-de-lanzamiento.md", NOTES.encode())), ("files", ("ventas-2026.csv", SALES.encode()))]
    api.post("/api/documents", files=files, data={"folder": "Tienda", "project_id": shop}).raise_for_status()
    for content, kind, subject, importance in (
        ("Prefiere respuestas cortas, con la conclusión primero", "preference", "forma de responder", 8),
        ("Tiene un taller de cerámica en Valencia", "semantic", "trabajo", 8),
        ("Las reuniones de revisión son los martes a las 10:00", "semantic", "reuniones", 6),
    ):
        post("/memories", {"content": content, "type": kind, "subject": subject, "importance": importance})
    for template in ("daily-brief", "analyze-document"):
        post(f"/automations/library/{template}")
    first = api.get("/api/automations").json()[0]["id"]
    api.post(f"/api/automations/{first}/enable", json={"authorize": []})
    for text in ("¿Qué proyectos tengo en marcha?", "Según mis documentos, ¿cuándo es el lanzamiento y con qué presupuesto?"):
        conversation = post("/conversations")["id"]
        post(f"/conversations/{conversation}/messages", {"text": text})
        end = time.monotonic() + 20
        while time.monotonic() < end:
            items = api.get(f"/api/conversations/{conversation}").json()["items"]
            if items[-1]["role"] == "assistant" and items[-1]["status"] not in ("pending", "streaming"):
                break
            time.sleep(0.1)
    post("/runs", {"goal": "Prepara un informe breve sobre el lanzamiento de la tienda con las cifras clave", "project_id": shop})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8431)
    parser.add_argument("--vacio", action="store_true", help="sin datos de ejemplo")
    parser.add_argument("--sin-modelos", action="store_true", help="como recién instalado: el motor de modelos no responde")
    options = parser.parse_args()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        model_port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="jarvis-demo-") as folder:
        env = {**os.environ, "JARVIS_PORT": str(options.port), "JARVIS_DATA_DIR": f"{folder}/data", "JARVIS_MANAGE_OLLAMA": "0", "JARVIS_OLLAMA_URL": f"http://127.0.0.1:{model_port}"}
        engine = None
        if not options.sin_modelos:
            engine = subprocess.Popen([sys.executable, "-m", "uvicorn", "fake_ollama:app", "--port", str(model_port), "--log-level", "warning"], cwd=ROOT / "tests")
            wait(f"http://127.0.0.1:{model_port}/api/version")

        def start() -> subprocess.Popen[bytes]:
            return subprocess.Popen([sys.executable, "-m", "jarvis"], env=env, cwd=ROOT, stdout=subprocess.DEVNULL)

        crashed = False

        def crash(*_: object) -> None:
            nonlocal crashed
            crashed = True
            server.kill()

        server = start()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        # Un corte en seco, como si se fuera la luz: vuelve a arrancar con los mismos datos.
        signal.signal(signal.SIGUSR1, crash)
        key_file = Path(ROOT, ".runtime", f"demo-{options.port}.key")
        try:
            wait(f"http://127.0.0.1:{options.port}/api/health")
            key = Path(folder, "data", "session.key").read_text().strip()
            if not options.vacio:
                with httpx.Client(base_url=f"http://127.0.0.1:{options.port}", headers={"Authorization": f"Bearer {key}"}, timeout=30) as api:
                    seed(api)
            key_file.write_text(key)
            print(f"listo http://127.0.0.1:{options.port}", flush=True)
            while server.wait() is not None and crashed:
                crashed = False
                time.sleep(4)  # la interfaz concede un reintento antes de avisar: tiene que dar tiempo a verlo
                server = start()
                wait(f"http://127.0.0.1:{options.port}/api/health")
                print("listo otra vez", flush=True)
        finally:
            key_file.unlink(missing_ok=True)
            for child in (server, engine):
                if child:
                    child.terminate()
                    child.wait(10)


if __name__ == "__main__":
    main()
