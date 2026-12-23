"""Entorno aislado: lo que un programa escrito por un agente NO puede hacer. Se ataca de verdad, no se simula."""

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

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


SPY = """
import ctypes, sys
libc = ctypes.CDLL(None, use_errno=True)
def ask(mib):
    size = ctypes.c_size_t(1 << 22); data = ctypes.create_string_buffer(1 << 22)
    failed = libc.sysctl((ctypes.c_int * len(mib))(*mib), len(mib), data, ctypes.byref(size), None, 0)
    return b"" if failed else data.raw[:size.value]
print("VE LA CLAVE" if b"CANARIO" in ask([1, 49, %d]) + ask([1, 38, %d]) else "clave a salvo")
print("VE LOS PROCESOS" if ask([1, 14, 0, 0]) else "procesos a salvo")
"""


async def test_no_ve_las_variables_ni_la_lista_de_tus_programas(ready):
    """Una terminal abierta puede tener claves en su entorno, y macOS deja leerlas entre procesos del mismo usuario."""
    other = subprocess.Popen([str(ready.sandbox.python), "-c", "import time; time.sleep(30)"], env={"API_KEY": "CANARIO"})
    try:
        text = await python(ready, SPY % (other.pid, other.pid))
    finally:
        other.kill()
        other.wait()
    assert "clave a salvo" in text and "procesos a salvo" in text, text


ESCAPE = """
import os, time
if os.fork() == 0:
    try:
        os.setsid()
    except OSError:
        pass
    if os.fork() == 0:
        time.sleep(40)
    os._exit(0)
print("el padre ha terminado")
"""


async def test_no_deja_procesos_vivos_al_terminar(ready):
    started = time.monotonic()
    text = await python(ready, ESCAPE)
    assert "el padre ha terminado" in text and time.monotonic() - started < 4
    await asyncio.sleep(0.3)
    assert not subprocess.run(["/usr/bin/pgrep", "-f", str(ready.config.workspaces_dir)], capture_output=True).stdout


async def test_los_huerfanos_tambien_cuentan_para_el_limite(ready):
    code = "import os, time\nfor _ in range(90):\n    if os.fork() == 0:\n        if os.fork() == 0: time.sleep(30)\n        os._exit(0)\n    os.wait()\ntime.sleep(30)"
    started = time.monotonic()
    assert "procesos" in await python(ready, code, timeout_s=15)
    assert time.monotonic() - started < 6


async def test_calcula_y_crea_archivos_dentro(ready):
    text = await python(ready, "import pandas as pd\nd = pd.DataFrame({'a': [1, 2, 3]})\nd.to_csv('datos.csv')\nprint(d.a.sum())")
    assert "6" in text and "datos.csv" in text
    assert ready.artifacts.list()[0]["title"]


async def test_las_librerias_prometidas_funcionan_dentro(ready):
    code = "import pandas as pd, matplotlib.pyplot as plt\npd.DataFrame({'a': [1, 2]}).to_excel('x.xlsx')\nprint(pd.read_excel('x.xlsx').shape)\nplt.plot([1, 2])\nplt.savefig('g.png')"
    text = await python(ready, code)
    assert "(2, 2)" in text and "x.xlsx" in text and "g.png" in text, text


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


@pytest.mark.parametrize("command", ["rm -rf /", "curl https://x.com", "sudo ls", "bash -c ls", "git push", "find . -delete", "find . -exec rm {} +", "ls; rm x", "cat a | sh", "echo $(id)", "ls > x", "cat 'a' | sh", "ls 'a'; rm x", 'cat "$(id)"', "ls\nrm x"])
def test_comandos_fuera_de_la_lista(ready, command):
    with pytest.raises((Denied, Invalid)):
        ready.sandbox.parse(command)


@pytest.mark.parametrize("command", ["python -V", "ls -la", "git status", "pytest", "grep -rn hola .", "wc -l a.txt"])
def test_comandos_permitidos(ready, command):
    assert ready.sandbox.parse(command)


@pytest.mark.parametrize(("command", "last"), [
    ('python -c "print(1); print(2)"', "print(1); print(2)"),
    ("grep -E 'ana|luis' a.txt", "a.txt"),
    ("python -c 'x = 3\nif x > 2 and x < 9:\n    print(\"sí\")'", 'x = 3\nif x > 2 and x < 9:\n    print("sí")'),
])
def test_entre_comillas_no_hay_encadenados(ready, command, last):
    """El Programador comprobaba algo rápido con «python -c "a; b"» y se lo rechazaban dos veces seguidas."""
    assert ready.sandbox.parse(command)[-1] == last


