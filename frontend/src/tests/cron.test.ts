import { expect, it } from 'vitest'
import { readCron, toggleDay, writeCron } from '../lib/cron'

it.each(['0 9 * * *', '30 8 * * 1-5', '0 8 * * 1', '*/15 * * * *', '5 * * * *', '45 23 31 * *', '0 0 * * 0', '0 19 * * 2,4', '0 9 * * 6,0'])('lee y vuelve a escribir «%s» sin cambiarlo', (cron) => {
  expect(readCron(cron).mode).not.toBe('custom')
  expect(writeCron(readCron(cron))).toBe(cron)
})

it.each(['0 9 * 1 *', '0 9,18 * * *', '0 0 9 * * *', 'cada día', '', '0 9 1 * 1'])('conserva «%s» como texto', (cron) => {
  expect(readCron(cron)).toMatchObject({ mode: 'custom', text: cron })
  expect(writeCron(readCron(cron))).toBe(cron)
})

it('entiende el domingo escrito como 7', () => {
  expect(writeCron(readCron('0 9 * * 7'))).toBe('0 9 * * 0')
})

it('entiende un tramo de la semana y permite quitar y poner días, pero no dejarla vacía', () => {
  expect(readCron('0 9 * * 1-6')).toMatchObject({ mode: 'week', weekday: '1,2,3,4,5,6' })
  expect(readCron('0 9 * * 5-7')).toMatchObject({ mode: 'week', weekday: '5,6,0' })
  expect([toggleDay('1', '4'), toggleDay('4', '1'), toggleDay('0', '6'), toggleDay('2,4', '2'), toggleDay('4', '4')]).toEqual(['1,4', '1,4', '6,0', '4', '4'])
})
