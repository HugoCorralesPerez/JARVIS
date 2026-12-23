/** Horarios sin tener que saber cron: se leen y se escriben los casos habituales; el resto queda como texto. */
export type CronMode = 'minutes' | 'hour' | 'day' | 'weekdays' | 'week' | 'month' | 'custom'

export interface CronParts {
  mode: CronMode
  /** Hora local, «09:00». */
  at: string
  weekday: string
  day: string
  every: string
  text: string
}

const START: CronParts = { mode: 'day', at: '09:00', weekday: '1', day: '1', every: '15', text: '0 9 * * *' }
const fixed = (v?: string): v is string => !!v && /^\d{1,2}$/.test(v)
const pad = (v: string) => v.padStart(2, '0')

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
  if (day === '*' && fixed(weekday)) return { ...base, mode: 'week', at, weekday: String(+weekday % 7) }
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
