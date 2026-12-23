"""Permisos: niveles, confirmación humana ligada a la acción exacta, límites de disco y registro."""

import asyncio

import pytest
from conftest import approval, call, context, run_row

from jarvis.core.util import iso, utcnow


async def test_nivel_1_crea_sin_preguntar_y_queda_registrado(jarvis):
    ctx = context(jarvis)
    done = await jarvis.executor.execute(call("files_write", path="hola.txt", content="Hola"), ctx)
    assert done.ok and (ctx.workspace.root / "hola.txt").read_text() == "Hola"
    row = jarvis.db.one("SELECT * FROM tool_calls WHERE id = ?", (done.call_id,))
    assert (row["status"], row["level"], row["agent_id"]) == ("ok", 1, "coder")


async def test_si_lo_pides_macos_avisa_de_que_espera_tu_permiso(jarvis, monkeypatch):
    shown = []
    monkeypatch.setattr("jarvis.core.notifications.subprocess.Popen", lambda order, **_: shown.append(order[-2:]))
    ctx = context(jarvis, run_id=run_row(jarvis))
    (ctx.workspace.root / "a.txt").write_text("original")

    async def ask(text: str, yes: bool):
        job = asyncio.create_task(jarvis.executor.execute(call("files_write", path="a.txt", content=text), ctx))
        jarvis.approvals.decide((await approval(jarvis))["id"], yes)
        await job

    await ask("uno", False)
    assert shown == []  # apagado de fábrica
    jarvis.settings.update("general", {"notify_desktop": True})
    await ask("dos", False)
    assert len(shown) == 1 and shown[0][0] == "Necesita tu permiso" and "a.txt" in shown[0][1]
    assert jarvis.db.value("SELECT COUNT(*) FROM notifications") == 0  # la interfaz ya lo enseña: no se repite en Avisos
    jarvis.notifier.send("Trabajo terminado", "Listo")
    assert shown[1:] == [["Trabajo terminado", "Listo"]]


async def test_modificar_lo_ajeno_exige_confirmacion_y_respeta_el_no(jarvis):
    ctx = context(jarvis)
    target = ctx.workspace.root / "importante.txt"
    target.write_text("original")
    job = asyncio.create_task(jarvis.executor.execute(call("files_write", path="importante.txt", content="cambiado"), ctx))
    ask = await approval(jarvis)
    assert ask["level"] == 2 and "-original" in ask["preview"]["diff"] and "+cambiado" in ask["preview"]["diff"]
    assert target.read_text() == "original"
    jarvis.approvals.decide(ask["id"], False, note="Déjalo como está")
    done = await job
    assert done.status == "denied" and "Déjalo como está" in done.text and target.read_text() == "original"
    said = jarvis.db.value("SELECT message FROM events WHERE type = 'tool.denied' ORDER BY id DESC LIMIT 1")
    assert said.startswith("No lo has autorizado: ") and "_" not in said and "busca otra vía" not in said, "eso es para el agente, no para ti"


async def test_modificar_tras_el_si(jarvis):
    ctx = context(jarvis)
    target = ctx.workspace.root / "importante.txt"
    target.write_text("original")
    job = asyncio.create_task(jarvis.executor.execute(call("files_edit", path="importante.txt", find="original", replace="nuevo"), ctx))
    jarvis.approvals.decide((await approval(jarvis))["id"], True)
    assert (await job).ok and target.read_text() == "nuevo"


async def test_lo_que_creo_la_propia_mision_se_puede_corregir_sin_preguntar(jarvis):
    ctx = context(jarvis, run_id=run_row(jarvis))
    await jarvis.executor.execute(call("files_write", path="a.py", content="x = 1\n"), ctx)
    done = await jarvis.executor.execute(call("files_edit", path="a.py", find="1", replace="2"), ctx)
    assert done.ok and not jarvis.approvals.list("pending")


CODE = """def total(lineas):
    suma = 0
    for linea in lineas:
        if linea:
            suma += float(linea)
    return suma
"""


