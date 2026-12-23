"""Capa de modelos: el protocolo de Ollama y OpenAI, la cola, los límites, los reintentos y el registro de consumo."""

import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel

from jarvis.core.errors import Denied, ModelError, Unavailable
from jarvis.core.settings import PartialProfile
from jarvis.llm.base import Completion, Message, Request, ToolSpec
from jarvis.llm.download import SEGMENT, ModelDownload
from jarvis.llm.external import ExternalProvider
from jarvis.llm.gateway import BACKGROUND, INTERACTIVE
from jarvis.llm.ollama import OllamaProvider

TOOL = ToolSpec("sumar", "Suma dos números", {"type": "object", "properties": {"a": {"type": "integer"}}})


def ollama(handler) -> OllamaProvider:
    return OllamaProvider("http://ollama.test", transport=httpx.MockTransport(handler))


def lines(*items: dict) -> httpx.Response:
    return httpx.Response(200, content="\n".join(json.dumps(i) for i in items).encode())


def ask(text: str = "Hola", **extra) -> Request:
    return Request(model="m", messages=[Message("user", text)], **extra)


async def test_ollama_transmite_texto_y_cuenta_tokens():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return lines({"message": {"content": "Ho"}, "done": False}, {"message": {"content": "la"}, "done": False},
                     {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 12, "eval_count": 3})

    pieces: list[str] = []
    done = await ollama(handler).complete(ask(num_ctx=4096, max_tokens=50), pieces.append)
    assert done.content == "Hola" == "".join(pieces) and (done.prompt_tokens, done.completion_tokens) == (12, 3)
    assert sent["options"]["num_ctx"] == 4096 and sent["options"]["num_predict"] == 50 and sent["stream"] is True


async def test_ollama_llamadas_a_herramientas():
    def handler(request):
        assert json.loads(request.content)["tools"][0]["function"]["name"] == "sumar"
        return lines({"message": {"content": "", "tool_calls": [{"function": {"name": "sumar", "arguments": {"a": 1}}}]}, "done": False},
                     {"message": {"content": ""}, "done": True})

    done = await ollama(handler).complete(ask(tools=[TOOL]))
    assert [(c.name, c.arguments) for c in done.tool_calls] == [("sumar", {"a": 1})]


async def test_escribir_una_herramienta_tambien_cuenta_como_escribir():
    """Llega de golpe al final: sin corregirlo, parecía que el modelo escribía mil tokens por segundo."""

    async def slow():
        yield json.dumps({"message": {"content": ""}, "done": False}).encode() + b"\n"
        await asyncio.sleep(0.3)
        yield json.dumps({"message": {"tool_calls": [{"function": {"name": "sumar", "arguments": {"a": 1}}}]}, "done": False}).encode() + b"\n"
        yield json.dumps({"message": {"content": ""}, "done": True, "eval_count": 12, "eval_duration": 250_000_000}).encode() + b"\n"

    done = await ollama(lambda request: httpx.Response(200, content=slow())).complete(ask(tools=[TOOL]))
    assert done.first_token_ms is not None and done.latency_ms - done.first_token_ms >= 240


@pytest.mark.parametrize(("text", "tokens", "tools", "lost"), [
    ("Ahora escribo el archivo.", 2048, [TOOL], True),  # lo demás era una herramienta, y Ollama la descarta sin avisar
    ("palabra " * 900, 2048, [TOOL], False),  # una respuesta larga de verdad
    ("Ahora escribo el archivo.", 2048, [], False),
])
async def test_una_herramienta_cortada_a_la_mitad_se_nota(text, tokens, tools, lost):
    done = await ollama(lambda r: lines({"message": {"content": text}, "done": False}, {"message": {"content": ""}, "done": True, "done_reason": "length", "eval_count": tokens})).complete(ask(tools=tools))
    assert done.truncated and done.cut_call is lost and done.unfinished is not lost


async def test_pensar_mucho_no_parece_una_herramienta_perdida():
    done = await ollama(lambda r: lines({"message": {"thinking": "duda " * 1200, "content": ""}, "done": False}, {"message": {"content": "Sí."}, "done": True, "done_reason": "length", "eval_count": 1800})).complete(ask(tools=[TOOL], think=True))
    assert done.truncated and not done.cut_call


async def test_el_externo_tambien_distingue_una_herramienta_a_medias():
    def stream(reason: str, arguments: str) -> httpx.Response:
        delta = {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "sumar", "arguments": arguments}}]}, "finish_reason": reason}]}
        return httpx.Response(200, content=f"data: {json.dumps(delta)}\n\ndata: [DONE]\n\n".encode())

    async def complete(reason: str, arguments: str) -> Completion:
        return await ExternalProvider("https://api.example/v1", "", transport=httpx.MockTransport(lambda r: stream(reason, arguments))).complete(ask(tools=[TOOL]))

    cut = await complete("length", '{"a": 1')
    assert cut.cut_call and not cut.tool_calls
    assert (await complete("tool_calls", '{"a": 1}')).tool_calls[0].arguments == {"a": 1}
    with pytest.raises(ModelError):
        await complete("tool_calls", '{"a": 1')