async def test_un_comando_entre_comillas_no_llega_a_ningun_terminal(ready):
    text = (await ready.executor.execute(call("shell_run", command="""python -c "import sys; print(sys.argv[1:])" ';ls|cat>x'"""), context(ready, run_id=run_row(ready)))).text
    assert "[';ls|cat>x']" in text, text


async def test_las_pruebas_dicen_si_pasan_o_no(ready):
    ctx = context(ready, run_id=run_row(ready))
    await ready.executor.execute(call("files_write", path="test_x.py", content="def test_x():\n    assert 1 == 2\n"), ctx)
    bad = await ready.executor.execute(call("tests_run"), ctx)
    assert "HAY PRUEBAS QUE FALLAN" in bad.text[:160]
    await ready.executor.execute(call("files_edit", path="test_x.py", find="1 == 2", replace="1 == 1"), ctx)
    good = await ready.executor.execute(call("tests_run"), ctx)
    assert "TODAS LAS PRUEBAS PASAN" in good.text[:160]
    by_hand = await ready.executor.execute(call("shell_run", command="python -m pytest test_x.py -v"), ctx)
    assert by_hand.text.startswith("TODAS LAS PRUEBAS PASAN"), "lanzadas a mano dicen lo mismo"
    assert not (await ready.executor.execute(call("shell_run", command="ls"), ctx)).text.startswith("TODAS")


async def test_una_biblioteca_que_no_esta_se_dice_al_escribir_y_al_ejecutar(ready):
    """El modelo eligió Flask para el prototipo y se enteró de que no estaba tres pasos después, sin saber con qué contaba."""
    ctx = context(ready, run_id=run_row(ready))

    async def write(path: str, content: str) -> str:
        return (await ready.executor.execute(call("files_write", path=path, content=content), ctx)).text

    said = await write("web.py", "import json\nfrom flask import Flask\nimport numpy as np\n\napp = Flask(__name__)\n")
    assert "usa flask, que no está en el entorno aislado" in said and "http.server" in said
    assert "ATENCIÓN" not in await write("suma.py", "import sqlite3\nimport openpyxl.styles\nfrom matplotlib import pyplot\n")
    assert "ATENCIÓN" not in await write("test_suma.py", "import pytest\nimport suma\n"), "un archivo propio no es una biblioteca"
    assert "ATENCIÓN" not in await write("opcional.py", "try:\n    import rich\nexcept ImportError:\n    rich = None\n")
    ran = await ready.executor.execute(call("script_run", path="web.py"), ctx)
    assert "flask no está en el entorno aislado y no se puede instalar" in ran.text
    assert "node:http" in (await python(ready, "raise SystemExit(\"Cannot find module 'express'\")"))
    assert "no se puede instalar" not in await python(ready, "import json.no_existe"), "json sí está: el fallo es otro"


PAGE = "<html><body><script>%s</script></body></html>"
ESCAPED = 'HTML = """\n' + PAGE % "const t = \\`hola\\`;" + '\n"""\n'
HALF_DONE = "HTML = '''" + PAGE % "const datos = %s;" + "'''\nOTRA = f'''" + PAGE % "const n = {1};" + "'''\n"


@pytest.mark.parametrize(
    ("path", "content", "line"),
    [
        ("app.js", "const a = 1;\nconst b = ;\n", 2),
        ("pagina.html", "<h1>Hola</h1>\n" + PAGE % "\nlet x = 1;\nfunction f( {\n", 5),
        ("web.py", ESCAPED, 2),
    ],
)
async def test_una_pagina_que_no_arrancaria_se_dice_al_escribirla(ready, path, content, line):
    """Un prototipo pasaba sus pruebas de Python con la pantalla rota: el JavaScript tenía una barra de más."""
    if ready.sandbox.node is None:
        pytest.skip("Sin Node no se puede comprobar")
    said = (await ready.executor.execute(call("files_write", path=path, content=content), context(ready, run_id=run_row(ready)))).text
    assert "su JavaScript no se puede leer" in said and f"línea {line}:" in said, said
    assert ("Sobra la barra" in said) == path.endswith(".py")