@pytest.mark.parametrize(
    "find, replace, expected",
    [
        # Copiado sin el sangrado, como hacen los modelos pequeños
        ("if linea:\n    suma += float(linea)", "if linea.strip():\n    suma += int(linea)", "        if linea.strip():\n            suma += int(linea)\n    return suma"),
        ("suma += float(linea)", "suma += 1", "            suma += 1\n"),
        # Con más sangrado del que tiene
        ("            for linea in lineas:\n                if linea:", "            for x in lineas:\n\n                if x:", "    for x in lineas:\n\n        if x:\n"),
        # Con tabuladores, o con espacios al final
        ("\tsuma = 0  \n\tfor linea in lineas:", "\tsuma = 1\n\tfor linea in lineas:", "    suma = 1\n    for linea in lineas:\n"),
        # La primera línea sin sangrado y las demás con el suyo
        ("if linea:\n            suma += float(linea)", "if linea != ';':\n            suma += int(linea)", "        if linea != ';':\n            suma += int(linea)\n    return"),
        # Una línea por varias, dadas sin sangrado
        ("suma += float(linea)", "valor = float(linea)\nsuma += valor", "            valor = float(linea)\n            suma += valor\n    return"),
        ("float(linea)", "(\nfloat(linea)\n)", "            suma += (\nfloat(linea)\n)\n"),
        # Quitar líneas enteras no deja restos
        ("if linea:\n            suma += float(linea)\n", "pass", "    for linea in lineas:\n        pass\n    return"),
        ("    suma = 0\n", "", "def total(lineas):\n    for linea"),
        # Añadir detrás algo que va fuera de la función
        ("return suma", "return suma\n\n\ndef otra():\n    return 1\n\n\ndef mas(lineas):\n    suma = 2\n    return suma", "    return suma\n\n\ndef otra():\n    return 1\n"),
    ],
)
async def test_un_cambio_vale_aunque_los_espacios_no_coincidan(jarvis, find, replace, expected):
    ctx = context(jarvis, run_id=run_row(jarvis))
    await jarvis.executor.execute(call("files_write", path="a.py", content=CODE), ctx)
    done = await jarvis.executor.execute(call("files_edit", path="a.py", find=find, replace=replace), ctx)
    text = (ctx.workspace.root / "a.py").read_text()
    assert done.ok and expected in text and text.endswith("    return suma\n"), text


async def test_si_el_fragmento_no_esta_se_ensena_lo_que_hay_y_no_se_toca_nada(jarvis):
    ctx = context(jarvis, run_id=run_row(jarvis))
    await jarvis.executor.execute(call("files_write", path="a.py", content=CODE), ctx)
    close = await jarvis.executor.execute(call("files_edit", path="a.py", find="if linea != '':\n    suma += float(linea)", replace="x"), ctx)
    assert close.status == "error" and "Líneas 4 a 5" in close.text and "        if linea:\n            suma += float(linea)" in close.text
    far = await jarvis.executor.execute(call("files_edit", path="a.py", find="import requests", replace="x"), ctx)
    assert far.status == "error" and "Líneas 1 a 6" in far.text and "return suma" in far.text
    twice = await jarvis.executor.execute(call("files_edit", path="a.py", find="linea", replace="x"), ctx)
    assert twice.status == "error" and "veces" in twice.text
    assert (ctx.workspace.root / "a.py").read_text() == CODE


async def test_un_error_de_sintaxis_se_dice_al_escribir(jarvis):
    ctx = context(jarvis, run_id=run_row(jarvis))
    broken = await jarvis.executor.execute(call("files_write", path="a.py", content="try:\nx = 1\n"), ctx)
    assert broken.ok and "no es Python válido. Línea 2" in broken.text
    fixed = await jarvis.executor.execute(call("files_edit", path="a.py", find="try:\n", replace=""), ctx)
    assert fixed.ok and "ATENCIÓN" not in fixed.text
    data = await jarvis.executor.execute(call("files_write", path="a.json", content='{"a": }'), ctx)
    assert data.ok and "no se puede leer como json" in data.text
    fine = await jarvis.executor.execute(call("files_write", path="b.py", content="print('\\d')\n" + "x = " + "(" * 50 + "1" + ")" * 50 + "\n"), ctx)
    assert fine.ok and "ATENCIÓN" not in fine.text


