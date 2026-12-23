"""Conversación: historial, contexto, citas, privacidad, adjuntos, interrupción y errores."""

import asyncio

import pytest
from conftest import MEMORY_FIELD, approval, call, until

from jarvis.core.errors import Conflict, Invalid, NotFound, Unavailable
from jarvis.projects.service import ProjectIn


async def say(jarvis, chat: str, text: str, **extra) -> dict:
    sent = jarvis.chat.send(chat, text, **extra)
    await asyncio.wait_for(jarvis.chat.wait(sent["run_id"]), 60)
    return jarvis.chat.message(sent["assistant"]["id"])


async def test_responde_en_directo_y_recuerda_la_conversacion(jarvis, model):
    model.on("Eres JARVIS", "Encantado, Ada.", "Te llamas Ada.")
    feed = jarvis.bus.subscribe()
    chat = jarvis.chat.create()["id"]
    first = await say(jarvis, chat, "Me llamo Ada")
    assert first["content"] == "Encantado, Ada." and first["status"] == "complete"
    pieces = []
    while not feed.queue.empty():
        event = feed.queue.get_nowait()
        if event.type == "chat.delta":
            pieces.append(event.data["text"])
    assert "".join(pieces) == "Encantado, Ada."
    await say(jarvis, chat, "¿Cómo me llamo?")
    asked = [r for r in model.requests if not r.schema][-1]
    assert [m.role for m in asked.messages] == ["system", "user", "assistant", "user"]
    assert "Me llamo Ada" in asked.messages[1].content


async def test_las_conversaciones_son_independientes(jarvis, model):
    a, b = jarvis.chat.create()["id"], jarvis.chat.create()["id"]
    await say(jarvis, a, "El secreto de este hilo es mandarina")
    await say(jarvis, b, "¿Cuál es el secreto?")
    assert not any("mandarina" in m.content for m in [r for r in model.requests if not r.schema][-1].messages)


async def test_el_principio_no_cambia_entre_turnos_para_reutilizar_la_cache(jarvis, model):
    chat = jarvis.chat.create()["id"]
    await say(jarvis, chat, "Primer mensaje de prueba")
    await jarvis.memory.remember("El usuario prefiere respuestas cortas", type="preference")
    await say(jarvis, chat, "Segundo mensaje de prueba")
    first, second = (r for r in model.requests if not r.schema)
    assert first.messages[0].content == second.messages[0].content
    assert "Hora:" in second.messages[-1].content and "respuestas cortas" in second.messages[-1].content


async def test_usa_herramientas_y_cita_solo_lo_que_aparece_en_la_respuesta(jarvis, model):
    document = jarvis.knowledge.add("contrato.txt", "El plazo de preaviso es de treinta días naturales.".encode())
    other = jarvis.knowledge.add("receta.txt", "El plazo de reposo de la masa es de dos horas.".encode())
    for d in (document, other):
        await jarvis.knowledge.index(d["id"])
    model.on("Eres JARVIS", call("knowledge_search", query="plazo de preaviso"), "El preaviso es de treinta días [1].")
    answer = await say(jarvis, jarvis.chat.create()["id"], "¿Cuál es el plazo de preaviso?")
    assert [s["n"] for s in answer["meta"]["sources"]] == [1] and answer["meta"]["sources"][0]["document_id"] == document["id"]
    assert answer["meta"]["tools"][0]["tool"] == "knowledge_search"
    assert jarvis.db.value("SELECT COUNT(*) FROM run_steps WHERE type = 'tool'") == 1


async def test_adjuntar_un_documento_lo_pone_en_contexto(jarvis, model):
    document = jarvis.knowledge.add("notas.md", "# Viaje\n\nEl tren sale a las 7:45 de Atocha.".encode(), origin="chat")
    await jarvis.knowledge.index(document["id"])
    await say(jarvis, jarvis.chat.create()["id"], "¿A qué hora sale?", documents=[document["id"]])
    assert "7:45 de Atocha" in next(r for r in model.requests if not r.schema).messages[-1].content


async def test_pedirle_que_recuerde_algo_llega_como_encargo(jarvis, model):
    """Sin este aviso, el modelo de 4B respondía «entendido» sin guardar nada."""
    chat = jarvis.chat.create()["id"]
    for text, expected in (("Recuerda que soy celíaco", True), ("¿Qué recuerdas de mí?", False)):
        await say(jarvis, chat, text)
        assert ("memory_save" in [r for r in model.requests if not r.schema][-1].messages[-1].content) is expected


async def test_mencionar_a_un_agente_le_pasa_el_turno(jarvis, model):
    model.on("Eres el Analista", "Soy el analista y lo miro.")
    answer = await say(jarvis, jarvis.chat.create()["id"], "@analista mira estos datos")
    assert answer["agent_id"] == "analyst"


