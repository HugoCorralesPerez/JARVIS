/** Las piezas del constructor: qué es cada una, cómo se resume en el lienzo y cómo se configura. */
import {
  AlarmClock,
  Bell,
  Bot,
  CalendarClock,
  FileInput,
  FileText,
  GitFork,
  Hand,
  Hourglass,
  ListPlus,
  type LucideIcon,
  MessageSquareText,
  MousePointerClick,
  Plus,
  Rocket,
  Trash2,
  Variable,
  Wrench,
  Zap,
} from 'lucide-react'
import { createContext, useContext, useRef, useState } from 'react'
import { useApi } from '../lib/data'
import { type CronMode, readCron, toggleDay, writeCron } from '../lib/cron'
import { duration, isoDay, limits, moment, schedule } from '../lib/format'
import type { Agent, Doc, Graph, GraphNode, Project, Tool } from '../lib/types'
import { Area, Button, Field, IconButton, Input, Item, Popover, Segmented, Select, Switch } from '../ui'

export type Config = Record<string, any>
export type Group = 'Cuándo' | 'Decidir' | 'Hacer'

interface Block {
  icon: LucideIcon
  group: Group
  name: string
  about: string
  config: Config
}
export const BLOCKS: Record<string, Block> = {
  'trigger.schedule': { icon: CalendarClock, group: 'Cuándo', name: 'Horario', about: 'A una hora o cada cierto tiempo', config: { cron: '0 9 * * *' } },
  'trigger.once': { icon: AlarmClock, group: 'Cuándo', name: 'Fecha concreta', about: 'Una sola vez, el día y la hora que elijas', config: { at: '' } },
  'trigger.document': { icon: FileInput, group: 'Cuándo', name: 'Documento añadido', about: 'Al entrar un archivo en Knowledge', config: {} },
  'trigger.event': { icon: Zap, group: 'Cuándo', name: 'Suceso', about: 'Cuando algo ocurre en JARVIS', config: { event: 'run.completed', filters: [] } },
  'trigger.manual': { icon: MousePointerClick, group: 'Cuándo', name: 'Inicio manual', about: 'Solo cuando pulsas Ejecutar', config: {} },
  'logic.condition': { icon: GitFork, group: 'Decidir', name: 'Condición', about: 'Sigue por un camino u otro', config: { left: '', op: 'contains', right: '' } },
  'logic.approval': { icon: Hand, group: 'Decidir', name: 'Tu visto bueno', about: 'Espera a que lo apruebes', config: { message: '' } },
  'logic.delay': { icon: Hourglass, group: 'Decidir', name: 'Espera', about: 'Hace una pausa', config: { seconds: 300 } },
  'action.agent': { icon: Bot, group: 'Hacer', name: 'Encargo a un agente', about: 'Un especialista hace una tarea', config: { agent_id: 'researcher', task: '', audit: true } },
  'action.mission': { icon: Rocket, group: 'Hacer', name: 'Misión', about: 'Todo el equipo, con plan', config: { goal: '', review_plan: true } },
  'action.ask': { icon: MessageSquareText, group: 'Hacer', name: 'Preguntar al modelo', about: 'Redactar, resumir o clasificar', config: { prompt: '' } },
  'action.tool': { icon: Wrench, group: 'Hacer', name: 'Herramienta', about: 'Una acción concreta y fija', config: { tool: '', args: {} } },
  'action.task': { icon: ListPlus, group: 'Hacer', name: 'Crear tarea', about: 'La añade a un proyecto', config: { project_id: '', title: '', priority: 'medium' } },
  'action.report': { icon: FileText, group: 'Hacer', name: 'Informe de proyecto', about: 'Documento con avance y resultados', config: { project_id: '' } },
  'action.notify': { icon: Bell, group: 'Hacer', name: 'Aviso', about: 'Te manda una notificación', config: { title: '', body: '', level: 'info', desktop: false } },
}
export const GROUPS: Group[] = ['Cuándo', 'Decidir', 'Hacer']
export const isTrigger = (type: string) => type.startsWith('trigger.')
export const isAction = (type: string) => type.startsWith('action.')