async def test_una_edicion_no_deja_una_pagina_sin_funcionar(ready):
    if ready.sandbox.node is None:
        pytest.skip("Sin Node no se puede comprobar")
    ctx, page = context(ready, run_id=run_row(ready)), "<h1>Hola</h1>\n" + PAGE % "\nlet x = 1;\n"
    await ready.executor.execute(call("files_write", path="hola.html", content=page), ctx)
    bad = await ready.executor.execute(call("files_edit", path="hola.html", find="let x = 1;", replace="let x = ;"), ctx)
    assert bad.status == "error" and "su JavaScript no se puede leer. línea 3" in bad.text and "No se ha cambiado nada" in bad.text
    assert (ctx.workspace.root / "hola.html").read_text() == page
    good = await ready.executor.execute(call("files_edit", path="hola.html", find="let x = 1;", replace="let x = 2;"), ctx)
    assert good.ok and "let x = 2;" in (ctx.workspace.root / "hola.html").read_text()


@pytest.mark.parametrize(
    ("path", "content"),
    [
        ("modulo.js", 'import fs from "node:fs";\nexport const a = `${1}`;\n'),
        ("pagina.html", PAGE % "const a = `hola ${1 + 1}`;" + '<script src="x.js"></script><script type="text/babel"><A/></script>'),
        ("plantilla.html", PAGE % "const tareas = {{ tareas | tojson }};"),
        ("web.py", HALF_DONE),
        ("componente.js", "export default function App() {\n  return <p>Hola</p>;\n}\n"),
    ],
)
async def test_una_pagina_correcta_o_a_medio_rellenar_no_molesta(ready, path, content):
    said = (await ready.executor.execute(call("files_write", path=path, content=content), context(ready, run_id=run_row(ready)))).text
    assert "ATENCIÓN" not in said, said


SERVER = '''import json
from http.server import BaseHTTPRequestHandler, HTTPServer

tareas = []


class Tareas(BaseHTTPRequestHandler):
    def do_GET(self):
        self._answer(200, tareas)

    def do_POST(self):
        datos = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not datos.get("titulo"):
            return self._answer(400, {"error": "Falta el título"})
        tareas.append(datos)
        self._answer(201, datos)

    def do_DELETE(self):
        raise KeyError("sin hacer")

    def _answer(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("", 8000), Tareas).serve_forever()
'''
SERVER_TESTS = '''import pytest
from probar_web import pedir
from web import Tareas, tareas


def test_crear_y_listar():
    tareas.clear()
    r = pedir(Tareas, "POST", "/api/tareas", {"titulo": "Peña"})
    assert (r.status, r.status_code, r.json()["titulo"]) == (201, 201, "Peña")
    assert pedir(Tareas, ruta="/api/tareas").json() == [{"titulo": "Peña"}]
    assert "Falta el título" in pedir(Tareas, "POST", "/api/tareas", {}).text


def test_el_error_del_programa_se_ve():
    with pytest.raises(KeyError):
        pedir(Tareas, "DELETE", "/")
'''


async def test_una_web_se_prueba_sin_red(ready):
    """Sin red un servidor no arranca: el Programador se perdía inventando conexiones falsas para probar el suyo."""
    ctx = context(ready, run_id=run_row(ready))
    written = await ready.executor.execute(call("files_write", path="web.py", content=SERVER), ctx)
    assert "from probar_web import pedir" in written.text and "ATENCIÓN" not in written.text
    started = await ready.executor.execute(call("script_run", path="web.py", timeout_s=20), ctx)
    assert "un servidor no puede arrancar" in started.text and "probar_web" in started.text
    said = (await ready.executor.execute(call("files_write", path="test_web.py", content=SERVER_TESTS), ctx)).text
    assert "ATENCIÓN" not in said and "probar_web" not in said, "ya la usa: no hace falta decírselo"
    tests = await ready.executor.execute(call("tests_run"), ctx)
    assert tests.text.startswith("TODAS LAS PRUEBAS PASAN"), tests.text


BROKEN_WEB = SERVER.replace("    def do_GET(self):\n        self._answer(200, tareas)", """    def do_GET(self):
        if self.path == "/api/tareas/<int:id>":
            return self._answer(200, {})
        self._answer(200, tareas)

    def log_message(self, format, *args):
        print(self.log_address)""")


