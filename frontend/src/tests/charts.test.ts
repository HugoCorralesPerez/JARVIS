import { expect, it } from 'vitest'
import { ticks } from '../ui/charts'

it.each([
  [0, [0, 1]],
  [1, [0, 1]],
  [3, [0, 1, 2, 3]],
  [7, [0, 2, 4, 6, 8]],
  [6201, [0, 2000, 4000, 6000, 8000]],
  [100, [0, 25, 50, 75, 100]],
])('divide un eje que llega a %i en pasos redondos', (max, expected) => {
  expect(ticks(max)).toEqual(expected)
})

it('siempre cubre el máximo sin pasarse de divisiones', () => {
  for (let max = 1; max < 50_000; max = Math.ceil(max * 1.37)) {
    const marks = ticks(max)
    expect(marks.at(-1)).toBeGreaterThanOrEqual(max)
    expect(marks.length).toBeLessThanOrEqual(6)
  }
})
