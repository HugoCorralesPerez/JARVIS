"""La documentación no puede contradecir al programa."""

import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]


def test_la_referencia_esta_al_dia():
    result = subprocess.run([sys.executable, ROOT / "scripts" / "gen_docs.py", "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_estan_todos_los_documentos_pedidos():
    names = {p.name for p in PAGES}
    assert names >= {"README.md", "ARCHITECTURE.md", "ROADMAP.md", "AGENTS.md", "MEMORY_SYSTEM.md", "AUTOMATIONS.md", "SECURITY.md", "API.md",
                     "INSTALLATION.md", "TESTING.md", "CHANGELOG.md", "PROJECT_STATUS.md"}


def anchor(title: str) -> str:
    """El ancla que GitHub da a un título."""
    text = re.sub(r"[`*]", "", title).strip().lower()
    return re.sub(r"[^\w\- ]", "", unicodedata.normalize("NFC", text)).replace(" ", "-")


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_los_enlaces_llevan_a_algun_sitio(page):
    text = re.sub(r"```.*?```|`[^`\n]*`", "", page.read_text(), flags=re.S)
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if target.startswith(("http://", "https://")):
            continue
        name, _, fragment = target.partition("#")
        path = (page.parent / name).resolve() if name else page
        assert path.exists(), f"{page.name} enlaza a {target}, que no existe"
        if fragment and path.suffix == ".md":
            titles = {anchor(t) for t in re.findall(r"^#+ (.+)$", path.read_text(), flags=re.M)}
            assert fragment in titles, f"{page.name} enlaza a la sección {target}, que no existe"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_los_archivos_que_nombra_existen(page):
    """`tests/algo.py`, `core/redact.py`…: si se renombra un archivo, la documentación se entera."""
    source = [p.relative_to(ROOT).as_posix() for folder in ("backend/jarvis", "frontend/src", "frontend/e2e", "scripts", "tests", "docs") for p in (ROOT / folder).rglob("*")]
    for name in re.findall(r"`((?:[\w.-]+/)+[\w.-]+\.(?:py|tsx?|sh|sql|css|md))`", page.read_text()):
        assert any(s == name or s.endswith("/" + name) for s in source) or "lo_que_sea" in name, f"{page.name} nombra {name}, que no existe"
