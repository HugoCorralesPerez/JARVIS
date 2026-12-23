import { create } from 'zustand'
import { ApiError } from './api'
import type { Activity, Level } from './types'

/* ── Avisos breves ─────────────────────────────────────────────────── */
export interface Toast {
  id: number
  text: string
  detail?: string
  level: Level
  link?: string | null
}

let nextToast = 1
export const useToasts = create<{ items: Toast[]; remove: (id: number) => void }>((set) => ({
  items: [],
  remove: (id) => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
}))

export function toast(text: string, level: Level = 'success', extra: { detail?: string; link?: string | null } = {}) {
  const id = nextToast++
  useToasts.setState((s) => ({ items: [...s.items.slice(-3), { id, text, level, ...extra }] }))
  setTimeout(() => useToasts.getState().remove(id), level === 'error' ? 9000 : 5000)
}

export const reason = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** Ejecuta una acción del usuario: si falla lo dice, y nunca deja una promesa rota sin atender. */
export async function attempt<T>(work: Promise<T>, done?: string): Promise<T | undefined> {
  try {
    const result = await work
    if (done) toast(done)
    return result ?? (true as T)
  } catch (error) {
    const details = error instanceof ApiError && Array.isArray(error.details) ? error.details : []
    toast(reason(error), 'error', { detail: details.slice(1, 4).map((d) => d.message ?? String(d)).join(' · ') || undefined })
    return undefined
  }
}

/* ── Estado en directo ─────────────────────────────────────────────── */
export interface Live {
  link: 'connecting' | 'online' | 'offline'
  activity: Record<string, Activity>
  /** Texto que va llegando, por mensaje. */
  drafts: Record<string, string>
  model: { model: string; role: string } | null
}
export const useLive = create<Live>(() => ({ link: 'connecting', activity: {}, drafts: {}, model: null }))

/* ── Superficies globales ──────────────────────────────────────────── */
export const useSurface = create<{ search: boolean; inbox: boolean; menu: boolean }>(() => ({ search: false, inbox: false, menu: false }))
export const openSearch = () => useSurface.setState({ search: true })
export const openInbox = () => useSurface.setState({ inbox: true })
