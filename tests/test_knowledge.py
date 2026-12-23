"""Conocimiento: importar formatos reales, buscar, citar la página y mantener carpetas."""

import io
import zipfile

import pytest
from conftest import call, context

from jarvis.core.errors import Invalid, NotFound


def make_pdf(*pages: str) -> bytes:
    from reportlab.pdfgen.canvas import Canvas

    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    for text in pages:
        for i, line in enumerate(text.split("\n")):
            canvas.drawString(60, 780 - i * 16, line)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def make_docx(*paragraphs: str) -> bytes:
    import docx

    document = docx.Document()
    document.add_heading("Contrato", 1)
    for text in paragraphs:
        document.add_paragraph(text)
    table = document.add_table(1, 2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Penalización", "350 euros"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_xlsx() -> bytes:
    import openpyxl

    book = openpyxl.Workbook()
    for row in (["Producto", "Unidades"], ["Turbina", 12], ["Hélice", 7]):
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def make_pptx() -> bytes:
    import pptx

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Estrategia 2026"
    slide.placeholders[1].text = "Abrir oficina en Lisboa"
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


async def add(jarvis, name: str, content: bytes, **extra):
    document = jarvis.knowledge.add(name, content, **extra)
    return await jarvis.knowledge.index(document["id"])


@pytest.mark.parametrize(("name", "content", "query", "expected"), [
    ("manual.md", "# Caldera\n\nLa presión correcta es de 1,5 bares.".encode(), "presión caldera", "1,5 bares"),
    ("notas.txt", "La reunión con Marta es en Zaragoza.".encode(), "reunión Marta", "Zaragoza"),
    ("contrato.docx", make_docx("El plazo de entrega es de 45 días."), "plazo de entrega", "45 días"),
    ("contrato2.docx", make_docx("Otra cosa"), "penalización", "350 euros"),
    ("stock.xlsx", make_xlsx(), "turbina unidades", "12"),
    ("plan.pptx", make_pptx(), "oficina Lisboa", "Lisboa"),
    ("web.html", "<html><script>malo()</script><body><h1>Vivienda</h1><p>El alquiler sube un 3 %.</p></body></html>".encode(), "alquiler", "3 %"),
    ("datos.csv", "ciudad,ventas\nLugo,900\nVigo,1200\n".encode(), "ventas Vigo", "1200"),
    ("viejo.txt", "Pingüinos y camión".encode("cp1252"), "pingüinos", "camión"),
])
async def test_importa_cada_formato_y_encuentra_el_dato(jarvis, name, content, query, expected):
    document = await add(jarvis, name, content)
    assert document["status"] == "ready", document["error"]
    hits = await jarvis.knowledge.search(query)
    assert hits and expected in hits[0]["text"] and hits[0]["document_id"] == document["id"]


async def test_un_pdf_cita_la_pagina_exacta(jarvis):
    await add(jarvis, "informe.pdf", make_pdf("Introduccion general del informe anual", "El beneficio neto fue de 84 millones", "Anexo de tablas"))
    hit = (await jarvis.knowledge.search("beneficio neto"))[0]
    assert hit["page"] == 2 and "84 millones" in hit["text"]


async def test_un_pdf_escaneado_se_explica_en_vez_de_fingir(jarvis):
    document = await add(jarvis, "escaneado.pdf", make_pdf(""))
    assert document["status"] == "error" and document["error"]


async def test_archivos_danados_o_peligrosos_no_rompen_nada(jarvis):
    broken = await add(jarvis, "roto.pdf", b"%PDF-1.4 basura")
    assert broken["status"] == "error" and broken["error"]
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * 400_000_000)
    assert (await add(jarvis, "bomba.docx", bomb.getvalue()))["status"] == "error"
    with pytest.raises(Invalid):
        jarvis.knowledge.add("programa.exe", b"MZ")
    with pytest.raises(Invalid):
        jarvis.knowledge.add("vacio.txt", b"")


async def test_los_nombres_no_salen_de_su_carpeta(jarvis):
    document = jarvis.knowledge.add("../../../etc/nota.txt", b"hola que tal")
    assert jarvis.knowledge.file(document["id"]).resolve().is_relative_to(jarvis.config.documents_dir.resolve())


async def test_no_duplica_el_mismo_archivo(jarvis):
    first = jarvis.knowledge.add("a.txt", b"mismo contenido")
    assert jarvis.knowledge.add("b.txt", b"mismo contenido")["id"] == first["id"]


async def test_busca_solo_en_la_carpeta_proyecto_o_documento_pedido(jarvis):
    a = await add(jarvis, "a.txt", b"El presupuesto es de 100 euros", folder="Casa/Reforma")
    await add(jarvis, "b.txt", b"El presupuesto es de 900 euros", folder="Oficina")
    assert {h["document_id"] for h in await jarvis.knowledge.search("presupuesto", folder="Casa")} == {a["id"]}
    assert {h["document_id"] for h in await jarvis.knowledge.search("presupuesto", document_ids=[a["id"]])} == {a["id"]}
    assert [f["folder"] for f in jarvis.knowledge.folders()] == ["Casa/Reforma", "Oficina"]


