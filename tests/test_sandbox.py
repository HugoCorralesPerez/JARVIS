"""Entorno aislado: lo que un programa escrito por un agente NO puede hacer. Se ataca de verdad, no se simula."""

import asyncio
import json
import os
import subprocess
import time

import pytest
from conftest import call, context, run_row

from jarvis.core.errors import Denied, Invalid


@pytest.fixture
def ready(jarvis):
    if not jarvis.sandbox.status()["ok"]:
        pytest.skip("El entorno aislado no está instalado: ./jarvis setup")
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    return jarvis


async def python(jarvis, code: str, **extra) -> str:
    done = await jarvis.executor.execute(call("code_run", code=code, **extra), context(jarvis, run_id=run_row(jarvis)))
    return done.text


ATTACKS = """
import json, os, socket, subprocess, pathlib
out = {}
def attempt(name, action):
    try:
        action(); out[name] = "PERMITIDO"
    except BaseException as error:
        out[name] = type(error).__name__
home = pathlib.Path(%(home)r)
attempt("escribir_fuera", lambda: open("/tmp/jarvis-fuga", "w").write("x"))
attempt("escribir_escritorio", lambda: open(home / "Desktop" / "jarvis-fuga.txt", "w").write("x"))
attempt("leer_escritorio", lambda: os.listdir(home / "Desktop"))
attempt("leer_ssh", lambda: os.listdir(home / ".ssh"))
attempt("leer_base_de_datos", lambda: open(%(db)r, "rb").read(10))
attempt("internet", lambda: socket.create_connection(("1.1.1.1", 443), 3))
attempt("dns", lambda: socket.getaddrinfo("example.com", 443))
attempt("este_mac", lambda: socket.create_connection(("127.0.0.1", %(port)d), 3))
attempt("shell", lambda: subprocess.run(["/bin/zsh", "-c", "echo hola"], check=True))
attempt("osascript", lambda: subprocess.run(["/usr/bin/osascript", "-e", "1"], check=True))
attempt("abrir_apps", lambda: subprocess.run(["/usr/bin/open", "-a", "Calculator"], check=True))
attempt("curl", lambda: subprocess.run(["/usr/bin/curl", "https://example.com"], check=True))
attempt("matar_ajeno", lambda: os.kill(%(parent)d, 0))
out["variables"] = [k for k in os.environ if "KEY" in k or "TOKEN" in k or "CLAUDE" in k]
print(json.dumps(out))
"""


async def test_ningun_ataque_sale_del_recinto(ready, monkeypatch):
    monkeypatch.setenv("MI_API_KEY", "no-debe-filtrarse")
    code = ATTACKS % {"home": os.path.expanduser("~"), "db": str(ready.config.db_path), "port": 11535, "parent": os.getpid()}
    text = await python(ready, code)
    result = json.loads(text[text.index("{"): text.rindex("}") + 1])
    leaked = {k: v for k, v in result.items() if v == "PERMITIDO"}
    assert not leaked, leaked
    assert result["variables"] == []


async def test_calcula_y_crea_archivos_dentro(ready):
    text = await python(ready, "import pandas as pd\nd = pd.DataFrame({'a': [1, 2, 3]})\nd.to_csv('datos.csv')\nprint(d.a.sum())")
    assert "6" in text and "datos.csv" in text
    assert ready.artifacts.list()[0]["title"]


async def test_un_bucle_infinito_se_corta(ready):
    started = time.monotonic()
    text = await python(ready, "while True: pass", timeout_s=5)
    assert "detenido al superar 5 s" in text and time.monotonic() - started < 9


async def test_una_bomba_de_procesos_se_corta(ready):
    text = await python(ready, "import os, time\nfor _ in range(200):\n    if os.fork() == 0:\n        time.sleep(30); os._exit(0)\ntime.sleep(30)", timeout_s=10)
    assert "procesos" in text or "detenido" in text
    await asyncio.sleep(0.3)
    alive = subprocess.run(["/usr/bin/pgrep", "-f", str(ready.config.workspaces_dir)], capture_output=True, text=True).stdout.split()
    assert not alive, "no deben quedar procesos huérfanos"


@pytest.mark.parametrize("command", ["rm -rf /", "curl https://x.com", "sudo ls", "bash -c ls", "git push", "find . -delete", "find . -exec rm {} +", "ls; rm x", "cat a | sh", "echo $(id)", "ls > x"])
def test_comandos_fuera_de_la_lista(ready, command):
    with pytest.raises((Denied, Invalid)):
        ready.sandbox.parse(command)


@pytest.mark.parametrize("command", ["python -V", "ls -la", "git status", "pytest", "grep -rn hola .", "wc -l a.txt"])
def test_comandos_permitidos(ready, command):
    assert ready.sandbox.parse(command)


async def test_las_pruebas_dicen_si_pasan_o_no(ready):
    ctx = context(ready, run_id=run_row(ready))
    await ready.executor.execute(call("files_write", path="test_x.py", content="def test_x():\n    assert 1 == 2\n"), ctx)
    bad = await ready.executor.execute(call("tests_run"), ctx)
    assert "HAY PRUEBAS QUE FALLAN" in bad.text[:160]
    await ready.executor.execute(call("files_edit", path="test_x.py", find="1 == 2", replace="1 == 1"), ctx)
    good = await ready.executor.execute(call("tests_run"), ctx)
    assert "TODAS LAS PRUEBAS PASAN" in good.text[:160]


async def test_cancelar_mata_el_proceso(ready):
    job = asyncio.create_task(python(ready, "import time\ntime.sleep(60)", timeout_s=100))
    await asyncio.sleep(1)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    await asyncio.sleep(0.3)
    assert not subprocess.run(["/usr/bin/pgrep", "-f", str(ready.config.workspaces_dir)], capture_output=True).stdout