/** Salidas de cada bloque: [rama, nombre]. */
export function outputs(type: string): [string, string][] {
  if (type === 'logic.condition') return [['true', 'Sí'], ['false', 'No']]
  if (type === 'logic.approval') return [['approved', 'Aprobado'], ['denied', 'Rechazado']]
  if (isAction(type)) return [['', ''], ['error', 'Si falla']]
  return [['', '']]
}

export const OPERATORS = [
  { value: 'contains', label: 'contiene' },
  { value: 'not_contains', label: 'no contiene' },
  { value: 'equals', label: 'es igual a' },
  { value: 'not_equals', label: 'es distinto de' },
  { value: 'gt', label: 'es mayor que' },
  { value: 'lt', label: 'es menor que' },
  { value: 'exists', label: 'tiene algún valor' },
  { value: 'matches', label: 'encaja con el patrón' },
]

export interface Catalog {
  nodes: { type: string; name: string; branches: string[] }[]
  events: { type: string; name: string }[]
  library: { id: string; name: string; description: string; graph: Graph }[]
}
export interface FlowInfo {
  agents: Agent[]
  tools: Tool[]
  projects: Project[]
  events: Catalog['events']
}
export const Info = createContext<FlowInfo>({ agents: [], tools: [], projects: [], events: [] })
export const useInfo = () => useContext(Info)

/** Una línea que dice qué hará el bloque con su configuración actual. */
export function summary(type: string, c: Config, info: FlowInfo): string {
  switch (type) {
    case 'trigger.manual':
      return 'Al pulsar Ejecutar'
    case 'trigger.schedule':
      return schedule(c.cron ?? '') + limits(c.since, c.until)
    case 'trigger.once':
      return c.at ? `El ${moment(c.at)}` : ''
    case 'trigger.document':
      return c.inbox_only ? 'En la bandeja de entrada' : c.folder ? `En la carpeta ${c.folder}` : 'En cualquier carpeta'
    case 'trigger.event':
      return (info.events.find((e) => e.type === c.event)?.name ?? c.event) + (c.filters?.length ? ', con filtro' : '')
    case 'logic.condition':
      return c.left ? `${c.left} ${OPERATORS.find((o) => o.value === c.op)?.label ?? ''} ${c.op === 'exists' ? '' : (c.right ?? '')}` : ''
    case 'logic.delay':
      return c.seconds ? duration(c.seconds) : ''
    case 'logic.approval':
      return c.message ?? ''
    case 'action.agent':
      return c.task ? `${info.agents.find((a) => a.id === c.agent_id)?.name ?? 'Agente'}: ${c.task}` : ''
    case 'action.mission':
      return c.goal ?? ''
    case 'action.ask':
      return c.prompt ?? ''
    case 'action.tool':
      return info.tools.find((t) => t.name === c.tool)?.title ?? c.tool ?? ''
    case 'action.report':
      return info.projects.find((p) => p.id === c.project_id)?.name ?? (c.project_id ? 'El proyecto del suceso' : '')
    default:
      return c.title ?? ''
  }
}

/* ── Datos disponibles ─────────────────────────────────────────────── */
const DOCUMENT: [string, string][] = [
  ['document.title', 'Título del documento'],
  ['document.id', 'Identificador del documento'],
  ['document.folder', 'Carpeta del documento'],
  ['document.filename', 'Nombre del archivo'],
]
const RUN: [string, string][] = [
  ['run.title', 'Nombre del encargo'],
  ['run.result', 'Resultado del encargo'],
  ['run.agent_id', 'Agente que lo hizo'],
  ['run.project_id', 'Proyecto del encargo'],
]
const TASK: [string, string][] = [
  ['task.title', 'Título de la tarea'],
  ['task.project_id', 'Proyecto de la tarea'],
  ['task.agent_id', 'Responsable de la tarea'],
]
const PROJECT: [string, string][] = [
  ['project.name', 'Nombre del proyecto'],
  ['project.id', 'Identificador del proyecto'],
]
export function eventData(event: string): [string, string][] {
  const family = event.split('.')[0]
  const own = family === 'document' ? DOCUMENT : family === 'run' ? RUN : family === 'task' ? TASK : family === 'project' ? PROJECT : event === 'tool.failed' || event === 'approval.requested' ? [['tool', 'Herramienta'] as [string, string]] : []
  return [...own, ['message', 'Descripción del suceso']]
}

