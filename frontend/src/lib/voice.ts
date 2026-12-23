/** Voz: el micrófono solo se abre mientras grabas y solo si lo has activado; nunca escucha por su cuenta. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { create } from 'zustand'
import { api, query } from './api'
import { attempt, toast } from './store'

/* ── Hablar ────────────────────────────────────────────────────────── */
export const useSpeaking = create<{ id: string | null; loading: boolean }>(() => ({ id: null, loading: false }))
/** Un solo reproductor para todo: Safari solo deja sonar por su cuenta al que ya ha sonado con una pulsación tuya. */
let player: HTMLAudioElement | null = null
let playing = ''
let silence = ''
let turn = 0

/** Una décima de segundo sin sonido, en WAV: 44 bytes de cabecera y 800 muestras. */
function quiet() {
  const bytes = new Uint8Array(844).fill(128)
  const header = [0x46464952, 836, 0x45564157, 0x20746d66, 16, 0x10001, 8000, 8000, 0x80001, 0x61746164, 800]
  new Uint32Array(bytes.buffer, 0, header.length).set(header)
  return URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' }))
}

/** Hay que llamarla dentro de una pulsación: así la voz podrá sonar después, cuando llegue la respuesta. */
export function allowSound() {
  player ??= new Audio()
  player.onended = player.onerror = null
  player.src = silence ||= quiet()
  void player.play().catch(() => undefined)
}

export function stopSpeaking() {
  turn++
  const active = useSpeaking.getState().id !== null
  if (playing) {
    player!.pause()
    player!.removeAttribute('src')
    player!.load()
    URL.revokeObjectURL(playing)
    playing = ''
  }
  useSpeaking.setState({ id: null, loading: false })
  // También corta en el servidor lo que todavía se estuviera sintetizando.
  if (active) void api.post('/voice/interrupt').catch(() => undefined)
}

export async function speak(id: string, text: string, options: { voice?: string; rate?: number; conversation_id?: string } = {}) {
  stopSpeaking()
  allowSound()
  const mine = turn
  useSpeaking.setState({ id, loading: true })
  const response = await attempt(api.raw('/voice/speak', { text, ...options }))
  if (mine !== turn) return
  if (!response || response.status === 204) return stopSpeaking()
  const url = URL.createObjectURL(await response.blob())
  if (mine !== turn) return URL.revokeObjectURL(url)
  playing = player!.src = url
  player!.onended = player!.onerror = () => mine === turn && stopSpeaking()
  useSpeaking.setState({ id, loading: false })
  await player!.play().catch((error: unknown) => {
    if (mine !== turn) return
    stopSpeaking()
    if ((error as DOMException).name === 'NotAllowedError') toast('El navegador no ha dejado sonar la voz', 'info', { detail: 'Pulsa «Leer en voz alta» debajo de la respuesta.' })
  })
}

/* ── Escuchar ──────────────────────────────────────────────────────── */
export type Recording = 'idle' | 'recording' | 'transcribing'
const LONGEST = 180

export function useRecorder(onText: (text: string) => void, conversation?: string) {
  const [state, setState] = useState<Recording>('idle')
  const [seconds, setSeconds] = useState(0)
  const [level, setLevel] = useState(0)
  const recorder = useRef<MediaRecorder | null>(null)
  const discard = useRef(false)

  const start = useCallback(async () => {
    stopSpeaking()
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
    } catch (error) {
      const denied = error instanceof DOMException && error.name === 'NotAllowedError'
      return toast(denied ? 'El navegador no tiene permiso para usar el micrófono' : 'No se encontró ningún micrófono', 'error')
    }
    const chunks: Blob[] = []
    const media = new MediaRecorder(stream)
    const context = new AudioContext()
    void context.resume()
    const meter = context.createAnalyser()
    meter.fftSize = 512
    context.createMediaStreamSource(stream).connect(meter)
    const samples = new Uint8Array(meter.fftSize)
    const started = Date.now()
    const timer = setInterval(() => {
      meter.getByteTimeDomainData(samples)
      setLevel(Math.min(1, Math.max(...samples.map((v) => Math.abs(v - 128))) / 70))
      setSeconds(Math.floor((Date.now() - started) / 1000))
      if (Date.now() - started > LONGEST * 1000) media.stop()
    }, 90)
    discard.current = false
    media.ondataavailable = (e) => e.data.size && chunks.push(e.data)
    media.onstop = async () => {
      clearInterval(timer)
      for (const track of stream.getTracks()) track.stop()
      void context.close()
      recorder.current = null
      setLevel(0)
      setSeconds(0)
      if (discard.current) return setState('idle')
      setState('transcribing')
      const result = await attempt(
        api.raw(query('/voice/transcribe', { conversation_id: conversation }), new Blob(chunks, { type: media.mimeType })).then((r) => r.json() as Promise<{ text: string }>),
      )
      setState('idle')
      if (result && !result.text) toast('No se ha entendido nada en la grabación', 'info')
      else if (result) onText(result.text)
    }
    recorder.current = media
    media.start()
    setState('recording')
  }, [onText, conversation])

  const stop = useCallback((keep = true) => {
    discard.current = !keep
    recorder.current?.stop()
  }, [])
  useEffect(
    () => () => {
      discard.current = true
      recorder.current?.stop()
    },
    [],
  )
  return { state, seconds, level, start, stop }
}
