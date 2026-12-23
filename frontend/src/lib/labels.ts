import type { MemoryType, Priority, ProjectStatus, RunStatus, TaskStatus } from './types'

export type Tone = 'idle' | 'cold' | 'warm' | 'good' | 'bad' | 'caution'

export const TASK_STATUS: Record<TaskStatus, { name: string; tone: Tone }> = {
  backlog: { name: 'Ideas', tone: 'idle' },
  todo: { name: 'Por hacer', tone: 'idle' },
  in_progress: { name: 'En curso', tone: 'cold' },
  review: { name: 'Por revisar', tone: 'warm' },
  blocked: { name: 'Bloqueada', tone: 'bad' },
  done: { name: 'Hecha', tone: 'good' },
  cancelled: { name: 'Descartada', tone: 'idle' },
}

export const PRIORITY: Record<Priority, { name: string; rank: number }> = {
  critical: { name: 'Crítica', rank: 3 },
  high: { name: 'Alta', rank: 2 },
  medium: { name: 'Media', rank: 1 },
  low: { name: 'Baja', rank: 0 },
}

export const PROJECT_STATUS: Record<ProjectStatus, { name: string; tone: Tone }> = {
  planning: { name: 'En preparación', tone: 'idle' },
  active: { name: 'En marcha', tone: 'cold' },
  paused: { name: 'En pausa', tone: 'caution' },
  completed: { name: 'Completado', tone: 'good' },
  archived: { name: 'Archivado', tone: 'idle' },
}

export const RUN_STATUS: Record<RunStatus, { name: string; tone: Tone }> = {
  queued: { name: 'En cola', tone: 'idle' },
  planning: { name: 'Preparando el plan', tone: 'cold' },
  awaiting_plan: { name: 'Plan por aprobar', tone: 'warm' },
  running: { name: 'En marcha', tone: 'cold' },
  waiting_approval: { name: 'Esperan tu permiso', tone: 'warm' },
  paused: { name: 'En pausa', tone: 'caution' },
  completed: { name: 'Terminada', tone: 'good' },
  failed: { name: 'Fallida', tone: 'bad' },
  cancelled: { name: 'Cancelada', tone: 'idle' },
}
export const OPEN_RUNS: RunStatus[] = ['queued', 'planning', 'awaiting_plan', 'running', 'waiting_approval']

/** Herramientas que crean o modifican algo cuyo último intento falló o no se autorizó. */
export const undone = <T extends { name: string; level: number }>(calls: { tool: string; status: string }[], tools: T[]): T[] =>
  tools.filter((t) => (t.level === 1 || t.level === 2) && ['error', 'denied'].includes(calls.findLast((c) => c.tool === t.name)?.status ?? ''))

export const STEP_STATUS: Record<string, { name: string; tone: Tone }> = {
  pending: { name: 'Pendiente', tone: 'idle' },
  running: { name: 'Trabajando', tone: 'cold' },
  auditing: { name: 'En revisión', tone: 'cold' },
  interrupted: { name: 'Interrumpida', tone: 'caution' },
  waiting_approval: { name: 'Espera tu permiso', tone: 'warm' },
  ok: { name: 'Hecho', tone: 'good' },
  completed: { name: 'Terminada', tone: 'good' },
  failed: { name: 'Fallida', tone: 'bad' },
  error: { name: 'Error', tone: 'bad' },
  timeout: { name: 'Sin tiempo', tone: 'bad' },
  denied: { name: 'Denegada', tone: 'caution' },
  skipped: { name: 'Omitida', tone: 'idle' },
  cancelled: { name: 'Cancelada', tone: 'idle' },
}

export const MEMORY_TYPE: Record<MemoryType, { name: string; many: string }> = {
  preference: { name: 'Preferencia', many: 'Preferencias' },
  semantic: { name: 'Hecho', many: 'Hechos' },
  episodic: { name: 'Episodio', many: 'Episodios' },
  project: { name: 'De proyecto', many: 'De proyectos' },
}

export const MODE = { auto: 'Permitir', ask: 'Preguntar', deny: 'Bloquear' } as const
export const LEVELS = ['Consultar', 'Crear', 'Modificar', 'Ejecutar', 'Salir a internet'] as const
export const ACTIVITY = { idle: 'Disponible', thinking: 'Pensando', tool: 'Usando una herramienta', waiting: 'Espera tu permiso' } as const

/** «agent:coder» → el nombre del agente; el resto son funciones internas. */
export function roleName(role: string, agents: { id: string; name: string }[] = []): string {
  if (role.startsWith('agent:')) return agents.find((a) => a.id === role.slice(6))?.name ?? role.slice(6)
  return { planner: 'Planificar misiones', auditor: 'Auditar resultados', memory: 'Memoria', default: 'General', synthesis: 'Presentar resultados' }[role] ?? role
}