/** Lo que un bloque puede usar: los datos del disparador, los resultados de los bloques anteriores y la fecha. */
export function variables(graph: Graph, id: string): [string, string][] {
  const before = new Set<string>()
  const queue = [id]
  for (let current = queue.pop(); current; current = queue.pop())
    for (const edge of graph.edges)
      if (edge.target === current && !before.has(edge.source)) {
        before.add(edge.source)
        queue.push(edge.source)
      }
  const found: [string, string][] = []
  for (const n of graph.nodes.filter((n) => before.has(n.id))) {
    const name = n.label || BLOCKS[n.type]?.name || n.type
    if (n.type === 'trigger.document') found.push(...DOCUMENT.map(([k, v]) => [`trigger.${k}`, v] as [string, string]))
    else if (n.type === 'trigger.once' || n.type === 'trigger.schedule') found.push(['trigger.when', 'Día y hora previstos'])
    else if (n.type === 'trigger.event') found.push(...eventData(n.config.event ?? '').map(([k, v]) => [`trigger.${k}`, v] as [string, string]))
    else if (n.type === 'logic.approval') found.push([`nodes.${n.id}.note`, `Tu comentario en «${name}»`])
    else if (isAction(n.type)) found.push([`nodes.${n.id}.text`, `Resultado de «${name}»`])
  }
  return [...found, ['now.date', 'Fecha de hoy'], ['now.time', 'Hora actual']]
}

/** «{{trigger.document.title}}» → «[título del documento]»: en el lienzo se leen palabras, no claves. */
export const readable = (text: string) =>
  text.replace(SLOT, (_, key: string) => {
    const known = [...DOCUMENT, ...RUN, ...TASK, ...PROJECT, ['message', 'Descripción del suceso'], ['project_id', 'Proyecto del suceso'], ['when', 'Día y hora previstos']].find(([k]) => key === `trigger.${k}`)
    return `[${known ? known[1]!.toLowerCase() : key === 'now.date' ? 'fecha de hoy' : key === 'now.time' ? 'hora' : key.startsWith('nodes.') ? 'resultado anterior' : key}]`
  })

const SLOT = /\{\{\s*([\w.-]+)\s*\}\}/g

/** Texto que puede llevar datos del flujo. El botón los inserta donde esté el cursor. */
export function Templated({ label, hint, value, onChange, vars, rows, placeholder }: { label: string; hint?: string; value: string; onChange: (v: string) => void; vars: [string, string][]; rows?: number; placeholder?: string }) {
  const box = useRef<HTMLTextAreaElement & HTMLInputElement>(null)
  const used = [...new Set([...value.matchAll(SLOT)].map((m) => m[1]!))].map((key) => vars.find(([k]) => k === key)?.[1] ?? `${key} (no disponible aquí)`)
  const insert = (key: string) => {
    const at = box.current?.selectionStart ?? value.length
    onChange(`${value.slice(0, at)}{{${key}}}${value.slice(box.current?.selectionEnd ?? at)}`)
    box.current?.focus()
  }
  const shared = { ref: box, value, placeholder, onChange: (e: { target: { value: string } }) => onChange(e.target.value) }
  return (
    <div className="templated">
      <Field label={label} hint={used.length ? `Incluye: ${used.join(', ')}.` : hint}>
        {rows ? <Area rows={rows} {...shared} /> : <Input {...shared} />}
      </Field>
      <Popover
        width={300}
        trigger={(p) => (
          <button type="button" className="link small row" style={{ gap: 5 }} {...p}>
            <Variable size={14} /> Insertar dato
          </button>
        )}
      >
        {(close) =>
          vars.map(([key, name]) => (
            <Item
              key={key}
              onClick={() => {
                insert(key)
                close()
              }}
            >
              {name}
            </Item>
          ))
        }
      </Popover>
    </div>
  )
}