async def test_conversacion_privada_ni_lee_ni_escribe_memoria(jarvis, model):
    await jarvis.memory.remember("El usuario prefiere el color violeta", type="preference", importance=9)
    chat = jarvis.chat.create(private=True)["id"]
    await say(jarvis, chat, "Recuerda que mi color preferido es el violeta")
    request = next(r for r in model.requests if not r.schema)
    assert "violeta" not in request.messages[0].content and "Lo que recuerdas" not in request.messages[-1].content
    assert not {"memory_save", "memory_search", "memory_forget"} & {t.name for t in request.tools}
    await asyncio.sleep(0.05)
    assert not any(r.schema and MEMORY_FIELD in r.schema["properties"] for r in model.requests)


async def test_con_la_memoria_apagada_ni_consulta_ni_guarda_ni_lo_promete(jarvis, model):
    await jarvis.memory.remember("El usuario prefiere el color violeta", type="preference", importance=9)
    jarvis.settings.update("memory", {"enabled": False})
    model.on(lambda r: not r.schema, call("memory_save", content="El usuario es celíaco", type="semantic", subject="salud"), "No he podido guardarlo.")
    await say(jarvis, jarvis.chat.create()["id"], "Recuerda que soy celíaco")
    request = next(r for r in model.requests if not r.schema)
    assert not {"memory_save", "memory_search", "memory_forget"} & {t.name for t in request.tools}
    assert "Lo que recuerdas" not in request.messages[-1].content and "la memoria está apagada" in request.messages[-1].content
    await asyncio.sleep(0.05)
    assert [m["content"] for m in jarvis.memory.list()] == ["El usuario prefiere el color violeta"]
    private = jarvis.chat.create(private=True)["id"]
    await say(jarvis, private, "Recuerda que soy zurdo")
    assert "esta conversación es privada" in [r for r in model.requests if not r.schema][-1].messages[-1].content


async def test_detener_conserva_lo_escrito(jarvis, model):
    async def slow(request):
        await asyncio.sleep(30)

    model.on("Eres JARVIS", slow)
    chat = jarvis.chat.create()["id"]
    sent = jarvis.chat.send(chat, "Cuéntame algo largo")
    await until(lambda: model.requests)
    with pytest.raises(Conflict):
        jarvis.chat.send(chat, "¿Sigues ahí?")
    with pytest.raises(Conflict):
        jarvis.chat.delete(chat)
    jarvis.chat.stop(sent["run_id"])
    await asyncio.wait_for(jarvis.chat.wait(sent["run_id"]), 3)
    assert jarvis.chat.message(sent["assistant"]["id"])["status"] == "cancelled"
    model.on("Eres JARVIS", "Aquí sigo.")
    assert (await say(jarvis, chat, "¿Sigues ahí?"))["content"] == "Aquí sigo."


async def test_sin_modelo_lo_dice_y_queda_registrado(jarvis, model):
    model.on("Eres JARVIS", Unavailable("Ollama no está en marcha", code="model_connection"))
    answer = await say(jarvis, jarvis.chat.create()["id"], "Hola")
    assert answer["status"] == "error" and "Ollama" in answer["meta"]["error"] and answer["meta"]["hint"] == "models"
    assert jarvis.db.one("SELECT 1 AS yes FROM events WHERE type = 'chat.failed'")


async def test_repetir_la_ultima_respuesta(jarvis, model):
    model.on("Eres JARVIS", "Versión uno.", "Versión dos.")
    chat = jarvis.chat.create()["id"]
    first = await say(jarvis, chat, "Escribe algo")
    again = jarvis.chat.regenerate(first["id"])
    await jarvis.chat.wait(again["run_id"])
    assert [m["content"] for m in jarvis.chat.detail(chat)["items"]] == ["Escribe algo", "Versión dos."]


async def test_pedir_permiso_desde_el_chat(jarvis, model):
    saved = (await jarvis.memory.remember("El usuario odia los lunes"))["memory"]["id"]
    model.on("Eres JARVIS", call("memory_forget", memory_id=saved), "Olvidado.")
    chat = jarvis.chat.create()["id"]
    sent = jarvis.chat.send(chat, "Olvida lo de los lunes")
    ask = await approval(jarvis)
    assert ask["run_id"] == sent["run_id"] and "lunes" in ask["preview"]["content"]
    jarvis.approvals.decide(ask["id"], True)
    await jarvis.chat.wait(sent["run_id"])
    with pytest.raises(NotFound):
        jarvis.memory.get(saved)


