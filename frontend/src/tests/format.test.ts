import { describe, expect, it, vi } from 'vitest'
import { addDays, ago, between, bytes, date, daysBetween, decimal, due, duration, isoDay, moment, plural, limits, schedule, short, toDate } from '../lib/format'
import { undone } from '../lib/labels'

const clean = (text: string) => text.replace(/[\u00a0\u202f]/g, ' ')

describe('números', () => {
  it('escribe cantidades como en español', () => {
    expect(short(9_999)).toBe('9999')
    expect(clean(short(400_000))).toBe('400 mil')
    expect(plural(1, 'tarea', 'tareas')).toBe('1 tarea')
    expect(plural(0, 'tarea', 'tareas')).toBe('0 tareas')
    expect(decimal(3.14159)).toBe('3,1')
  })
  it('elige la unidad de los tamaños', () => {
    expect(bytes(223)).toBe('223 B')
    expect(bytes(389_120)).toBe('389 kB')
    expect(bytes(6_550_000_000)).toBe('6,6 GB')
  })
  it('expresa duraciones de milisegundos a horas', () => {
    expect([duration(0.7), duration(2.6), duration(45), duration(60), duration(125), duration(7_500)]).toEqual(['700 ms', '2,6 s', '45 s', '1 min', '2 min 5 s', '2 h 5 min'])
    expect(duration(null)).toBe('')
    expect(between('2026-12-23T10:00:00Z', '2026-12-23T10:01:30Z')).toBe('1 min 30 s')
  })
})

describe('fechas', () => {
  it('trata los días como días del calendario, también con el cambio de hora', () => {
    expect(isoDay(toDate('2026-03-29'))).toBe('2026-03-29')
    expect(addDays('2026-03-28', 2)).toBe('2026-03-30')
    expect(daysBetween('2026-03-28', '2026-03-30')).toBe(2)
    expect(daysBetween('2026-10-24', '2026-10-26')).toBe(2)
    expect(addDays('2028-02-28', 1)).toBe('2028-02-29')
  })
  it('solo escribe el año cuando hace falta', () => {
    vi.useFakeTimers({ now: new Date('2026-12-23T12:00:00') })
    expect(date('2027-01-12')).toBe('12 ene')
    expect(date('2028-01-12')).toBe('12 ene 2028')
    expect(date('2025-12-01')).toBe('1 dic 2025')
    expect(date(null)).toBe('')
    vi.useRealTimers()
  })
  it('dice los vencimientos con palabras', () => {
    expect([due('2026-12-22', '2026-12-23'), due('2026-12-23', '2026-12-23'), due('2026-12-24', '2026-12-23'), due('2026-12-28', '2026-12-23')]).toEqual(['ayer', 'hoy', 'mañana', 'dentro de 5 días'])
  })
  it('dice cuánto hace de algo', () => {
    const now = Date.parse('2026-12-23T12:00:00Z')
    expect([ago('2026-12-23T11:59:40Z', now), ago('2026-12-23T11:45:00Z', now), ago('2026-12-23T09:00:00Z', now), ago('2026-12-23T12:00:10Z', now)]).toEqual(['ahora', 'hace 15 minutos', 'hace 3 horas', 'enseguida'])
  })
  it.each([
    ['2026-12-23T10:28:00', '2026-12-24T09:00:00', 'mañana'], // 22 horas y media
    ['2026-12-23T10:28:00', '2026-12-23T23:00:00', 'dentro de 13 horas'],
    ['2026-12-23T22:00:00', '2026-12-24T07:00:00', 'dentro de 9 horas'],
    ['2026-12-23T23:00:00', '2026-12-25T00:30:00', 'pasado mañana'], // 25 horas y media
    ['2026-12-23T10:28:00', '2026-12-22T20:00:00', 'ayer'],
    ['2026-12-23T10:28:00', '2026-12-31T09:00:00', '31 dic'],
  ])('a las %s, %s es «%s»', (now, when, said) => {
    vi.useFakeTimers({ now: new Date(now) })
    expect(ago(when)).toBe(said)
    vi.useRealTimers()
  })
})

it('lee los horarios habituales y deja los raros como están', () => {
  expect([schedule('0 9 * * *'), schedule('30 8 * * 1-5'), schedule('0 8 * * 1'), schedule('*/15 * * * *'), schedule('5 * * * *'), schedule('0 7 1 * *')]).toEqual([
    'Cada día a las 9:00',
    'De lunes a viernes a las 8:30',
    'Cada lunes a las 8:00',
    'Cada 15 minutos',
    'Cada hora, en el minuto 5',
    'El día 1 de cada mes a las 7:00',
  ])
  expect(schedule('0 9 1-7 * 1')).toBe('0 9 1-7 * 1')
})