/* ── Formularios ───────────────────────────────────────────────────── */
interface FormProps {
  node: GraphNode
  set: (change: Config) => void
  vars: [string, string][]
}
const WEEKDAYS = [
  ['1', 'L', 'Lunes'],
  ['2', 'M', 'Martes'],
  ['3', 'X', 'Miércoles'],
  ['4', 'J', 'Jueves'],
  ['5', 'V', 'Viernes'],
  ['6', 'S', 'Sábado'],
  ['0', 'D', 'Domingo'],
] as const

function ScheduleForm({ node, set }: FormProps) {
  const [parts, setParts] = useState(() => readCron(node.config.cron ?? '0 9 * * *'))
  const { since = '', until = '' } = node.config
  const over = !!until && new Date(until) < new Date()
  const change = (next: Partial<typeof parts>) => {
    const merged = { ...parts, ...next }
    if (next.mode === 'custom') merged.text = writeCron(parts)
    setParts(merged)
    set({ cron: writeCron(merged) })
  }
  const at = (label = 'A las') => (
    <Field label={label}>
      <Input type="time" required value={parts.at} onChange={(e) => e.target.value && change({ at: e.target.value })} />
    </Field>
  )
  return (
    <>
      <Field label="Se repite">
        <Select
          value={parts.mode}
          onChange={(mode) => change({ mode: mode as CronMode })}
          options={[
            { value: 'day', label: 'Cada día' },
            { value: 'weekdays', label: 'De lunes a viernes' },
            { value: 'week', label: 'Ciertos días de la semana' },
            { value: 'month', label: 'Cada mes' },
            { value: 'hour', label: 'Cada hora' },
            { value: 'minutes', label: 'Cada pocos minutos' },
            { value: 'custom', label: 'Expresión cron' },
          ]}
        />
      </Field>
      {parts.mode === 'week' && (
        <Field label="Días" group>
          <div className="week">
            {WEEKDAYS.map(([value, letter, name]) => (
              <button key={value} type="button" className="chip" aria-label={name} title={name} aria-pressed={parts.weekday.split(',').includes(value)} onClick={() => change({ weekday: toggleDay(parts.weekday, value) })}>
                {letter}
              </button>
            ))}
          </div>
        </Field>
      )}
      {parts.mode === 'month' && (
        <Field label="Día del mes" hint={Number(parts.day) > 28 ? 'En los meses más cortos, el último día.' : undefined}>
          <Input type="number" min={1} max={31} value={parts.day} onChange={(e) => change({ day: String(Math.min(31, Math.max(1, Number(e.target.value) || 1))) })} />
        </Field>
      )}
      {['day', 'weekdays', 'week', 'month'].includes(parts.mode) && at()}
      {parts.mode === 'hour' && (
        <Field label="En el minuto">
          <Input type="number" min={0} max={59} value={Number(parts.at.slice(3))} onChange={(e) => change({ at: `00:${String(Math.min(59, Math.max(0, Number(e.target.value) || 0))).padStart(2, '0')}` })} />
        </Field>
      )}
      {parts.mode === 'minutes' && (
        <Field label="Cada cuántos minutos">
          <Select value={parts.every} onChange={(every) => change({ every })} options={[...new Set(['5', '10', '15', '20', '30', parts.every])].map((v) => ({ value: v, label: `${v} minutos` }))} />
        </Field>
      )}
      {parts.mode === 'custom' && (
        <Field label="Expresión" hint="Minuto, hora, día del mes, mes y día de la semana.">
          <Input className="mono" value={parts.text} onChange={(e) => change({ text: e.target.value })} />
        </Field>
      )}
      <details className="more" open={!!(since || until)}>
        <summary>Con principio o final</summary>
        <div className="stack" style={{ gap: 14, paddingTop: 8 }}>
          <Field label="Desde">
            <Input type="datetime-local" max="2099-12-31T23:59" value={since} onChange={(e) => set({ since: e.target.value })} />
          </Field>
          <Field label="Hasta" hint="Después de la última vez, el flujo se apaga solo." error={over ? 'Esa fecha ya ha pasado.' : undefined}>
            <Input type="datetime-local" max="2099-12-31T23:59" value={until} onChange={(e) => set({ until: e.target.value })} />
          </Field>
        </div>
      </details>
      <p className="small soft">
        {schedule(writeCron(parts)) + limits(since, until)}. Si el Mac estaba dormido, se ejecuta al despertar cuando el retraso es de menos de dos horas.
      </p>
    </>
  )
}

