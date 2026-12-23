import { describe, expect, it } from 'vitest'
import type { Mood } from '../app/shell'
import { dayName } from '../features/activity'
import { parseCsv } from '../features/artifact'
import { bucket } from '../features/chat'
import { arrange, headline } from '../features/home'
import { highlight } from '../features/knowledge'
import { monthGrid, placed } from '../features/project-views'
import { query } from '../lib/api'
import { affected } from '../lib/live'

describe('Command Center', () => {
  const calm: Mood = { offline: false, needs: 0, working: [] } as unknown as Mood
  const agents = [{ id: 'researcher', name: 'Investigador' }]
  it('el titular cuenta lo que pasa de verdad, lo urgente primero', () => {
    expect(headline(calm, agents, true)).toBe('Todo en orden')
    expect(headline(calm, agents, false)).toBe('Falta el modelo')
    expect(headline({ ...calm, working: ['researcher'] }, agents, true)).toBe('Investigador trabajando')
    expect(headline({ ...calm, working: ['researcher', 'jarvis'] }, agents, true)).toBe('2 agentes trabajando')
    expect(headline({ ...calm, working: ['jarvis'], needs: 2 }, agents, true)).toBe('Necesito 2 decisiones tuyas')
    expect(headline({ ...calm, offline: true, needs: 1 }, agents, true)).toBe('Sin conexión')
  })
  it('respeta el orden guardado, añade los paneles nuevos y descarta los que ya no existen', () => {
    const all = arrange([])
    const saved = [{ ...all[2]!, hidden: true }, { id: 'antiguo', span: 1, hidden: false } as (typeof all)[number]]
    const slots = arrange(saved)
    expect(slots[0]).toEqual({ ...all[2], hidden: true })
    expect(slots.map((s) => s.id).sort()).toEqual(all.map((s) => s.id).sort())
  })
})

describe('proyectos', () => {
  it('coloca una tarjeta entre sus vecinas sin mover las demás', () => {
    const list = [{ position: 10 }, { position: 20 }]
    expect([placed(list, 1), placed(list, 0), placed(list, 2), placed([], 0)]).toEqual([15, 10 - 1024, 20 + 1024, 1024])
  })
  it('dibuja meses en semanas completas de lunes a domingo', () => {
    const december = monthGrid('2026-12')
    expect([december[0], december.at(-1), december.length]).toEqual(['2026-11-30', '2027-01-03', 35])
    expect(monthGrid('2027-02')).toHaveLength(28)
    expect(new Set(monthGrid('2026-03')).size).toBe(42)
  })
})

describe('listas y búsquedas', () => {
  it('agrupa las conversaciones por fecha', () => {
    expect(['2026-12-23', '2026-12-22', '2026-12-18', '2026-12-01', '2026-06-01'].map((d) => bucket(d, '2026-12-23'))).toEqual(['Hoy', 'Ayer', 'Esta semana', 'Este mes', 'Antes'])
  })
  it('nombra los días del registro', () => {
    expect([dayName('2026-12-23', '2026-12-23'), dayName('2026-12-22', '2026-12-23'), dayName('2026-12-20', '2026-12-23')]).toEqual(['Hoy', 'Ayer', 'Domingo, 20 de diciembre'])
  })
  it('resalta sin distinguir tildes ni plurales y sin perder una letra', () => {
    const text = 'La FOTOGRAFÍA y las fotografías cuestan 1.800 €'
    const parts = highlight(text, 'fotografia')
    expect(parts.filter((p) => typeof p !== 'string')).toHaveLength(2)
    expect(parts.map((p) => (typeof p === 'string' ? p : (p as { props: { children: string } }).props.children)).join('')).toBe(text)
  })
  it('lee CSV con comillas, punto y coma y saltos dentro de una celda', () => {
    expect(parseCsv('a;b\n"uno; dos";"dice ""hola"""\r\n3;4\n')).toEqual([['a', 'b'], ['uno; dos', 'dice "hola"'], ['3', '4']])
    expect(parseCsv('a,b\n"x\ny",2')).toEqual([['a', 'b'], ['x\ny', '2']])
    expect(parseCsv(Array.from({ length: 500 }, (_, i) => `${i},x`).join('\n'), 10)).toHaveLength(11)
  })
  it('solo manda los filtros que tienen valor', () => {
    expect(query('/runs', { status: 'active', agent: '', limit: 0, archived: false, project: null })).toBe('/runs?status=active&limit=0')
    expect(query('/runs', { status: '' })).toBe('/runs')
  })
  it('sabe qué datos envejecen con cada suceso', () => {
    expect(affected('approval.requested')).toContain('/approvals')
    expect(affected('memory.created')).toEqual(['/memories', '/overview'])
    expect(affected('algo.desconocido')).toEqual([])
  })
})