async def test_una_respuesta_larga_sigue_donde_se_quedo(jarvis, model):
    model.on("Cuenta", Completion("Había una vez", truncated=True), Completion(" un faro que", truncated=True), " no se apagaba.")
    pieces: list[str] = []
    done = await jarvis.models.chat("agent:jarvis", [Message("system", "Cuenta un cuento")], on_text=pieces.append)
    assert done.content == "Había una vez un faro que no se apagaba." == "".join(pieces) and not done.truncated
    assert [r.messages[-1].content for r in model.requests] == ["Cuenta un cuento", "Había una vez", "Había una vez un faro que"]
    assert done.completion_tokens == 60 and jarvis.db.value("SELECT COUNT(*) FROM model_calls") == 3


@pytest.mark.parametrize(("reply", "requests"), [
    (Completion("Sin fin. ", truncated=True), 3),  # hay un tope
    (Completion("Lo mismo otra vez, sin parar y sin decir nada nuevo. " * 12, truncated=True), 1),  # se ha quedado repitiendo
    (Completion("Ya no cabe más", truncated=True, prompt_tokens=16_200), 1),  # la ventana está llena
])
async def test_no_se_alarga_lo_que_no_va_a_acabar(jarvis, model, reply, requests):
    model.on("Cuenta", reply)
    done = await jarvis.models.chat("agent:jarvis", [Message("system", "Cuenta un cuento")])
    assert len(model.requests) == requests and done.truncated


async def test_ollama_apagado_o_sin_el_modelo_se_distinguen():
    def refuse(request):
        raise httpx.ConnectError("no")

    with pytest.raises(Unavailable) as off:
        await ollama(refuse).complete(ask())
    with pytest.raises(Unavailable) as missing:
        await ollama(lambda r: httpx.Response(404, json={"error": "model 'm' not found"})).complete(ask())
    assert off.value.code != missing.value.code == "model_missing"


async def test_externo_apagado_de_fabrica_y_con_limite_diario(jarvis):
    provider = ExternalProvider("https://api.example/v1", "clave", transport=httpx.MockTransport(lambda r: httpx.Response(
        200, content=b'data: {"choices":[{"delta":{"content":"Hola"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":60,"completion_tokens":50}}\n\ndata: [DONE]\n\n')))
    jarvis.models.providers["external"] = provider
    override = PartialProfile(provider="external", model="x")
    with pytest.raises(Denied):
        await jarvis.models.chat("agent:jarvis", [Message("user", "hola")], override=override)
    jarvis.settings.update("integrations", {"external_models": True, "external_daily_tokens": 1000})
    assert (await jarvis.models.chat("agent:jarvis", [Message("user", "hola")], override=override)).content == "Hola"
    jarvis.db.execute("UPDATE model_calls SET prompt_tokens = 5000 WHERE provider = 'external'")
    with pytest.raises(Denied):
        await jarvis.models.chat("agent:jarvis", [Message("user", "hola")], override=override)


async def test_cada_llamada_queda_registrada(jarvis):
    await jarvis.models.chat("agent:jarvis", [Message("user", "hola")])
    row = jarvis.db.one("SELECT * FROM model_calls")
    assert (row["role"], row["prompt_tokens"], row["completion_tokens"], row["status"]) == ("agent:jarvis", 100, 20, "ok")


class City(BaseModel):
    name: str
    people: int


async def test_salida_estructurada_se_corrige_o_falla_con_claridad(jarvis, model):
    model.wants("people", "no es json", {"name": "Lugo", "people": 98000})
    assert (await jarvis.models.structured("planner", [Message("user", "ciudad")], City)).people == 98000
    assert "no es válido" in model.requests[-1].messages[-1].content
    model.wants("people", {"name": "Lugo", "people": "muchos"})
    with pytest.raises(ModelError):
        await jarvis.models.structured("planner", [Message("user", "ciudad")], City)


async def test_lo_que_pides_tu_pasa_por_delante_de_lo_de_fondo(jarvis, model):
    order: list[str] = []

    async def slow(request):
        order.append(request.messages[-1].content)
        await asyncio.sleep(0.02)
        return "ok"

    model.on(lambda r: True, slow)
    jobs = [asyncio.create_task(jarvis.models.chat("memory", [Message("user", "ocupado")], priority=BACKGROUND))]
    await asyncio.sleep(0.005)
    jobs += [asyncio.create_task(jarvis.models.chat("memory", [Message("user", f"fondo{i}")], priority=BACKGROUND)) for i in range(2)]
    await asyncio.sleep(0)
    jobs.append(asyncio.create_task(jarvis.models.chat("agent:jarvis", [Message("user", "tú")], priority=INTERACTIVE)))
    await asyncio.gather(*jobs)
    assert order[:2] == ["ocupado", "tú"]


