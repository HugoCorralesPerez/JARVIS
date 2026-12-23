"""Transcriptor. Se ejecuta con el Python de .runtime/envs/voice, separado del servidor.

Protocolo: una petición JSON por línea en la entrada, una respuesta JSON por línea en la salida.
"""

import json
import os
import sys
import wave

# Las librerías escriben avisos por la salida estándar; la respuesta va por un canal propio.
channel = os.fdopen(os.dup(1), "w", encoding="utf-8")
os.dup2(2, 1)


def load(path):
    import numpy

    with wave.open(path) as file:
        samples = numpy.frombuffer(file.readframes(file.getnframes()), dtype=numpy.int16)
    return samples.astype(numpy.float32) / 32768.0


def main():
    import mlx_whisper

    for line in sys.stdin:
        try:
            request = json.loads(line)
            result = mlx_whisper.transcribe(
                load(request["audio"]),
                path_or_hf_repo=request["model"],
                language=request.get("language"),
                condition_on_previous_text=False,
                temperature=0.0,
                no_speech_threshold=0.6,
            )
            # Whisper «oye» frases en el silencio: se descartan los tramos que él mismo marca como dudosos.
            pieces = [s["text"] for s in result["segments"] if not (s["no_speech_prob"] > 0.6 and s["avg_logprob"] < -0.8)]
            reply = {"text": "".join(pieces).strip(), "language": result.get("language")}
        except Exception as error:
            reply = {"error": f"{type(error).__name__}: {error}"[:300]}
        channel.write(json.dumps(reply, ensure_ascii=False) + "\n")
        channel.flush()


if __name__ == "__main__":
    main()