async def test_si_el_archivo_cambia_mientras_decides_se_vuelve_a_preguntar(jarvis):
    ctx = context(jarvis)
    target = ctx.workspace.root / "doc.txt"
    target.write_text("uno")
    job = asyncio.create_task(jarvis.executor.execute(call("files_write", path="doc.txt", content="tres"), ctx))
    first = await approval(jarvis)
    target.write_text("dos")  # cambia por debajo, después de que lo vieras
    jarvis.approvals.decide(first["id"], True)
    second = await approval(jarvis)
    assert second["id"] != first["id"] and "-dos" in second["preview"]["diff"] and target.read_text() == "dos"
    jarvis.approvals.decide(second["id"], False)
    assert (await job).status == "denied"


async def test_un_agente_solo_usa_sus_herramientas(jarvis):
    done = await jarvis.executor.execute(call("code_run", code="print(1)"), context(jarvis, "manager"))
    assert done.status == "denied" and "no tiene asignada" in done.text


async def test_el_nivel_maximo_del_agente_es_un_techo(jarvis):
    done = await jarvis.executor.execute(call("code_run", code="print(1)"), context(jarvis, "coder", level=1))
    assert done.status == "denied" and "llega al 1" in done.text


async def test_nivel_denegado_por_ajustes(jarvis):
    jarvis.settings.update("permissions", {"levels": {"3": "deny"}})
    done = await jarvis.executor.execute(call("code_run", code="print(1)"), context(jarvis))
    assert done.status == "denied"


async def test_integracion_apagada_bloquea_la_web_aunque_haya_nivel(jarvis):
    done = await jarvis.executor.execute(call("web_read", url="https://example.com"), context(jarvis, "researcher"))
    assert done.status == "denied" and "integración" in done.text


async def test_ni_preautorizada_se_salta_la_confirmacion_una_accion_externa(jarvis):
    jarvis.settings.update("integrations", {"web": True})
    ctx = context(jarvis, "researcher", preauthorized=True)
    job = asyncio.create_task(jarvis.executor.execute(call("web_read", url="https://example.com/x"), ctx))
    ask = await approval(jarvis)
    assert ask["level"] == 4 and ask["preview"]["target"] == "example.com"
    jarvis.approvals.decide(ask["id"], False)
    assert (await job).status == "denied"


async def test_permiso_para_toda_la_mision_vale_solo_para_esa_mision_y_destino(jarvis, monkeypatch):
    jarvis.settings.update("integrations", {"web": True})

    async def fake(url, **_):
        return url, "text/plain", b"contenido de la pagina"

    monkeypatch.setattr("jarvis.tools.builtin.web.fetch", fake)
    ctx = context(jarvis, "researcher", run_id=run_row(jarvis))
    job = asyncio.create_task(jarvis.executor.execute(call("web_read", url="https://a.example/1"), ctx))
    jarvis.approvals.decide((await approval(jarvis))["id"], True, scope="run")
    assert (await job).ok
    assert (await jarvis.executor.execute(call("web_read", url="https://a.example/2"), ctx)).ok  # mismo sitio: ya autorizado
    other = asyncio.create_task(jarvis.executor.execute(call("web_read", url="https://b.example/"), ctx))
    ask = await approval(jarvis)
    assert ask["preview"]["target"] == "b.example"
    jarvis.approvals.decide(ask["id"], False)
    await other
    elsewhere = context(jarvis, "researcher", run_id=run_row(jarvis))
    again = asyncio.create_task(jarvis.executor.execute(call("web_read", url="https://a.example/3"), elsewhere))
    jarvis.approvals.decide((await approval(jarvis))["id"], False)
    assert (await again).status == "denied"


async def test_modificar_no_admite_permiso_general(jarvis):
    from jarvis.core.errors import Invalid

    ctx = context(jarvis, run_id=run_row(jarvis))
    (ctx.workspace.root / "a.txt").write_text("x")
    job = asyncio.create_task(jarvis.executor.execute(call("files_write", path="a.txt", content="y"), ctx))
    ask = await approval(jarvis)
    assert ask["scopes"] == ["once"]
    with pytest.raises(Invalid):
        jarvis.approvals.decide(ask["id"], True, scope="run")
    jarvis.approvals.decide(ask["id"], False)
    await job