function OnceForm({ node, set }: FormProps) {
  const at: string = node.config.at ?? ''
  const now = new Date()
  const past = !!at && new Date(at) < now
  return (
    <>
      <Field label="Día y hora" error={past ? 'Esa fecha ya ha pasado.' : undefined}>
        <Input type="datetime-local" required min={`${isoDay(now)}T00:00`} max="2099-12-31T23:59" value={at} onChange={(e) => set({ at: e.target.value })} />
      </Field>
      <p className="small soft">Ocurre una vez y el flujo se apaga solo. Si a esa hora JARVIS estaba cerrado o el Mac dormido, se hace en cuanto vuelva.</p>
    </>
  )
}

function EventForm({ node, set }: FormProps) {
  const { events, agents } = useInfo()
  const c = node.config
  const filters: { field: string; op: string; value: string }[] = c.filters ?? []
  const fields = eventData(c.event ?? '')
  const edit = (i: number, change: object) => set({ filters: filters.map((f, n) => (n === i ? { ...f, ...change } : f)) })
  return (
    <>
      <Field label="Qué tiene que ocurrir">
        <Select value={c.event ?? ''} onChange={(event) => set({ event, filters: [] })} options={events.map((e) => ({ value: e.type, label: e.name }))} />
      </Field>
      <Field group label="Solo si">
        <div className="stack" style={{ gap: 12 }}>
          {filters.map((f, i) => (
            <div key={i} className="stack" style={{ gap: 6 }}>
              <div className="row" style={{ gap: 6 }}>
                <Select className="s" aria-label="Dato" value={f.field} onChange={(field) => edit(i, { field })} options={[...fields.map(([value, label]) => ({ value, label })), ...(fields.some(([k]) => k === f.field) ? [] : [{ value: f.field, label: f.field }])]} />
                <IconButton size="s" icon={Trash2} label="Quitar condición" onClick={() => set({ filters: filters.filter((_, n) => n !== i) })} />
              </div>
              <div className="row" style={{ gap: 6 }}>
                <Select className="s" aria-label="Comparación" value={f.op} onChange={(op) => edit(i, { op })} options={OPERATORS} />
                {f.op !== 'exists' &&
                  (f.field.endsWith('agent_id') ? (
                    <Select className="s" aria-label="Valor" value={f.value} onChange={(value) => edit(i, { value })} options={[{ value: '', label: 'Elige' }, ...agents.map((a) => ({ value: a.id, label: a.name }))]} />
                  ) : (
                    <Input className="s" aria-label="Valor" value={f.value} onChange={(e) => edit(i, { value: e.target.value })} />
                  ))}
              </div>
            </div>
          ))}
          <Button size="s" variant="ghost" icon={Plus} disabled={filters.length >= 8} onClick={() => set({ filters: [...filters, { field: fields[0]![0], op: 'contains', value: '' }] })}>
            Añadir condición
          </Button>
        </div>
      </Field>
    </>
  )
}

function DocumentForm({ node, set }: FormProps) {
  const { data } = useApi<{ folders: { folder: string; documents: number }[]; items: Doc[]; inbox: string }>('/documents')
  const folders = [...new Set([...(data?.folders ?? []).map((f) => f.folder).filter(Boolean), node.config.folder].filter(Boolean))] as string[]
  return (
    <>
      <Field label="En qué carpeta de Knowledge">
        <Select value={node.config.folder ?? ''} onChange={(folder) => set({ folder })} options={[{ value: '', label: 'Cualquiera' }, ...folders.map((f) => ({ value: f, label: f }))]} />
      </Field>
      <label className="row">
        <Switch checked={!!node.config.inbox_only} onChange={(inbox_only) => set({ inbox_only })} label="Solo la bandeja de entrada" />
        Solo los que deje en la bandeja de entrada
      </label>
      {data && <p className="small dim" style={{ wordBreak: 'break-all' }}>La bandeja de entrada es la carpeta {data.inbox}</p>}
    </>
  )
}