@pytest.mark.parametrize(
    ("web", "said"),
    [
        (SERVER, "TODAS LAS PRUEBAS PASAN: 2"),
        (SERVER.replace("self._answer(200, tareas)", "self._answer(500, {'error': 'sin tabla'})"), "contesta con el error 500: {\"error\": \"sin tabla\"}"),
        (SERVER.replace("self._answer(200, tareas)", "self._answer(200, self.server.tareas)"), "TODAS LAS PRUEBAS PASAN: 2"),
        (SERVER.replace('if __name__ == "__main__":', "if True:"), "TODAS LAS PRUEBAS PASAN: 1"),
        (SERVER.replace("import json\n", "import json\nimport no_existe\n"), "no se puede ni abrir: ModuleNotFoundError"),
    ],
)
async def test_al_pasar_las_pruebas_tambien_se_pide_la_web(ready, web, said):
    ctx = context(ready, run_id=run_row(ready))
    for path, content in {"web.py": web, "test_nada.py": "def test_nada():\n    assert True\n"}.items():
        await ready.executor.execute(call("files_write", path=path, content=content), ctx)
    text = (await ready.executor.execute(call("tests_run"), ctx)).text
    assert said in text, text


async def test_una_web_rota_no_se_esconde_tras_pruebas_que_pasan(ready):
    """Pasó de verdad: ocho pruebas en verde, todas sobre la base de datos, y la web fallaba en cualquier petición."""
    ctx = context(ready, run_id=run_row(ready))
    for path, content in {"web.py": BROKEN_WEB, "test_web.py": "from web import tareas\n\n\ndef test_vacia():\n    assert tareas == []\n"}.items():
        await ready.executor.execute(call("files_write", path=path, content=content), ctx)
    text = (await ready.executor.execute(call("tests_run"), ctx)).text
    assert text.startswith("HAY PRUEBAS QUE FALLAN: 1 de 2")
    assert "«/api/tareas/<int:id>» no se cumple nunca" in text and "object has no attribute 'log_address' (línea" in text, "todos los fallos a la vez"
    one = (await ready.executor.execute(call("shell_run", command="pytest test_web.py::test_vacia"), ctx)).text
    assert one.startswith("TODAS LAS PRUEBAS PASAN: 1"), "si se pide una prueba concreta, solo esa"


STORE = '''import sqlite3


class Almacen:
    def __init__(self, ruta="tareas.db"):
        self.conn = sqlite3.connect(ruta)
        self.conn.execute("CREATE TABLE IF NOT EXISTS tareas (titulo TEXT UNIQUE)")

    def crear(self, titulo):
        self.conn.execute("INSERT INTO tareas VALUES (?)", (titulo,))
        self.conn.commit()

    def total(self):
        return self.conn.execute("SELECT count(*) FROM tareas").fetchone()[0]
'''
FUNCTIONS = '''import sqlite3
from pathlib import Path

RUTA = Path(__file__).parent / "tareas.db"
siguiente = 1


def preparar():
    with sqlite3.connect(RUTA) as c:
        c.execute("CREATE TABLE IF NOT EXISTS tareas (titulo TEXT UNIQUE)")


def crear(titulo):
    global siguiente
    siguiente += 1
    with sqlite3.connect(RUTA) as c:
        c.execute("INSERT INTO tareas VALUES (?)", (titulo,))


def total():
    with sqlite3.connect(RUTA) as c:
        return c.execute("SELECT count(*) FROM tareas").fetchone()[0]
'''
WEB_OVER_STORE = '''from http.server import BaseHTTPRequestHandler
from datos import Almacen


class Web(BaseHTTPRequestHandler):
    db = Almacen()

    def do_GET(self):
        if self.path == "/api/total":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(str(self.db.total()).encode())
'''
TWICE = "\n\n@pytest.mark.parametrize('vez', [1, 2])\ndef test_cada_vez_vacio(vez{extra}):\n    {use}.crear('pan')\n    assert {use}.total() == 1\n"


