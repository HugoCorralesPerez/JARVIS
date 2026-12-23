"""El comando ./jarvis de verdad: arranca, se cierra bien, copia y recupera, en un puerto y una carpeta propios."""

import os
import plistlib
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def launcher(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "JARVIS_PORT": str(port), "JARVIS_DATA_DIR": str(tmp_path / "data"), "JARVIS_MANAGE_OLLAMA": "0",
           "JARVIS_OLLAMA_URL": "http://127.0.0.1:9"}

    def run(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([ROOT / "jarvis", *arguments], env=env, capture_output=True, text=True, timeout=60)

    run.url, run.data, run.env = f"http://127.0.0.1:{port}", tmp_path / "data", env
    yield run
    run("stop")


def session(launcher) -> httpx.Client:
    key = (launcher.data / "session.key").read_text().strip()
    return httpx.Client(base_url=launcher.url, headers={"Authorization": f"Bearer {key}"})


def test_ciclo_completo(launcher):
    assert launcher("status").returncode == 3
    started = launcher("start", "--sin-abrir")
    assert started.returncode == 0, started.stdout + started.stderr
    assert "ya estaba en marcha" in launcher("start", "--sin-abrir").stdout
    with session(launcher) as api:
        api.post("/api/projects", json={"name": "Antes de la copia"}).raise_for_status()
        api.post("/api/documents", files={"files": ("nota.md", b"# Nota\n\ncontenido original")}).raise_for_status()
        copied = launcher("backup")
        archive = re.search(r"(/\S+\.tar\.gz)", copied.stdout).group(1)
        try:
            api.post("/api/projects", json={"name": "Posterior a la copia"}).raise_for_status()
            assert "Antes hay que pararlo" in launcher("restore", archive).stderr
            assert "En marcha" in launcher("status").stdout
            began = time.monotonic()
            assert launcher("stop").returncode == 0 and time.monotonic() - began < 8
            restored = launcher("restore", archive)
            assert restored.returncode == 0, restored.stdout + restored.stderr
            safety = re.search(r"(/\S+\.tar\.gz)", restored.stdout).group(1)
            assert launcher("start", "--sin-abrir").returncode == 0
            with session(launcher) as again:
                assert [p["name"] for p in again.get("/api/projects").json()] == ["Antes de la copia"]
                document = again.get("/api/documents").json()["items"][0]["id"]
                assert "contenido original" in again.get(f"/api/documents/{document}/file").text
        finally:
            Path(archive).unlink(missing_ok=True)
            if "safety" in locals():
                Path(safety).unlink(missing_ok=True)


def test_dos_jarvis_no_comparten_datos(launcher):
    assert launcher("start", "--sin-abrir").returncode == 0
    second = subprocess.run([ROOT / "backend/.venv/bin/python", "-m", "jarvis"], env={**launcher.env, "JARVIS_PORT": "1"}, capture_output=True, text=True, timeout=30)
    assert second.returncode == 1 and "ya está en marcha" in second.stderr


def test_una_copia_estropeada_no_cambia_nada(launcher, tmp_path):
    broken = tmp_path / "rota.db"
    broken.write_bytes(b"esto no es una base de datos" * 100)
    result = launcher("restore", str(broken))
    assert result.returncode == 1 and "no se ha cambiado nada" in result.stdout


def test_si_la_carpeta_se_ha_movido_dice_como_arreglarlo(tmp_path):
    copy = tmp_path / "Mi JARVIS"
    (copy / "backend/.venv/bin").mkdir(parents=True)
    shutil.copy(ROOT / "jarvis", copy)

    def start() -> str:
        done = subprocess.run([copy / "jarvis", "start", "--sin-abrir"], env={**os.environ, "JARVIS_PORT": "9"}, capture_output=True, text=True, timeout=30)
        assert done.returncode == 1
        return done.stderr

    assert "no está instalado todavía" in start()
    (copy / "backend/.venv/bin/python").symlink_to(tmp_path / "sitio anterior/python")
    assert "se ha movido" in start() and "./jarvis setup" in start()


def test_desde_el_icono_tambien_encuentra_node(launcher):
    """El Finder arranca los programas con un PATH mínimo, sin Homebrew ni Node."""
    if not any(Path(folder, "node").exists() for folder in ("/usr/local/bin", "/opt/homebrew/bin")):
        pytest.skip("Node no está instalado en su sitio habitual")
    launcher.env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    assert launcher("start", "--sin-abrir").returncode == 0
    process = (launcher.data / "jarvis.lock").read_text().strip()
    path = re.search(r"PATH=(\S+)", subprocess.run(["ps", "eww", "-p", process, "-o", "command="], capture_output=True, text=True).stdout).group(1)
    assert shutil.which("node", path=path)


def test_el_icono_se_monta_para_esta_carpeta(tmp_path):
    def build() -> Path:
        done = subprocess.run([ROOT / "scripts/app.sh", tmp_path], capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        return tmp_path / "JARVIS.app"

    app = build()
    note = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    assert note["JARVISFolder"] == str(ROOT) and "Settings" in note["NSDesktopFolderUsageDescription"]
    assert (app / "Contents/Resources/JARVIS.icns").exists()
    assert subprocess.run(["codesign", "--verify", app]).returncode == 0
    made = (app / "Contents/MacOS/JARVIS").stat().st_mtime_ns
    assert (build() / "Contents/MacOS/JARVIS").stat().st_mtime_ns == made, "sin cambios no se rehace: macOS volvería a pedir el permiso"


@pytest.mark.live
def test_el_icono_abre_y_cierra(launcher):
    """Como un doble clic, y luego «Salir». Aparece unos segundos en el Dock: por eso solo va con --real."""
    values = [part for name in ("JARVIS_PORT", "JARVIS_DATA_DIR", "JARVIS_MANAGE_OLLAMA", "JARVIS_OLLAMA_URL") for part in ("--env", f"{name}={launcher.env[name]}")]
    before = icons()
    subprocess.run(["open", "-n", "-g", *values, ROOT / "JARVIS.app", "--args", "--sin-abrir"], check=True)
    assert wait(lambda: launcher("status").returncode == 0, 60), "no ha arrancado"
    (mine,) = icons() - before
    icons(f"a.processIdentifier === {mine} && a.terminate")
    assert wait(lambda: mine not in icons(), 40), "el icono sigue"
    assert launcher("status").returncode == 3, "al salir se cierra JARVIS"


def icons(action: str = "") -> set[int]:
    """Los JARVIS.app abiertos. Con `action`, además, lo que se hace con cada uno."""
    code = f"""ObjC.import('AppKit'); const all = $.NSRunningApplication.runningApplicationsWithBundleIdentifier('local.jarvis');
    Array.from({{length: all.count}}, (_, i) => {{ const a = all.objectAtIndex(i); {action}; return a.processIdentifier }}).join(' ')"""
    return {int(n) for n in subprocess.run(["osascript", "-l", "JavaScript", "-e", code], capture_output=True, text=True, check=True).stdout.split()}


def wait(ready, seconds: float) -> bool:
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if ready():
            return True
        time.sleep(0.25)
    return False


def test_ayuda_y_ordenes_desconocidas(launcher):
    assert "setup" in launcher().stdout
    assert launcher("volar").returncode == 1


def test_se_cierra_a_tiempo_con_una_ventana_abierta(launcher):
    """Una pestaña olvidada mantiene viva la conexión en directo: no puede impedir ni retrasar el apagado."""
    from websockets.sync.client import connect

    assert launcher("start", "--sin-abrir").returncode == 0
    key = (launcher.data / "session.key").read_text().strip()
    with connect(launcher.url.replace("http", "ws") + "/api/ws", additional_headers={"Cookie": f"jarvis_session={key}"}, origin=launcher.url) as window:
        began = time.monotonic()
        assert launcher("stop").returncode == 0
        assert time.monotonic() - began < 8
        with pytest.raises(Exception, match=r"1001|1012|1006|clos"):
            for _ in range(200):
                window.recv(timeout=2)
    assert launcher("status").returncode == 3
    log = (launcher.data / "logs" / "server.log")
    assert not log.exists() or "Traceback" not in log.read_text()