async def test_modelo_de_reserva_si_falta_el_elegido(jarvis, model):
    jarvis.settings.update("models", {"fallback_model": "reserva"})
    model.on(lambda r: r.model != "reserva", Unavailable("no está", code="model_missing"))
    model.on(lambda r: r.model == "reserva", "Respondo yo")
    assert (await jarvis.models.chat("agent:jarvis", [Message("user", "hola")])).model == "reserva"


async def test_un_perfil_por_agente(jarvis, model):
    jarvis.settings.update("models", {"roles": {"planner": {"model": "grande"}}})
    assert jarvis.models.profile("planner").model == "grande"
    assert jarvis.models.profile("agent:coder", PartialProfile(temperature=0.1)).temperature == 0.1


async def test_descarga_que_se_corta_se_reanuda_y_se_verifica(tmp_path):
    import hashlib

    blob = bytes(range(256)) * 4096 * 40  # 40 MB: dos tramos
    assert len(blob) > SEGMENT
    digest, config = hashlib.sha256(blob).hexdigest(), b"{}"
    small = hashlib.sha256(config).hexdigest()
    manifest = json.dumps({"config": {"digest": f"sha256:{small}", "size": 2}, "layers": [{"digest": f"sha256:{digest}", "size": len(blob)}]})
    cuts = 0

    def handler(request):
        nonlocal cuts
        if "/manifests/" in request.url.path:
            return httpx.Response(200, content=manifest.encode())
        data = config if small in request.url.path else blob
        first, last = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
        if data is blob and cuts < 3:
            cuts += 1
            raise httpx.ReadError("se cortó")
        return httpx.Response(206, content=data[first:last + 1])

    download = ModelDownload(tmp_path, transport=httpx.MockTransport(handler), pause=0.001)
    seen: list[int] = []
    total = await download.pull("prueba:1b", lambda _n, done, _t: seen.append(done))
    assert cuts == 3 and total == seen[-1] == len(blob) + 2 and download.installed("prueba:1b")
    assert (tmp_path / "blobs" / f"sha256-{digest}").read_bytes() == blob


async def test_una_descarga_interrumpida_no_pierde_lo_que_ya_tenia(tmp_path):
    import hashlib

    blob = bytes(range(256)) * 4096 * 40
    digest = hashlib.sha256(blob).hexdigest()
    small = hashlib.sha256(b"{}").hexdigest()
    manifest = json.dumps({"config": {"digest": f"sha256:{small}", "size": 2}, "layers": [{"digest": f"sha256:{digest}", "size": len(blob)}]})
    served, slow = 0, True

    async def body(data: bytes):
        nonlocal served
        for start in range(0, len(data), 1024**2):
            if slow and served > 6 * 1024**2:
                await asyncio.sleep(30)
            served += len(data[start : start + 1024**2])
            yield data[start : start + 1024**2]

    def handler(request):
        if "/manifests/" in request.url.path:
            return httpx.Response(200, content=manifest.encode())
        if small in request.url.path:
            return httpx.Response(206, content=b"{}")
        first, last = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
        return httpx.Response(206, content=body(blob[first : last + 1]))

    download = ModelDownload(tmp_path, transport=httpx.MockTransport(handler))
    job = asyncio.create_task(download.pull("prueba:1b"))
    while served <= 6 * 1024**2:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    first_round = served
    assert (kept := download.partial("prueba:1b")) and kept["total"] == len(blob) + 2

    served, slow = 0, False
    await download.pull("prueba:1b")
    assert served <= len(blob) - first_round + 1024**2, "se han vuelto a pedir datos que ya estaban"
    assert (tmp_path / "blobs" / f"sha256-{digest}").read_bytes() == blob
    assert download.installed("prueba:1b") and download.partial("prueba:1b") is None


async def test_una_descarga_corrupta_se_rechaza(tmp_path):
    manifest = json.dumps({"config": {"digest": "sha256:" + "0" * 64, "size": 4}, "layers": []})
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=manifest.encode() if "/manifests/" in r.url.path else b"malo"))
    download = ModelDownload(tmp_path, transport=transport)
    with pytest.raises(Unavailable, match="dañada"):
        await download.pull("prueba:1b")
    assert not download.installed("prueba:1b")


def test_completion_por_defecto():
    assert Completion().content == "" and Completion().tool_calls == []


def test_la_velocidad_de_descarga_es_la_de_ahora():
    from jarvis.llm.download import Speed

    now = [0.0]
    meter = Speed(lambda: now[0])
    assert meter.update(0) == 0  # sin datos no se inventa una cifra
    done = 0
    for _ in range(120):  # dos minutos a 3 MB/s
        now[0] += 1
        done += 3_000_000
        speed = meter.update(done)
    assert speed == pytest.approx(3_000_000, rel=0.02)
    for _ in range(70):  # y la conexión cae a 0,5 MB/s
        now[0] += 1
        done += 500_000
        speed = meter.update(done)
    assert speed == pytest.approx(500_000, rel=0.05)