@pytest.mark.parametrize(
    ("files", "own", "use", "extra"),
    [
        ({"datos.py": STORE}, "return datos.Almacen(ruta=str(tmp_path / \"prueba.db\"))", "base_vacia", ", base_vacia"),
        ({"tareas.py": FUNCTIONS}, "monkeypatch.setattr(tareas, \"RUTA\", tmp_path / \"prueba.db\")\n    tareas.preparar()\n    monkeypatch.setattr(tareas, \"siguiente\", 1)", "tareas", ""),
        ({"tareas.py": FUNCTIONS.replace("(RUTA)", '("tareas.db")')}, "monkeypatch.chdir(tmp_path)", "tareas", ""),
        ({"datos.py": STORE, "web.py": WEB_OVER_STORE}, "monkeypatch.setattr(web.Web, \"db\", datos.Almacen(ruta=str(tmp_path / \"prueba.db\")))", "web.Web.db", ""),
    ],
)
async def test_el_principio_de_las_pruebas_se_da_hecho_y_funciona(ready, files, own, use, extra):
    ctx = context(ready, run_id=run_row(ready))
    for path, content in files.items():
        said = (await ready.executor.execute(call("files_write", path=path, content=content), ctx)).text
    assert own in said, said
    begins = said[said.index("import pytest"):]
    await ready.executor.execute(call("files_write", path="test_todo.py", content=begins + TWICE.format(use=use, extra=extra)), ctx)
    text = (await ready.executor.execute(call("tests_run"), ctx)).text
    assert text.startswith("TODAS LAS PRUEBAS PASAN"), begins + text


async def test_cada_ronda_de_pruebas_empieza_de_cero(ready):
    """Lo que dejaba una ronda en la base de datos rompía la siguiente, y acababa en lo que se entregaba."""
    ctx = context(ready, run_id=run_row(ready))
    root = ctx.workspace.root
    (root / "ejemplo.txt").write_text("pan")
    shared = "from datos import Almacen\n\n\ndef test_crear():\n    a = Almacen()\n    a.crear(open('ejemplo.txt').read())\n    assert a.total() == 1\n"
    for path, content in {"datos.py": STORE, "test_datos.py": shared}.items():
        await ready.executor.execute(call("files_write", path=path, content=content), ctx)
    for order in (call("tests_run"), call("tests_run", path="test_datos.py"), call("shell_run", command="pytest test_datos.py")):
        said = (await ready.executor.execute(order, ctx)).text
        assert said.startswith("TODAS LAS PRUEBAS PASAN: 1"), said
    assert not (root / "tareas.db").exists() and not list((root / ".tmp").glob("pruebas-*"))

    twice = shared + shared.split("\n\n\n")[1].replace("test_crear", "test_otra_vez")
    await ready.executor.execute(call("files_write", path="test_datos.py", content=twice), ctx)
    said = (await ready.executor.execute(call("tests_run"), ctx)).text
    assert "UNIQUE constraint failed" in said and str(root) not in said, "sin rutas de la copia"
    assert "se estorban" in said and "return datos.Almacen(ruta=" in said


async def test_las_pruebas_de_una_web_funcionan_tambien_fuera(ready, tmp_path):
    ctx = context(ready, run_id=run_row(ready))
    for path, content in {"web.py": SERVER, "test_web.py": SERVER_TESTS}.items():
        await ready.executor.execute(call("files_write", path=path, content=content), ctx)
    beside = ctx.workspace.root / "probar_web.py"
    assert "Respuesta" in beside.read_text()
    await ready.executor.execute(call("tests_run"), ctx)
    assert "probar_web.py" not in [Path(a["path"]).name for a in ready.artifacts.list(run_id=ctx.run_id)], "no es trabajo del agente"


async def test_si_tu_proyecto_ya_usa_esa_biblioteca_se_respeta(ready):
    ctx = context(ready, run_id=run_row(ready))
    (ctx.workspace.root / "requirements.txt").write_text("Flask>=3\n")
    done = await ready.executor.execute(call("files_write", path="rutas.py", content="from flask import Blueprint\n"), ctx)
    assert "ATENCIÓN" not in done.text


async def test_cancelar_mata_el_proceso(ready):
    job = asyncio.create_task(python(ready, "import time\ntime.sleep(60)", timeout_s=100))
    await asyncio.sleep(1)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    await asyncio.sleep(0.3)
    assert not subprocess.run(["/usr/bin/pgrep", "-f", str(ready.config.workspaces_dir)], capture_output=True).stdout