describe('citas', () => {
  it('dice el día y la hora de una cita, con el año solo si queda lejos', () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 23, 10, 30) })
    expect(moment('2026-12-24T09:05')).toBe('jueves, 24 de diciembre, a las 9:05')
    expect(moment('2028-01-06T18:30')).toBe('jueves, 6 de enero de 2028, a las 18:30')
    expect(moment('')).toBe('')
    vi.useRealTimers()
  })
  it('cuenta con palabras los horarios que crea un recordatorio', () => {
    expect(schedule('0 9 3 5 *')).toBe('Cada 3 de mayo a las 9:00')
    expect(schedule('30 2,10,18 * * *')).toBe('Cada día a las 2:30, 10:30 y 18:30')
    expect(schedule('15 1,13 * * *')).toBe('Cada día a la 1:15 y 13:15')
    expect(schedule('0 1 * * 1')).toBe('Cada lunes a la 1:00')
    expect(schedule('0 * * * *')).toBe('Cada hora en punto')
    expect(schedule('0 9 1 * *')).toBe('El día 1 de cada mes a las 9:00')
  })
  it.each([
    ['0 19 * * 2,4', 'Cada martes y jueves a las 19:00'],
    ['0 9 * * 0,6', 'Cada sábado y domingo a las 9:00'],
    ['0 9 * * 1-6', 'De lunes a sábado a las 9:00'],
    ['0 9 * * 5-7', 'De viernes a domingo a las 9:00'],
    ['0 9 * * 1#1', 'El primer lunes de cada mes a las 9:00'],
    ['0 18 * * 5L', 'El último viernes de cada mes a las 18:00'],
    ['0 9 * * 1#1,5L', 'El primer lunes y el último viernes de cada mes a las 9:00'],
    ['0 9 L * *', 'El último día de cada mes a las 9:00'],
    ['0 9 1,15 * *', 'Los días 1 y 15 de cada mes a las 9:00'],
    ['0 9 1,L * *', 'Los días 1 y último de cada mes a las 9:00'],
    ['0 9 31 * *', 'El día 31 (o el último) de cada mes a las 9:00'],
    ['13,43 * * * *', 'Cada 30 minutos'],
    ['*/20 9,10,11 * * *', 'Cada 20 minutos, de 9:00 a 11:40'],
    ['0 9,10,11,12 * * 1-5', 'Cada hora, de 9:00 a 12:00, de lunes a viernes'],
    ['0 9,11 * * 1-5', 'De lunes a viernes a las 9:00 y 11:00'],
    ['0 9 LW * *', 'El último día laborable de cada mes a las 9:00'],
    ['0 9,10,11,12,13,16,17,18,19 * * *', 'Cada hora, de 9:00 a 13:00 y de 16:00 a 19:00'],
    ['*/30 9,10,16,17 * * *', 'Cada 30 minutos, de 9:00 a 10:30 y de 16:00 a 17:30'],
  ])('dice «%s» como lo dice el servidor', (cron, text) => expect(schedule(cron)).toBe(text))
  it.each(['5,10 * * * *', '0 9-17 * * *', '0 9 1-7 * 1', 'cada rato', ''])('deja «%s» como está', (cron) => expect(schedule(cron)).toBe(cron))
  it('dice desde cuándo y hasta cuándo', () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 23, 10, 30) })
    expect(limits('', '')).toBe('')
    expect(limits('2026-12-28T00:00', '2027-01-03T23:59')).toBe(', desde el 28 de diciembre, hasta el 3 de enero')
    expect(limits(undefined, '2028-01-03T10:05')).toBe(', hasta el 3 de enero de 2028 a las 10:05')
    expect(limits('2026-12-23T17:00', '')).toBe(', desde hoy a las 17:00')
    expect(limits('', '2026-12-23T23:59')).toBe(', solo hoy')
    expect(limits('2026-12-24T00:00', '2026-12-24T23:59')).toBe(', solo el 24 de diciembre')
    expect(limits('2026-12-24T09:00', '2026-12-24T23:59')).toBe(', desde el 24 de diciembre a las 9:00, hasta el 24 de diciembre')
    vi.useRealTimers()
  })
})

describe('lo que no llegó a hacerse', () => {
  const tools = [
    { name: 'reminder_create', level: 1 },
    { name: 'reminder_cancel', level: 2 },
    { name: 'memory_search', level: 0 },
    { name: 'code_run', level: 3 },
  ]
  const calls = (...list: [string, string][]) => undone(list.map(([tool, status]) => ({ tool, status })), tools).map((t) => t.name)
  it('señala lo que falló o no se autorizó, si al final no salió bien', () => {
    expect(calls(['reminder_create', 'error'], ['reminder_create', 'ok'])).toEqual([])
    expect(calls(['reminder_create', 'ok'], ['reminder_cancel', 'denied'])).toEqual(['reminder_cancel'])
    expect(calls(['reminder_create', 'error'], ['reminder_create', 'error'])).toEqual(['reminder_create'])
  })
  it('no molesta con las consultas ni con el código, que ya explican su resultado', () => {
    expect(calls(['memory_search', 'error'], ['code_run', 'denied'])).toEqual([])
  })
})