const UNITS = [
  { value: '1', label: 'segundos' },
  { value: '60', label: 'minutos' },
  { value: '3600', label: 'horas' },
]
function DelayForm({ node, set }: FormProps) {
  const seconds = Number(node.config.seconds ?? 60)
  const [unit, setUnit] = useState(seconds % 3600 === 0 ? 3600 : seconds % 60 === 0 ? 60 : 1)
  return (
    <div className="two">
      <Field label="Espera">
        <Input type="number" min={1} value={+(seconds / unit).toFixed(2)} onChange={(e) => set({ seconds: Math.min(86_400, Math.max(1, Math.round(Number(e.target.value) * unit))) })} />
      </Field>
      <Field label="Unidad">
        <Select value={String(unit)} onChange={(v) => (setUnit(Number(v)), set({ seconds: Math.min(86_400, Math.max(1, Math.round((seconds / unit) * Number(v)))) }))} options={UNITS} />
      </Field>
    </div>
  )
}

function ProjectField({ node, set, required, hint }: FormProps & { required?: boolean; hint?: string }) {
  const { projects } = useInfo()
  const value = node.config.project_id ?? ''
  const special = value.includes('{{')
  return (
    <Field label="Proyecto" hint={hint}>
      <Select
        value={value}
        onChange={(project_id) => set({ project_id })}
        options={[
          { value: '', label: required ? 'Elige un proyecto' : 'Ninguno' },
          ...projects.map((p) => ({ value: p.id, label: p.name })),
          { value: '{{trigger.project_id}}', label: 'El del suceso que lo dispara' },
          ...(special && value !== '{{trigger.project_id}}' ? [{ value, label: value }] : []),
        ]}
      />
    </Field>
  )
}

const PARAMS: Record<string, string> = {
  path: 'Archivo',
  content: 'Contenido',
  query: 'Qué buscar',
  text: 'Texto',
  project: 'Proyecto',
  title: 'Título',
  name: 'Nombre',
  description: 'Descripción',
  document: 'Documento',
  code: 'Código',
  command: 'Orden',
  args: 'Argumentos',
  url: 'Dirección',
  sql: 'Consulta SQL',
  kind: 'Tipo',
  output: 'Archivo de salida',
  markdown: 'Contenido',
  source: 'Fuente',
  limit: 'Máximo de resultados',
  type: 'Tipo',
  subject: 'Tema',
  due_date: 'Vence',
  status: 'Estado',
  priority: 'Prioridad',
  objectives: 'Objetivos',
  find: 'Buscar',
  replace: 'Sustituir por',
  timeout_s: 'Tiempo máximo (s)',
  estimate_hours: 'Horas estimadas',
  agent: 'Agente',
  task: 'Tarea',
  start: 'Desde',
  unit: 'Unidad',
  pattern: 'Filtro de nombre',
  result: 'Resultado',
}