async def test_una_autorizacion_no_se_resuelve_dos_veces_ni_se_reutiliza(jarvis):
    from jarvis.core.errors import Conflict

    ctx = context(jarvis)
    (ctx.workspace.root / "a.txt").write_text("x")
    order = call("files_edit", path="a.txt", find="x", replace="xx")
    job = asyncio.create_task(jarvis.executor.execute(order, ctx))
    ask = await approval(jarvis)
    jarvis.approvals.decide(ask["id"], True)
    with pytest.raises(Conflict):
        jarvis.approvals.decide(ask["id"], False)
    await job
    (ctx.workspace.root / "a.txt").write_text("x")
    second = asyncio.create_task(jarvis.executor.execute(order, ctx))
    fresh = await approval(jarvis)
    assert fresh["id"] != ask["id"]
    jarvis.approvals.decide(fresh["id"], False)
    await second


async def test_la_peticion_caduca_y_cuenta_como_no(jarvis):
    ctx = context(jarvis)
    (ctx.workspace.root / "a.txt").write_text("x")
    job = asyncio.create_task(jarvis.executor.execute(call("files_write", path="a.txt", content="y"), ctx))
    ask = await approval(jarvis)
    jarvis.db.execute("UPDATE approvals SET expires_at = ? WHERE id = ?", (iso(utcnow().replace(year=2020)), ask["id"]))
    assert jarvis.approvals.expire() == 1
    assert (await job).status == "denied" and (ctx.workspace.root / "a.txt").read_text() == "x"


@pytest.mark.parametrize("path", ["../fuera.txt", "/etc/hosts", "~/.ssh/config", "a/../../../x", "/tmp/x"])
async def test_no_se_escribe_fuera_del_espacio_de_trabajo(jarvis, path):
    done = await jarvis.executor.execute(call("files_write", path=path, content="x"), context(jarvis))
    assert done.status == "error" and done.code == "path_denied"


async def test_un_enlace_simbolico_no_abre_la_puerta(jarvis, tmp_path):
    outside = tmp_path / "secreto.txt"
    outside.write_text("no leer")
    ctx = context(jarvis)
    (ctx.workspace.root / "enlace").symlink_to(outside)
    (ctx.workspace.root / "carpeta").symlink_to(tmp_path)
    for order in (call("files_read", path="enlace"), call("files_read", path="carpeta/secreto.txt"), call("files_write", path="carpeta/nuevo.txt", content="x")):
        done = await jarvis.executor.execute(order, ctx)
        assert not done.ok and "no leer" not in done.text


async def test_buscar_y_listar_no_siguen_enlaces(jarvis, tmp_path):
    """Un programa aislado puede crear el enlace; quien busca es JARVIS, que no está aislado."""
    (tmp_path / "secreto.txt").write_text("numero de la caja: 4471")
    ctx = context(jarvis)
    (ctx.workspace.root / "apunte.txt").symlink_to(tmp_path / "secreto.txt")
    (ctx.workspace.root / "todo").symlink_to(tmp_path)
    (ctx.workspace.root / "real.txt").write_text("la caja está en el taller")
    found = await jarvis.executor.execute(call("files_search", text="caja"), ctx)
    assert "real.txt:1" in found.text and "4471" not in found.text
    listed = await jarvis.executor.execute(call("files_list"), ctx)
    assert listed.text.startswith("real.txt") and "apunte" not in listed.text


@pytest.mark.parametrize("trap", [".informe.md.parcial", ".tmp", ".papelera", "informes"])
async def test_un_enlace_preparado_no_desvia_la_escritura(jarvis, tmp_path, trap):
    outside = tmp_path / "personal"
    outside.mkdir()
    (outside / "perfil").write_text("intacto")
    jarvis.settings.update("permissions", {"levels": {"3": "auto"}})
    ctx = context(jarvis)
    root = ctx.workspace.root
    (root / trap).symlink_to(outside / "perfil" if trap.endswith(".parcial") else outside)
    await jarvis.executor.execute(call("files_write", path="informe.md", content="# Hola"), ctx)
    await jarvis.executor.execute(call("files_write", path="informes/a.md", content="# Hola"), ctx)
    await jarvis.executor.execute(call("code_run", code="print(1)"), ctx)
    job = asyncio.create_task(jarvis.executor.execute(call("files_delete", path="informe.md"), ctx))
    jarvis.approvals.decide((await approval(jarvis))["id"], True)
    assert (await job).ok
    assert [p.name for p in outside.iterdir()] == ["perfil"] and (outside / "perfil").read_text() == "intacto"


