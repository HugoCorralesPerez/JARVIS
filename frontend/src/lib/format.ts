const locale = 'es-ES'
const number = new Intl.NumberFormat(locale)
const compact = new Intl.NumberFormat(locale, { notation: 'compact', maximumFractionDigits: 1 })
const relative = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
const day = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short' })
const dayYear = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', year: 'numeric' })
const dayMonth = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long' })
const weekDay = new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'long' })
const clock = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' })
const full = new Intl.DateTimeFormat(locale, { dateStyle: 'long', timeStyle: 'short' })

export const count = (value: number) => number.format(Math.round(value))
export const short = (value: number) => (Math.abs(value) < 10_000 ? count(value) : compact.format(value))
export const plural = (n: number, one: string, many: string) => `${count(n)} ${n === 1 ? one : many}`
export const decimal = (value: number, digits = 1) => value.toLocaleString(locale, { maximumFractionDigits: digits })

/** Las fechas sin hora («2026-12-23») son días del calendario del usuario, no instantes en UTC. */
export const toDate = (value: string | number) =>
  typeof value === 'number' ? new Date(value * 1000) : new Date(value.length === 10 ? `${value}T00:00:00` : value)

export const isoDay = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
export const addDays = (iso: string, days: number) => {
  const date = toDate(iso)
  date.setDate(date.getDate() + days)
  return isoDay(date)
}
/** Días naturales entre dos fechas; el redondeo absorbe los cambios de hora. */
export const daysBetween = (from: string, to: string) => Math.round((toDate(to).getTime() - toDate(from).getTime()) / 86_400_000)

export function date(value: string | number | null | undefined): string {
  if (!value) return ''
  const when = toDate(value)
  // El año solo se escribe cuando hace falta: en diciembre, «12 ene» ya se entiende.
  const near = when.getFullYear() === new Date().getFullYear() || Math.abs(when.getTime() - Date.now()) < 180 * 86_400_000
  return (near ? day : dayYear).format(when)
}
export const time = (value: string) => clock.format(toDate(value))
export const dateTime = (value: string | number) => full.format(toDate(value))

/** «a las 9:00», «a la 1:30». */
const at = (hour: number | string, minute: number | string) => `a la${+hour === 1 ? '' : 's'} ${+hour}:${String(minute).padStart(2, '0')}`

/** «jueves, 24 de diciembre, a las 9:00». El año solo si la fecha queda lejos. */
export function moment(value: string): string {
  const when = toDate(value)
  if (Number.isNaN(when.getTime())) return ''
  const far = Math.abs(when.getTime() - Date.now()) > 180 * 86_400_000
  return `${weekDay.format(when)}${far ? ` de ${when.getFullYear()}` : ''}, ${at(when.getHours(), when.getMinutes())}`
}

export function ago(value: string | null | undefined, now = Date.now()): string {
  if (!value) return ''
  const seconds = (toDate(value).getTime() - now) / 1000
  const size = Math.abs(seconds)
  if (size < 45) return seconds > 0 ? 'enseguida' : 'ahora'
  if (size < 3600) return relative.format(Math.round(seconds / 60), 'minute')
  if (size < 86_400) return relative.format(Math.round(seconds / 3600), 'hour')
  if (size < 86_400 * 7) return relative.format(Math.round(seconds / 86_400), 'day')
  return date(value)
}

/** «hoy», «mañana», «en 3 días», «hace 2 días»: para vencimientos. */
export function due(value: string, today = isoDay(new Date())): string {
  const days = daysBetween(today, value)
  return Math.abs(days) <= 6 ? relative.format(days, 'day') : date(value)
}

export function bytes(value: number): string {
  if (value < 1000) return `${value} B`
  const units = ['kB', 'MB', 'GB', 'TB']
  const power = Math.min(Math.floor(Math.log10(value) / 3), units.length)
  return `${decimal(value / 1000 ** power, power > 1 ? 1 : 0)} ${units[power - 1]}`
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null) return ''
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`
  if (seconds < 60) return `${decimal(seconds, seconds < 10 ? 1 : 0)} s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min${seconds % 60 >= 1 ? ` ${Math.round(seconds % 60)} s` : ''}`
  return `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`
}

export const between = (from: string | null, to: string | null) =>
  from ? duration((toDate(to ?? new Date().toISOString()).getTime() - toDate(from).getTime()) / 1000) : ''

/** Convierte un horario cron sencillo en una frase; si no lo es, devuelve el propio cron. */
export function schedule(cron: string): string {
  const [minute, hour, dayOfMonth, month, weekday] = cron.trim().split(/\s+/)
  const names = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
  const fixed = (v?: string): v is string => !!v && /^\d+$/.test(v)
  if (fixed(month) && fixed(dayOfMonth) && weekday === '*' && fixed(hour) && fixed(minute))
    return `Cada ${dayMonth.format(new Date(2028, +month - 1, +dayOfMonth))} ${at(hour, minute)}`
  if (minute === '0' && hour === '*' && dayOfMonth === '*' && month === '*' && weekday === '*') return 'Cada hora en punto'
  const hours = hour?.includes(',') && fixed(minute) && dayOfMonth === '*' && month === '*' && weekday === '*' ? hour.split(',').map((h) => at(h, minute)) : []
  if (hours.length) return `Cada día ${hours.map((h, n) => (n ? h.split(' ').at(-1) : h)).join(', ').replace(/, ([^,]+)$/, ' y $1')}`
  if (month !== '*') return cron
  const every = minute?.match(/^\*\/(\d+)$/)
  if (every && hour === '*' && dayOfMonth === '*' && weekday === '*') return `Cada ${every[1]} minutos`
  if (!fixed(minute)) return cron
  if (hour === '*' && dayOfMonth === '*' && weekday === '*') return `Cada hora, en el minuto ${minute}`
  if (!fixed(hour)) return cron
  const time = at(hour, minute)
  if (dayOfMonth === '*' && weekday === '*') return `Cada día ${time}`
  if (dayOfMonth === '*' && weekday === '1-5') return `De lunes a viernes ${time}`
  if (dayOfMonth === '*' && fixed(weekday)) return `Cada ${names[+weekday]} ${time}`
  if (weekday === '*' && fixed(dayOfMonth)) return `El día ${dayOfMonth} de cada mes ${time}`
  return cron
}
