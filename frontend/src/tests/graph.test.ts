import { expect, it } from 'vitest'
import { reaches, tidy } from '../lib/graph'

const links = [
  { source: 'a', target: 'b' },
  { source: 'a', target: 'c' },
  { source: 'b', target: 'd' },
  { source: 'c', target: 'd' },
]

it('detecta si una conexión cerraría un bucle', () => {
  expect(reaches(links, 'a', 'd')).toBe(true)
  expect(reaches(links, 'd', 'a')).toBe(false)
  expect(reaches(links, 'b', 'b')).toBe(true)
  expect(reaches([...links, { source: 'd', target: 'a' }], 'b', 'z')).toBe(false)
})

it('ordena por turnos de izquierda a derecha y centra las columnas cortas', () => {
  expect(tidy(['a', 'b', 'c', 'd'], links, { x: 100, y: 10 })).toEqual({ a: { x: 0, y: 5 }, b: { x: 100, y: 0 }, c: { x: 100, y: 10 }, d: { x: 200, y: 5 } })
})

it('cada paso va detrás del más lejano de los que espera', () => {
  const at = tidy(['a', 'b', 'c'], [{ source: 'a', target: 'c' }, { source: 'a', target: 'b' }, { source: 'b', target: 'c' }], { x: 1, y: 1 })
  expect([at.a!.x, at.b!.x, at.c!.x]).toEqual([0, 1, 2])
})

it('no se queda colgado con un bucle ni pierde nodos sueltos', () => {
  const at = tidy(['a', 'b', 'c'], [{ source: 'a', target: 'b' }, { source: 'b', target: 'a' }], { x: 1, y: 1 })
  expect(Object.keys(at).sort()).toEqual(['a', 'b', 'c'])
})