function ToolForm({ node, set, vars }: FormProps) {
  const { tools } = useInfo()
  const c = node.config
  const tool = tools.find((t) => t.name === c.tool)
  const args: Config = c.args ?? {}
  const put = (key: string, value: unknown) => {
    const { [key]: _, ...rest } = args
    set({ args: value === '' || value === undefined ? rest : { ...rest, [key]: value } })
  }
  const required = new Set(tool?.parameters.required ?? [])
  const properties = Object.entries((tool?.parameters.properties ?? {}) as Record<string, Config>).sort(([a], [b]) => Number(required.has(b)) - Number(required.has(a)))
  const control = (key: string, p: Config) => {
    const shape: Config = p.anyOf?.find((o: Config) => o.type !== 'null') ?? p
    const label = (PARAMS[key] ?? key) + (required.has(key) ? '' : ' (opcional)')
    const value = args[key]
    if (shape.enum)
      return (
        <Field key={key} label={label} hint={p.description}>
          <Select value={value ?? ''} onChange={(v) => put(key, v)} options={[{ value: '', label: 'Sin indicar' }, ...shape.enum.map((o: string) => ({ value: o, label: o }))]} />
        </Field>
      )
    if (shape.type === 'boolean')
      return (
        <label key={key} className="row">
          <Switch checked={value ?? p.default ?? false} onChange={(v) => put(key, v)} label={label} /> {label}
        </label>
      )
    if (shape.type === 'integer' || shape.type === 'number')
      return (
        <Field key={key} label={label} hint={p.description}>
          <Input type="number" value={value ?? ''} placeholder={p.default != null ? String(p.default) : undefined} onChange={(e) => put(key, e.target.value === '' ? '' : Number(e.target.value))} />
        </Field>
      )
    if (shape.type === 'array')
      return <Templated key={key} label={label} hint="Uno por línea" vars={vars} rows={3} value={(value ?? []).join('\n')} onChange={(v) => put(key, v ? v.split('\n') : '')} />
    return <Templated key={key} label={label} hint={p.description} vars={vars} rows={['content', 'markdown', 'code', 'sql', 'description'].includes(key) ? 5 : undefined} value={String(value ?? '')} onChange={(v) => put(key, v)} />
  }
  return (
    <>
      <Field label="Herramienta" hint={tool?.description}>
        <Select value={c.tool ?? ''} onChange={(name) => set({ tool: name, args: {} })} options={[{ value: '', label: 'Elige una' }, ...tools.filter((t) => t.available && !['delegate', 'mission_start'].includes(t.name)).map((t) => ({ value: t.name, label: `${t.title} (nivel ${t.level})` }))]} />
      </Field>
      {properties.map(([key, p]) => control(key, p))}
      {tool && <ProjectField node={node} set={set} vars={vars} hint="Trabaja con los archivos de ese proyecto." />}
    </>
  )
}

function Retries({ node, set }: FormProps) {
  const c = node.config
  return (
    <details className="more">
      <summary>Si algo sale mal</summary>
      <div className="stack">
        <div className="two">
          <Field label="Reintentos">
            <Input type="number" min={0} max={5} value={c.retries ?? 0} onChange={(e) => set({ retries: Math.min(5, Math.max(0, Number(e.target.value))) })} />
          </Field>
          <Field label="Segundos entre intentos">
            <Input type="number" min={1} max={3600} value={c.retry_delay_s ?? 20} onChange={(e) => set({ retry_delay_s: Math.min(3600, Math.max(1, Number(e.target.value))) })} />
          </Field>
        </div>
        <Field group label="Si aun así falla" hint="También puedes conectar la salida «Si falla» para decidir tú qué hacer.">
          <Segmented size="s" label="Si aun así falla" value={(c.on_error ?? 'stop') as 'stop' | 'continue'} onChange={(on_error) => set({ on_error })} options={[{ value: 'stop', label: 'Parar el flujo' }, { value: 'continue', label: 'Seguir igual' }]} />
        </Field>
      </div>
    </details>
  )
}