async def test_el_chat_tampoco_deja_dormirse_al_mac_mientras_contesta(jarvis, model, monkeypatch):
    monkeypatch.setattr("jarvis.core.awake.running_out", lambda: False)
    jarvis.awake._enabled = True
    saved = (await jarvis.memory.remember("El usuario odia los lunes"))["memory"]["id"]
    working = []
    model.on("Eres JARVIS", call("memory_forget", memory_id=saved), lambda r: working.append(jarvis.awake.active) or "Olvidado.")
    chat = jarvis.chat.create()["id"]
    sent = jarvis.chat.send(chat, "Olvida lo de los lunes")
    ask = await approval(jarvis)
    await until(lambda: not jarvis.awake.active, what="que el Mac pueda dormirse")
    jarvis.approvals.decide(ask["id"], True)
    await jarvis.chat.wait(sent["run_id"])
    assert working == [True] and not jarvis.awake.active


async def test_mision_lanzada_desde_el_chat_vuelve_al_chat(jarvis, model):
    jarvis.settings.update("autonomy", {"review_plan": False})
    model.on("Eres JARVIS", call("mission_start", goal="Preparar un resumen completo del sector"), "Misión en marcha.")
    model.wants("success_criteria", {"summary": "s", "success_criteria": ["c"], "tasks": [
        {"title": "Resumir", "agent": "researcher", "instructions": "Resume el sector entero", "deliverable": "Un resumen", "depends_on": []}]})
    model.on("Eres el Investigador", "Resumen del sector terminado con detalle.")
    chat = jarvis.chat.create()["id"]
    await say(jarvis, chat, "Lanza una misión que resuma el sector")
    final = await until(lambda: next((m for m in jarvis.chat.detail(chat)["items"] if m["meta"].get("mission")), None))
    assert "Resumen del sector" in final["content"] and final["meta"]["mission"]["status"] == "completed"


async def test_una_conversacion_larga_se_resume_sin_perder_el_hilo(jarvis, model):
    jarvis.settings.update("models", {"default": {**jarvis.settings.models.default.model_dump(), "num_ctx": 4096, "max_tokens": 512}})
    model.on("Resume la conversación", "Resumen: hablaron de la mudanza a Cádiz.")
    chat = jarvis.chat.create()["id"]
    for i in range(6):
        await say(jarvis, chat, f"Mensaje {i} sobre la mudanza. " + "detalle importante " * 120)
    await until(lambda: jarvis.chat.conversation(chat)["summary"])
    await say(jarvis, chat, "¿De qué hablábamos?")
    assert "mudanza a Cádiz" in [r for r in model.requests if not r.schema and "Eres JARVIS" in r.messages[0].content][-1].messages[0].content


async def test_titulo_automatico_que_respeta_el_tuyo(jarvis, model):
    model.wants("title", {"title": "«Viaje a Oporto»."}, {"title": "Filtro de memoria"})
    auto, mine = jarvis.chat.create()["id"], jarvis.chat.create()["id"]
    jarvis.chat.update(mine, {"title": "Mi título"})
    for chat in (auto, mine):
        await say(jarvis, chat, "Quiero organizar un viaje a Oporto")
    await until(lambda: jarvis.chat.conversation(auto)["title"] == "Viaje a Oporto")
    assert jarvis.chat.conversation(mine)["title"] == "Mi título"
    other = jarvis.chat.create()["id"]
    await say(jarvis, other, "¿Cuánto cuesta el tren?")
    await until(lambda: jarvis.chat.conversation(other)["title"] == "¿Cuánto cuesta el tren?", what="un título que hable de la conversación")


async def test_buscar_en_el_historial_y_borrar_del_todo(jarvis, model):
    chat = jarvis.chat.create()["id"]
    await say(jarvis, chat, "Busco un quitanieves de segunda mano")
    assert [c["id"] for c in jarvis.chat.list(text="quitanieves")] == [chat]
    jarvis.chat.delete(chat)
    assert jarvis.chat.list() == [] and jarvis.db.value("SELECT COUNT(*) FROM messages") == 0
    assert "quitanieves" not in str(jarvis.db.all("SELECT goal, title, result FROM runs"))


async def test_chat_dentro_de_un_proyecto_conoce_su_estado(jarvis, model):
    project = jarvis.projects.create(ProjectIn(name="Huerto urbano"))
    await say(jarvis, jarvis.chat.create(project_id=project["id"])["id"], "¿Cómo vamos?")
    assert "Huerto urbano" in next(r for r in model.requests if not r.schema).messages[-1].content


async def test_mensajes_vacios_o_enormes(jarvis):
    chat = jarvis.chat.create()["id"]
    for text in ("   ", "x" * 60_001):
        with pytest.raises(Invalid):
            jarvis.chat.send(chat, text)


async def test_una_respuesta_cortada_por_un_cierre_se_marca(jarvis, model):
    async def slow(_):
        await asyncio.sleep(30)

    model.on("Eres JARVIS", slow)
    sent = jarvis.chat.send(jarvis.chat.create()["id"], "Hola")
    await until(lambda: model.requests)
    await jarvis.chat.shutdown()
    message = jarvis.chat.message(sent["assistant"]["id"])
    assert message["status"] == "error" and "cerrarse" in message["meta"]["error"]