async def test_sin_modelo_se_busca_por_palabras_y_se_completa_despues(jarvis, model):
    model.embeddings = False
    document = await add(jarvis, "a.txt", "La contraseña del wifi está en la nevera".encode())
    assert document["status"] == "partial" and await jarvis.knowledge.search("nevera")
    model.embeddings = True
    assert await jarvis.knowledge.finish_partial() == 1
    assert jarvis.knowledge.get(document["id"])["status"] == "ready"


async def test_lo_irrelevante_no_se_devuelve_como_respuesta(jarvis):
    await add(jarvis, "recetas.txt", "Tortilla de patatas con cebolla y huevos".encode())
    assert await jarvis.knowledge.search("fusión nuclear de deuterio") == []


async def test_borrar_elimina_archivo_indice_y_vectores(jarvis):
    document = await add(jarvis, "a.txt", b"El mirlo canta al amanecer")
    path = jarvis.knowledge.file(document["id"])
    jarvis.knowledge.delete(document["id"])
    assert not path.exists() and await jarvis.knowledge.search("mirlo") == []
    assert jarvis.db.value("SELECT COUNT(*) FROM vec_chunks") == 0
    with pytest.raises(NotFound):
        jarvis.knowledge.get(document["id"])


async def test_bandeja_de_entrada_importa_cuando_el_archivo_esta_completo(jarvis):
    folder = jarvis.config.inbox_dir / "Facturas"
    folder.mkdir()
    (folder / "luz.txt").write_text("Factura de la luz: 63 euros")
    (jarvis.config.inbox_dir / "raro.xyz").write_text("no se leer")
    assert jarvis.knowledge.scan_inbox() == []  # primera pasada: puede estar copiándose aún
    imported = jarvis.knowledge.scan_inbox()
    assert [d["folder"] for d in imported] == ["Facturas"] and imported[0]["origin"] == "inbox"
    assert not (folder / "luz.txt").exists() and (jarvis.config.inbox_dir / "raro.xyz.error").exists()


async def test_la_herramienta_numera_las_fuentes_y_avisa_si_no_hay_nada(jarvis):
    await add(jarvis, "garantia.txt", "La garantía dura tres años".encode())
    ctx = context(jarvis, "researcher")
    done = await jarvis.executor.execute(call("knowledge_search", query="garantía"), ctx)
    assert "[1]" in done.text and "tres años" in done.text and ctx.sources.items[0]["n"] == 1
    empty = await jarvis.executor.execute(call("knowledge_search", query="submarinos"), ctx)
    assert "no lo inventes" in empty.text


async def test_buscar_un_archivo_del_equipo_entre_los_documentos_indica_donde_esta(jarvis):
    """El Estratega buscó tres veces «analisis.md» en los documentos: estaba en su propio espacio de trabajo."""
    ctx = context(jarvis, "strategist")
    (ctx.workspace.root / "analisis.md").write_text("# Análisis")
    for asked in ({"query": "analisis.md estadísticas"}, {"query": "estadísticas", "document": "analisis.md"}):
        done = await jarvis.executor.execute(call("knowledge_search", **asked), ctx)
        assert "lee analisis.md con files_read" in done.text, asked
    assert (await jarvis.executor.execute(call("files_read", path="analisis.md"), ctx)).text.endswith("# Análisis")
    missing = await jarvis.executor.execute(call("knowledge_search", query="algo", document="otro.md"), ctx)
    assert missing.status == "error"


async def test_cambiar_de_modelo_de_busqueda_obliga_a_recalcular(jarvis):
    await add(jarvis, "a.txt", b"El erizo duerme en invierno")
    jarvis.settings.update("models", {"embedding_model": "otro-modelo"})
    await jarvis.knowledge.finish_partial()
    assert not jarvis.vectors.ready("embeddinggemma:300m")
    assert await jarvis.knowledge.search("erizo")


def test_el_lector_de_documentos_no_ve_nada_mas(jarvis, tmp_path):
    """Si un PDF manipulado tomara el control del lector, solo tendría ese PDF: ni tus archivos, ni la red, ni otros programas."""
    import subprocess
    import sys
    from pathlib import Path

    from jarvis.knowledge.parsers import isolated

    document = tmp_path / "doc.txt"
    document.write_text("legible")
    code = """
import os, socket, subprocess, sys
def attempt(name, action):
    try:
        action(); print(name, "PERMITIDO")
    except OSError:
        print(name, "bloqueado")
print(open(sys.argv[1]).read())
attempt("carpeta personal", lambda: os.listdir(os.path.expanduser(sys.argv[2])))
attempt("escribir", lambda: open("/tmp/jarvis-fuga", "w"))
attempt("red", lambda: socket.create_connection(("127.0.0.1", 9), 1))
attempt("abrir programas", lambda: subprocess.run(["/usr/bin/open", "-a", "Calculator"]))
attempt("terminal", lambda: subprocess.run(["/bin/zsh", "-c", "id"]))
"""
    done = subprocess.run(isolated([sys.executable, "-I", "-c", code, str(document), str(Path.home())], document), capture_output=True, text=True, cwd="/")
    assert "legible" in done.stdout and done.stdout.count("bloqueado") == 5 and "PERMITIDO" not in done.stdout, done.stdout + done.stderr