export function BlockForm(props: FormProps) {
  const { node, set, vars } = props
  const { agents } = useInfo()
  const c = node.config
  const area = (key: string, label: string, rows: number, hint?: string, placeholder?: string) => <Templated label={label} hint={hint} rows={rows} placeholder={placeholder} vars={vars} value={c[key] ?? ''} onChange={(v) => set({ [key]: v })} />
  const line = (key: string, label: string, hint?: string) => <Templated label={label} hint={hint} vars={vars} value={c[key] ?? ''} onChange={(v) => set({ [key]: v })} />
  const people = agents.filter((a) => a.enabled && a.id !== 'jarvis').map((a) => ({ value: a.id, label: a.name }))
  const body = () => {
    switch (node.type) {
      case 'trigger.manual':
        return <p className="soft">Este flujo empieza cuando pulsas Ejecutar. No necesita nada más.</p>
      case 'trigger.schedule':
        return <ScheduleForm {...props} />
      case 'trigger.once':
        return <OnceForm {...props} />
      case 'trigger.event':
        return <EventForm {...props} />
      case 'trigger.document':
        return <DocumentForm {...props} />
      case 'logic.condition':
        return (
          <>
            {line('left', 'Este valor')}
            <Field label="Comparación">
              <Select value={c.op ?? 'contains'} onChange={(op) => set({ op })} options={OPERATORS} />
            </Field>
            {c.op !== 'exists' && line('right', 'Con este otro', c.op === 'matches' ? 'Usa * para cualquier texto y ? para una letra.' : 'No distingue mayúsculas ni tildes.')}
          </>
        )
      case 'logic.delay':
        return <DelayForm {...props} />
      case 'logic.approval':
        return area('message', 'Qué te pregunta', 3, 'El flujo se detiene hasta que respondas.', '¿Envío el resumen al proyecto?')
      case 'action.agent':
        return (
          <>
            <Field label="Agente" hint={agents.find((a) => a.id === c.agent_id)?.description}>
              <Select value={c.agent_id ?? ''} onChange={(agent_id) => set({ agent_id })} options={people} />
            </Field>
            {area('task', 'Encargo', 7, 'Explícalo entero: el agente solo conoce lo que pongas aquí.')}
            <ProjectField {...props} hint="Podrá usar sus archivos y dejará allí lo que cree." />
            <label className="row">
              <Switch checked={c.audit ?? true} onChange={(audit) => set({ audit })} label="Revisar el resultado" /> Que el Auditor revise el resultado
            </label>
          </>
        )
      case 'action.mission':
        return (
          <>
            {area('goal', 'Objetivo', 6, 'JARVIS prepara un plan y lo reparte entre los agentes.')}
            <ProjectField {...props} />
            <label className="row">
              <Switch checked={c.review_plan ?? false} onChange={(review_plan) => set({ review_plan })} label="Enseñarme el plan" /> Enseñarme el plan antes de empezar
            </label>
          </>
        )
      case 'action.ask':
        return area('prompt', 'Petición', 8, 'El modelo responde sin usar herramientas ni documentos.')
      case 'action.tool':
        return <ToolForm {...props} />
      case 'action.notify':
        return (
          <>
            {line('title', 'Título')}
            {area('body', 'Texto', 4)}
            <Field label="Importancia">
              <Select value={c.level ?? 'info'} onChange={(level) => set({ level })} options={[{ value: 'info', label: 'Informativa' }, { value: 'success', label: 'Buena noticia' }, { value: 'warning', label: 'Pide atención' }, { value: 'error', label: 'Problema' }]} />
            </Field>
            <label className="row">
              <Switch checked={c.desktop ?? false} onChange={(desktop) => set({ desktop })} label="Mostrar también en macOS" /> Mostrar también como notificación de macOS
            </label>
          </>
        )
      case 'action.task':
        return (
          <>
            <ProjectField {...props} required />
            {line('title', 'Título de la tarea')}
            {area('description', 'Detalles', 3)}
            <div className="two">
              <Field label="Responsable">
                <Select value={c.agent_id ?? ''} onChange={(agent_id) => set({ agent_id })} options={[{ value: '', label: 'Yo' }, ...people]} />
              </Field>
              <Field label="Prioridad">
                <Select value={c.priority ?? 'medium'} onChange={(priority) => set({ priority })} options={[{ value: 'low', label: 'Baja' }, { value: 'medium', label: 'Media' }, { value: 'high', label: 'Alta' }, { value: 'critical', label: 'Crítica' }]} />
              </Field>
            </div>
            <Field label="Vence a los días" hint="Vacío si no tiene fecha.">
              <Input type="number" min={0} max={730} value={c.due_in_days ?? ''} onChange={(e) => set({ due_in_days: e.target.value === '' ? null : Number(e.target.value) })} />
            </Field>
          </>
        )
      case 'action.report':
        return <ProjectField {...props} required hint="Reúne tareas, avance, resultados y archivos en un documento." />
      default:
        return null
    }
  }
  return (
    <div className="stack">
      {body()}
      {isAction(node.type) && <Retries {...props} />}
    </div>
  )
}
