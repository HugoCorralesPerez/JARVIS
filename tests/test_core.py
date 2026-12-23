"""Núcleo: base de datos, ajustes, censura de secretos y sucesos."""

import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

from jarvis.core import awake
from jarvis.core.db import Database
from jarvis.core.errors import Invalid
from jarvis.core.redact import find_secrets, is_sensitive, redact, redact_data
from jarvis.core.util import amount, clip, new_id, now_iso, one_line, parse_iso, plain, slugify


def test_transaccion_se_deshace_entera_si_algo_falla(jarvis):
    db = jarvis.db
    before = db.value("SELECT COUNT(*) FROM notifications")
    with pytest.raises(RuntimeError), db.tx():
        jarvis.notifier.send("Primero")
        with db.tx():
            jarvis.notifier.send("Segundo")
        raise RuntimeError
    assert db.value("SELECT COUNT(*) FROM notifications") == before


def test_migrar_dos_veces_no_cambia_nada_y_la_copia_es_legible(jarvis, tmp_path):
    assert jarvis.db.migrate() == []
    assert jarvis.db.integrity()
    jarvis.settings.update("general", {"user_name": "Ada"})
    copy = jarvis.db.backup(tmp_path / "copias")
    assert copy.stat().st_mode & 0o777 == 0o600
    restored = Database(copy)
    assert "Ada" in restored.value("SELECT value FROM settings WHERE key = 'general'")
    restored.close()


def test_solo_se_conservan_las_ultimas_copias(jarvis, tmp_path):
    for _ in range(5):
        jarvis.db.backup(tmp_path / "c", keep=3)
    assert len(list((tmp_path / "c").glob("*.db"))) == 3


def test_los_nombres_de_columna_no_admiten_sql(jarvis):
    with pytest.raises(ValueError):
        jarvis.db.insert("settings", {"key) VALUES ('x'); DROP TABLE settings; --": 1})


def test_la_carpeta_de_datos_es_privada(jarvis):
    assert jarvis.config.data_dir.stat().st_mode & 0o777 == 0o700
    assert jarvis.config.db_path.stat().st_mode & 0o777 == 0o600


def test_ajustes_se_validan_y_persisten(jarvis):
    jarvis.settings.update("autonomy", {"max_minutes": 12})
    jarvis.settings.reload()
    assert jarvis.settings.autonomy.max_minutes == 12
    with pytest.raises(Invalid):
        jarvis.settings.update("autonomy", {"max_minutes": 0})
    with pytest.raises(Invalid):
        jarvis.settings.update("autonomy", {"inventado": 1})


@pytest.mark.parametrize("level", ["2", "4"])
def test_ningun_ajuste_puede_quitar_la_confirmacion_en_niveles_criticos(jarvis, level):
    with pytest.raises(Invalid, match="siempre exige confirmación"):
        jarvis.settings.update("permissions", {"levels": {level: "auto"}})


def battery(monkeypatch, percent: int, plugged: bool) -> None:
    monkeypatch.setattr(awake.psutil, "sensors_battery", lambda: SimpleNamespace(percent=percent, power_plugged=plugged))


def test_el_mac_no_se_duerme_mientras_hay_trabajo(jarvis, monkeypatch):
    """Una misión lanzada antes de irte se quedaba a medias en cuanto el Mac se dormía."""
    battery(monkeypatch, 80, False)
    keeper = awake.Awake(jarvis.settings)
    with keeper.during("una"):
        with keeper.during("otra"):
            process = keeper._process
        assert keeper.active and keeper._process is process, "queda un trabajo, y con un solo programa basta"
        held = subprocess.run(["/usr/bin/pmset", "-g", "assertions"], capture_output=True, text=True).stdout
        assert any(f"pid {process.pid}(" in line and "PreventUserIdleSystemSleep" in line for line in held.splitlines()), held
    assert not keeper.active and process.poll() is not None, "al terminar no queda nada suelto"
    jarvis.settings.update("autonomy", {"keep_awake": False})
    with keeper.during("una"):
        assert not keeper.active


@pytest.mark.parametrize(("percent", "plugged", "holds"), [(10, False, False), (10, True, True), (20, False, True)])
def test_con_poca_bateria_manda_la_bateria(jarvis, monkeypatch, percent, plugged, holds):
    battery(monkeypatch, 80, False)
    keeper = awake.Awake(jarvis.settings)
    keeper.hold("misión")
    battery(monkeypatch, percent, plugged)
    keeper.hold("misión")  # cada paso de una misión lo vuelve a pedir
    assert keeper.active is holds
    keeper.close()
    assert not keeper.active


def test_el_registro_nombra_los_ajustes_como_la_interfaz(jarvis):
    """Decía «Ajustes de autonomy modificados: keep_awake»."""
    from jarvis.core.settings import SECTIONS, TITLES

    assert SECTIONS.keys() == TITLES.keys()
    jarvis.settings.update("autonomy", {"max_attempts": 3})
    last = jarvis.db.one("SELECT message, data FROM events WHERE type = 'settings.updated' ORDER BY id DESC LIMIT 1")
    assert last["message"] == "Ajustes cambiados: Autonomía" and "max_attempts" in last["data"], "qué cambió queda en el detalle"


def test_el_registro_se_lee_sin_nombres_internos(jarvis):
    from jarvis.projects.service import PARTS, ProjectIn

    assert PARTS.keys() == ProjectIn.model_fields.keys()
    project = jarvis.projects.create(ProjectIn(name="Mudanza"))
    jarvis.projects.update(project["id"], {"due_date": "2030-01-01", "description": "Cajas"})
    assert jarvis.db.value("SELECT message FROM events ORDER BY id DESC LIMIT 1") == "Proyecto «Mudanza»: cambios en la descripción, la fecha de fin"
    assert [amount(n, "tarea") for n in (0, 1, 2)] == ["0 tareas", "1 tarea", "2 tareas"]


