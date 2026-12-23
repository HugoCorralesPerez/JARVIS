import { describe, expect, it } from 'vitest'
import { eventData, outputs, readable, summary, variables } from '../features/flow-blocks'
import { toFlow, toGraph } from '../features/flow-builder'
import { dropTask, raiseTask } from '../features/run'
import type { Graph } from '../lib/types'

const graph: Graph = {
  nodes: [
    { id: 'n1', type: 'trigger.document', label: '', config: { folder: 'Facturas' }, position: { x: 0, y: 0 } },
    { id: 'n2', type: 'action.agent', label: 'Leer', config: { agent_id: 'researcher', task: 'Lee {{trigger.document.title}}' }, position: { x: 350, y: 0 } },
    { id: 'n3', type: 'logic.condition', label: '', config: { left: '{{nodes.n2.text}}', op: 'contains', right: 'urgente' }, position: { x: 700, y: 0 } },
    { id: 'n4', type: 'action.notify', label: '', config: { title: 'Aviso' }, position: { x: 1050, y: 0 } },
  ],
  edges: [
    { id: 'e1', source: 'n1', target: 'n2', branch: '' },
    { id: 'e2', source: 'n2', target: 'n3', branch: '' },
    { id: 'e3', source: 'n3', target: 'n4', branch: 'true' },
    { id: 'e4', source: 'n2', target: 'n4', branch: 'error' },
  ],
}

describe('constructor visual', () => {
  it('abrir y guardar un flujo lo deja idéntico', () => {
    const { nodes, edges } = toFlow(graph)
    expect(toGraph(nodes, edges)).toEqual(graph)
  })
  it('un bloque solo puede usar datos de los que van antes', () => {
    const keys = (id: string) => variables(graph, id).map(([k]) => k)
    expect(keys('n1')).toEqual(['now.date', 'now.time'])
    expect(keys('n2')).toContain('trigger.document.title')
    expect(keys('n2')).not.toContain('nodes.n2.text')
    expect(keys('n4')).toEqual(expect.arrayContaining(['trigger.document.folder', 'nodes.n2.text']))
  })
  it('en el lienzo se leen palabras, no claves', () => {
    expect(readable('Resumen de {{ trigger.document.title }} a {{now.date}}: {{nodes.n2.text}}')).toBe('Resumen de [título del documento] a [fecha de hoy]: [resultado anterior]')
  })
  it('resume cada bloque con su configuración', () => {
    const info = { agents: [{ id: 'researcher', name: 'Investigador' }], tools: [], projects: [], events: [] } as unknown as Parameters<typeof summary>[2]
    expect(summary('trigger.document', { folder: 'Facturas' }, info)).toBe('En la carpeta Facturas')
    expect(summary('action.agent', { agent_id: 'researcher', task: 'Lee' }, info)).toBe('Investigador: Lee')
    expect(summary('action.agent', {}, info)).toBe('')
  })
  it('cada tipo de bloque ofrece sus salidas', () => {
    expect(outputs('logic.condition').map(([b]) => b)).toEqual(['true', 'false'])
    expect(outputs('action.tool').map(([b]) => b)).toEqual(['', 'error'])
    expect(outputs('trigger.schedule')).toHaveLength(1)
    expect(eventData('task.completed').map(([k]) => k)).toContain('task.title')
  })
})

describe('cambiar el plan de una misión', () => {
  const task = (title: string, ...depends_on: number[]) => ({ title, agent: 'analyst', instructions: '', deliverable: '', depends_on })
  const plan = [task('A'), task('B', 1), task('C', 1, 2), task('D', 3)]
  const shape = (tasks: typeof plan) => tasks.map((t) => [t.title, ...t.depends_on])
  it('al quitar un paso se renumeran las dependencias', () => {
    expect(shape(dropTask(plan, 1))).toEqual([['A'], ['C', 1], ['D', 2]])
    expect(shape(dropTask(plan, 0))).toEqual([['B'], ['C', 1], ['D', 2]])
  })
  it('al subir un paso deja de esperar a lo que queda detrás', () => {
    expect(shape(raiseTask(plan, 1))).toEqual([['B'], ['A'], ['C', 2, 1], ['D', 3]])
    expect(shape(raiseTask(plan, 3))).toEqual([['A'], ['B', 1], ['D'], ['C', 1, 2]])
  })
})
