/** Horarios sin tener que saber cron: se leen y se escriben los casos habituales; el resto queda como texto. */
export type CronMode = 'minutes' | 'hour' | 'day' | 'weekdays' | 'week' | 'month' | 'custom'

export interface CronParts {
  mode: CronMode
  /** Hora local, «09:00». */
  at: string
  /** Uno o varios, en orden: «1» o «2,4». El domingo es 0. */
  weekday: string
  day: string
  every: string
  text: string
}

const START: CronParts = { mode: 'day', at: '09:00', weekday: '1', day: '1', every: '15', text: '0 9 * * *' }
const fixed = (v?: string): v is string => !!v && /^\d{1,2}$/.test(v)
const pad = (v: string) => v.padStart(2, '0')
const inOrder = (days: string[]) => [...new Set(days.map((d) => String(+d % 7)))].sort((a, b) => ((+a + 6) % 7) - ((+b + 6) % 7)).join(',')

/** «1,3» o «1-6» como lista de días; vacío si es otra cosa. */
function weekdays(v = ''): string {
  const [, from, to] = v.match(/^([0-7])-([0-7])$/) ?? []
  if (from && to) return inOrder(Array.from({ length: Math.max(0, +to - +from + 1) }, (_, i) => String(+from + i)))
  return /^[0-7](,[0-7])*$/.test(v) ? inOrder(v.split(',')) : ''
}

/** Añade o quita un día. Siempre queda al menos uno. */
export function toggleDay(days: string, day: string): string {
  const now = days.split(',')
  return inOrder(now.includes(day) ? (now.length > 1 ? now.filter((d) => d !== day) : now) : [...now, day])
}

export function readCron(cron: string): CronParts {
  const base = { ...START, text: cron }
  const [minute, hour, day, month, weekday, extra] = cron.trim().split(/\s+/)
  const custom = { ...base, mode: 'custom' as const }
  if (!minute || extra !== undefined || month !== '*') return custom
  const every = minute.match(/^\*\/(\d{1,2})$/)?.[1]
  if (every && hour === '*' && day === '*' && weekday === '*') return { ...base, mode: 'minutes', every }
  if (!fixed(minute)) return custom
  if (hour === '*' && day === '*' && weekday === '*') return { ...base, mode: 'hour', at: `00:${pad(minute)}` }
  if (!fixed(hour)) return custom
  const at = `${pad(hour)}:${pad(minute)}`
  if (day === '*' && weekday === '*') return { ...base, mode: 'day', at }
  if (day === '*' && weekday === '1-5') return { ...base, mode: 'weekdays', at }
  if (day === '*' && weekdays(weekday)) return { ...base, mode: 'week', at, weekday: weekdays(weekday) }
  if (weekday === '*' && fixed(day)) return { ...base, mode: 'month', at, day }
  return custom
}

export function writeCron(p: CronParts): string {
  const [hour, minute] = p.at.split(':').map((v) => String(Number(v)))
  switch (p.mode) {
    case 'minutes':
      return `*/${p.every} * * * *`
    case 'hour':
      return `${minute} * * * *`
    case 'day':
      return `${minute} ${hour} * * *`
    case 'weekdays':
      return `${minute} ${hour} * * 1-5`
    case 'week':
      return `${minute} ${hour} * * ${p.weekday}`
    case 'month':
      return `${minute} ${hour} ${p.day} * *`
    case 'custom':
      return p.text
  }
}
