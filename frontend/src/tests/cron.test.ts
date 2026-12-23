import { expect, it } from 'vitest'
import { readCron, writeCron } from '../lib/cron'

it.each(['0 9 * * *', '30 8 * * 1-5', '0 8 * * 1', '*/15 * * * *', '5 * * * *', '45 23 31 * *', '0 0 * * 0'])('lee y vuelve a escribir «%s» sin cambiarlo', (cron) => {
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