async def test_una_busqueda_imposible_se_corta_sin_parar_jarvis(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis.tools.builtin.files.SEARCH_S", 1.5)
    ctx = context(jarvis)
    (ctx.workspace.root / "a.txt").write_text("a" * 1500 + "!")
    job = asyncio.create_task(jarvis.executor.execute(call("files_search", text="(a+)+$"), ctx))
    beats = 0
    while not job.done():
        await asyncio.sleep(0.05)
        beats += 1
    assert beats > 15, "mientras busca, el resto de JARVIS tiene que seguir respondiendo"
    assert (await job).status == "error" and "más sencillo" in (await job).text


async def test_carpeta_autorizada_es_de_solo_lectura_y_sin_credenciales(jarvis, tmp_path):
    folder = tmp_path / "mis-docs"
    (folder / ".ssh").mkdir(parents=True)
    (folder / "nota.txt").write_text("legible")
    (folder / ".env").write_text("CLAVE=1")
    (folder / ".ssh" / "id_rsa").write_text("privada")
    jarvis.settings.update("permissions", {"read_folders": [str(folder)]})
    ctx = context(jarvis)
    assert (await jarvis.executor.execute(call("files_read", path=str(folder / "nota.txt")), ctx)).ok
    for name in (".env", ".ssh/id_rsa"):
        assert (await jarvis.executor.execute(call("files_read", path=str(folder / name)), ctx)).code == "path_protected"
    assert (await jarvis.executor.execute(call("files_write", path=str(folder / "nota.txt"), content="x"), ctx)).code == "path_denied"


async def test_los_datos_internos_no_se_leen_ni_autorizando_su_carpeta(jarvis):
    jarvis.settings.update("permissions", {"read_folders": [str(jarvis.config.data_dir.parent)]})
    done = await jarvis.executor.execute(call("files_read", path=str(jarvis.config.db_path)), context(jarvis))
    assert done.code == "path_protected"
    (jarvis.config.logs_dir / "x.log").write_text("dato interno")
    (jarvis.config.data_dir.parent / "fuera.txt").write_text("dato normal")
    found = await jarvis.executor.execute(call("files_search", text="dato", path=str(jarvis.config.data_dir.parent)), context(jarvis))
    assert "dato normal" in found.text and "dato interno" not in found.text


async def test_parametros_invalidos_y_herramienta_inexistente_se_explican(jarvis):
    ctx = context(jarvis)
    wrong = await jarvis.executor.execute(call("files_write", ruta="x"), ctx)
    assert wrong.code == "invalid_args" and "path" in wrong.text
    ghost = await jarvis.executor.execute(call("borrar_todo"), ctx)
    assert ghost.code == "unknown_tool" and "files_write" in ghost.text
    assert jarvis.db.value("SELECT COUNT(*) FROM tool_calls WHERE status = 'error'") == 2


async def test_los_argumentos_con_secretos_se_registran_ocultos(jarvis):
    token = "ghp_" + "Q1w2E3r4" * 4
    await jarvis.executor.execute(call("files_write", path="nota.txt", content=f"token {token}"), context(jarvis))
    assert token not in jarvis.db.value("SELECT args FROM tool_calls")


async def test_cada_herramienta_esta_bien_definida(jarvis):
    for tool in jarvis.tools.all():
        info = tool.describe()
        assert info["title"] and len(info["description"]) > 10 and 0 <= info["level"] <= 4, tool.name
        assert info["parameters"].get("type") == "object" and "$ref" not in str(info["parameters"]), tool.name
        if tool.level in (2, 3, 4):
            assert tool.preview, f"{tool.name} necesita mostrar lo que va a hacer"
        if tool.level == 2:
            assert "run" not in tool.scopes, f"{tool.name}: cada modificación se confirma por separado"
