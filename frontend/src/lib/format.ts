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
  // Pasado medio día manda el calendario: «mañana» se entiende mejor que «dentro de 23 horas», y 25 horas pueden ser pasado mañana.
  const days = daysBetween(isoDay(new Date(now)), isoDay(toDate(value)))
  if (size < 43_200 || !days) return relative.format(Math.round(seconds / 3600), 'hour')
  return Math.abs(days) <= 6 ? relative.format(days, 'day') : date(value)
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

const WEEK = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
const together = (words: string[]) => [words.slice(0, -1).join(', '), words.at(-1)].filter(Boolean).join(' y ')
const numbers = (v = '') => (/^\d+(,\d+)*$/.test(v) ? v.split(',').map(Number) : [])

/** «* * 2,4» → «cada martes y jueves». Vacío si no se sabe decir con palabras. */
function whichDays(date = '', month = '', weekday = ''): string {
  if (weekday === '*' && month === '*') {
    const known: Record<string, string> = { '*': 'cada día', L: 'el último día de cada mes', LW: 'el último día laborable de cada mes' }
    if (known[date]) return known[date]
    if (!/^\d+(,\d+)*(,L)?$/.test(date)) return ''
    const days = date.split(',').map((d) => (d === 'L' ? 'último' : d))
    // En los meses que no llegan a ese día, el servidor avisa el último.
    const short = days.some((d) => +d > 28) && !days.includes('último') ? ' (o el último)' : ''
    return `${days.length > 1 ? 'los días' : 'el día'} ${together(days)}${short} de cada mes`
  }
  if (weekday === '*') return /^\d+ \d+$/.test(`${date} ${month}`) ? `cada ${dayMonth.format(new Date(2028, +month - 1, +date))}` : ''
  if (date !== '*' || month !== '*') return ''
  if (/^[0-7](,[0-7])*$/.test(weekday)) return `cada ${together([...new Set(numbers(weekday).map((d) => (d + 6) % 7))].sort((a, b) => a - b).map((d) => WEEK[d + 1]!))}`
  if (/^[0-7]-[0-7]$/.test(weekday)) return `de ${WEEK[+weekday[0]!]} a ${WEEK[+weekday[2]!]}`
  if (!/^[0-7](#[1-5]|L)(,[0-7](#[1-5]|L))*$/.test(weekday)) return ''
  const order: Record<string, string> = { 1: 'primer', 2: 'segundo', 3: 'tercer', 4: 'cuarto', 5: 'quinto', L: 'último' }
  return `${together(weekday.split(',').map((d) => `el ${order[d.at(-1)!]} ${WEEK[+d[0]!]}`))} de cada mes`
}

/** «0» y «9,18» → «a las 9:00 y 18:00»; «*\/15» y «*» → «cada 15 minutos». */
function whatTimes(minute = '', hour = ''): string {
  const step = minute.match(/^\*(?:\/(\d+))?$/)
  const minutes = step ? Array.from({ length: 60 }, (_, m) => m).filter((m) => m % Math.max(1, +(step[1] ?? 1)) === 0) : numbers(minute)
  const hours = numbers(hour)
  if (!minutes.length || !(hours.length || hour === '*')) return ''
  const first = minutes[0]!
  // «De 9 a 13 y de 16 a 19»: cada tramo de horas seguidas, con su principio y su final.
  const spans: number[][] = []
  for (const h of hours) spans.at(-1)?.at(-1) === h - 1 ? spans.at(-1)!.push(h) : spans.push([h])
  const clock = (h: number, m: number) => `${h}:${String(m).padStart(2, '0')}`
  const ranges = spans.map((s) => `de ${clock(s[0]!, first)} a ${clock(s.at(-1)!, minutes.at(-1)!)}`).join(' y ')
  if (minutes.length === 1) {
    if (!hours.length) return first ? `cada hora, en el minuto ${first}` : 'cada hora en punto'
    if (hours.length > 3 && spans.every((s) => s.length > 2)) return `cada hora, ${ranges}`
    return together([at(hours[0]!, first), ...hours.slice(1).map((h) => clock(h, first))])
  }
  const gap = minutes[1]! - first
  if (first >= gap || first + gap * minutes.length < 60 || !minutes.every((m, i) => m === first + gap * i)) return ''
  const every = gap > 1 ? `cada ${gap} minutos` : 'cada minuto'
  return hours.length ? `${every}, ${ranges}` : every
}

/** Un horario cron, con palabras. Si no se sabe decir, el propio cron. */
export function schedule(cron: string): string {
  const [minute, hour, ...rest] = cron.trim().split(/\s+/)
  const [days, times] = [whichDays(...rest), whatTimes(minute, hour)]
  if (!days || !times) return cron
  const text = !times.startsWith('cada') ? `${days} ${times}` : days === 'cada día' ? times : `${times}, ${days}`
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** «, desde el 28 de diciembre, hasta el 3 de enero a las 10:30». La hora solo si no es el día entero. */
export function limits(since = '', until = ''): string {
  const say = (word: string, value: string, wholeDay: string) => {
    const when = toDate(value)
    if (!value || Number.isNaN(when.getTime())) return ''
    const far = Math.abs(when.getTime() - Date.now()) > 180 * 86_400_000
    const day = isoDay(when) === isoDay(new Date()) ? 'hoy' : `el ${dayMonth.format(when)}${far ? ` de ${when.getFullYear()}` : ''}`
    return `, ${word} ${day}${value.endsWith(wholeDay) ? '' : ` ${at(when.getHours(), when.getMinutes())}`}`
  }
  const start = since || `${isoDay(new Date())}T00:00`
  if (until.endsWith('23:59') && start === `${until.slice(0, 10)}T00:00`) return say('solo', until, '23:59')
  return say('desde', since, '00:00') + say('hasta', until, '23:59')
}