def test_un_ajuste_corrupto_no_impide_arrancar(jarvis):
    jarvis.db.execute("INSERT OR REPLACE INTO settings VALUES ('permissions', '{\"levels\": {\"4\": \"auto\"}}', ?)", (now_iso(),))
    jarvis.settings.reload()
    assert jarvis.settings.permissions.levels["4"] == "ask"
    assert jarvis.db.one("SELECT * FROM events WHERE type = 'settings.reset'")


# Se montan por partes para que ningún analizador de secretos confunda este archivo con una fuga real.
FAKE = {
    "openai": "sk-" + "proj-" + "a1B2c3D4" * 4,
    "github": "ghp_" + "Z9y8X7w6" * 4,
    "aws": "AKIA" + "ABCDEFGH12345678",
    "tarjeta": "4111 1111 1111 1111",
    "iban": "ES91 2100 0418 4502 0005 1332",
    "clave": "mi contraseña es " + "Tr3s.Gatos",
    "url": "postgres://ana:" + "secreta123" + "@servidor/db",
}


@pytest.mark.parametrize("name", FAKE)
def test_detecta_y_oculta_secretos(name):
    text = f"Apunta esto: {FAKE[name]} gracias"
    assert find_secrets(text), name
    if name != "iban":
        hidden = redact(text)
        assert FAKE[name].split()[-1].split("@")[0].split(":")[-1] not in hidden, hidden


@pytest.mark.parametrize(
    ("before", "value", "after"),
    [
        ("Mi contraseña del banco es ", "Horno-" + "2026-seguro", ""),
        ("La contraseña de la tienda en línea es ", "gati" + "to", ", no la pierdas"),
        ("my password for the shop is ", "blue" + "Kiln7", ""),
        ("La clave del wifi de casa es ", "Taller" + "2026", "."),
        ("El PIN de la tarjeta es ", "48" + "21", "."),
        ("El CVV es ", "7" + "41", ""),
        ("La clave de la alarma: ", "90" + "3144", ""),
        ("Usuario ana, contraseña ", "Barro" + "77x", ""),
        ("Uso ", "Barro" + "77x", " como contraseña del correo"),
        ("", "Barro" + "77x", " es mi clave"),
        ("El código de acceso del taller es ", "55" + "120", ""),
    ],
)
def test_reconoce_contrasenas_escritas_en_una_frase(before, value, after):
    text = before + value + after
    assert find_secrets(text) == ["contraseña"]
    assert value not in redact(text)
    assert redact(text).startswith(before)


@pytest.mark.parametrize(
    "text",
    [
        "La clave del éxito es trabajar en equipo",
        "La clave es empezar por el catálogo",
        "La clave del trimestre es llegar a 1200 ventas",
        "La clave de este mes es 1200 euros de margen",
        "Quiere un gestor de contraseñas gratuito",
        "La contraseña debe tener al menos 12 caracteres",
        "Cambia sus contraseñas cada 90 días",
        "El token de diseño principal es violeta",
        "Las reuniones de revisión son los martes a las 10:00",
        "El pedido PED-2026-118 llega el lunes",
    ],
)
def test_hablar_de_claves_no_es_escribirlas(text):
    assert find_secrets(text) == []
    assert redact(text) == text


def test_no_confunde_texto_normal_con_secretos():
    for text in ("El token de la sesión caduca en 5 minutos", "Reunión el 12/03/2026 a las 10:30", "Pedido 1234567890123 enviado", "Mi clave para concentrarme es el silencio"):
        assert redact(text) == text, text


def test_oculta_secretos_en_estructuras_anidadas():
    assert FAKE["github"] not in str(redact_data({"a": [{"b": FAKE["github"]}]}))


def test_temas_sensibles():
    assert is_sensitive("Me han diagnosticado diabetes")
    assert not is_sensitive("Prefiero el café sin azúcar")


def test_los_sucesos_se_guardan_sin_secretos(jarvis):
    jarvis.bus.emit("prueba.uno", f"Clave {FAKE['openai']}", data={"x": FAKE["aws"]})
    row = jarvis.db.one("SELECT * FROM events WHERE type = 'prueba.uno'")
    assert FAKE["openai"] not in row["message"] and FAKE["aws"] not in row["data"]


def test_utilidades():
    ids = [new_id("x") for _ in range(50)]
    assert len(set(ids)) == 50
    assert slugify("Año Nuevo: ¡plan!") == "ano-nuevo-plan"
    assert len(clip("a" * 1000, 100)) <= 101
    assert parse_iso(now_iso()).tzinfo


def test_sqlite_tiene_borrado_seguro(jarvis):
    assert jarvis.db.value("PRAGMA secure_delete") == 1
    assert sqlite3.sqlite_version_info >= (3, 44)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("El informe está en **informe.md** y la suma es *5050* [1].", "El informe está en informe.md y la suma es 5050."),
        ("## Conclusión\n\nUsa `plan_de_ventas.md` y [la guía](https://ejemplo.es/a)", "Conclusión Usa plan_de_ventas.md y la guía"),
        ("2 * 3 * 4 = 24 y a**b", "2 * 3 * 4 = 24 y a**b"),
    ],
)
def test_los_resumenes_no_llevan_marcas_de_markdown(text, expected):
    assert one_line(plain(text)) == expected
