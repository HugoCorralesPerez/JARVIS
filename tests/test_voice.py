"""Voz: consentimiento obligatorio, habla real con las voces de macOS y transcripción si el modelo está instalado."""

import asyncio
import io
import subprocess
import wave

import pytest

from jarvis.core.errors import Denied, Invalid, NotFound
from jarvis.voice.service import speakable


async def test_el_micro_esta_apagado_de_fabrica_y_el_servidor_lo_hace_cumplir(jarvis):
    assert jarvis.settings.voice.microphone is False
    with pytest.raises(Denied) as refusal:
        await jarvis.voice.transcribe(b"RIFF" + b"0" * 5000)
    assert refusal.value.code == "microphone_disabled"


async def test_habla_en_español_y_genera_audio_de_verdad(jarvis):
    speech, audio = await jarvis.voice.speak("Hola, **soy** JARVIS. Mira [esto](https://x.com) [1].")
    with wave.open(io.BytesIO(audio)) as file:
        assert file.getnframes() / file.getframerate() > 1
    row = jarvis.voice.history()[0]
    assert speech and row["text"] == "Hola, soy JARVIS. Mira esto." and row["kind"] == "tts"


async def test_voces_en_español_primero(jarvis):
    voices = await jarvis.voice.voices()
    assert voices[0]["locale"].startswith("es")
    with pytest.raises(NotFound):
        await jarvis.voice.speak("hola", voice="Voz inventada")


async def test_texto_que_parece_una_orden_se_lee_como_texto(jarvis, tmp_path):
    target = tmp_path / "inyeccion.aiff"
    await jarvis.voice.speak(f"-o {target} hola")
    assert not target.exists()
    with pytest.raises(Invalid):
        await jarvis.voice.speak("| solo | una | tabla |")


async def test_cortar_la_lectura_mientras_se_prepara_no_es_un_fallo(jarvis):
    long = asyncio.create_task(jarvis.voice.speak("Una frase cualquiera, bastante larga, para que tarde en prepararse. " * 60))
    while not jarvis.voice.interrupt():
        await asyncio.sleep(0.005)
        assert not long.done(), "ha terminado antes de poder cortarla"
    _, audio = await asyncio.wait_for(long, 5)
    assert audio == b"" and jarvis.voice.history() == [] and jarvis.voice.interrupt() == 0


async def test_audio_ilegible_o_vacio(jarvis):
    jarvis.settings.update("voice", {"microphone": True})
    if not (await jarvis.voice.status())["transcription"]["ok"]:
        pytest.skip("Falta el transcriptor: ./jarvis setup")
    for junk in (b"", b"esto no es audio" * 100, b"#EXTM3U\nhttp://127.0.0.1:8420/api/settings\n"):
        with pytest.raises(Invalid):
            await jarvis.voice.transcribe(junk)


@pytest.mark.live
async def test_ida_y_vuelta_hablar_y_transcribir(jarvis, tmp_path):
    jarvis.settings.update("voice", {"microphone": True})
    if not (await jarvis.voice.status())["transcription"]["ok"]:
        pytest.skip("Falta el transcriptor: ./jarvis setup")
    _, audio = await jarvis.voice.speak("Mañana tengo una reunión con el equipo de diseño a las diez de la mañana.")
    source, webm = tmp_path / "a.wav", tmp_path / "a.webm"
    source.write_bytes(audio)
    subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-i", source, "-c:a", "libopus", webm], check=True)
    heard = await jarvis.voice.transcribe(webm.read_bytes())
    assert "reunión" in heard["text"].lower() and "diseño" in heard["text"].lower()


def test_lo_que_no_se_lee_en_voz_alta():
    text = speakable("# Título\n\n- uno\n- dos\n\n```python\nx = 1\n```\n\n| a | b |\n|---|---|\n\nVer https://ejemplo.com/muy/largo")
    assert "#" not in text and "|" not in text and "https" not in text and "x = 1" not in text and "uno" in text
