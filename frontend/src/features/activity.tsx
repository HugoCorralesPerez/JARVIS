import { ChevronDown, Gauge, ListTree, Rocket, ScrollText, Wrench } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api, query } from '../lib/api'
import { refresh, useAgents, useApi, useOverview, useSettings } from '../lib/data'
import { ago, count, duration, isoDay, plural, short, time, toDate } from '../lib/format'
import { LEVELS, roleName, RUN_STATUS, STEP_STATUS, type Tone } from '../lib/labels'
import { attempt } from '../lib/store'
import type { JarvisEvent, Level, Metrics, Project, Run, Tool, ToolCall } from '../lib/types'
import { AgentFace, Area, Button, cx, Empty, Field, Input, Layer, Load, PageHead, Panel, SearchBox, Segmented, Select, Status, Switch, useDebounced, useNow } from '../ui'
import { ChartPanel, Columns } from '../ui/charts'
import { useAgentNames } from './chat'
import { hourly, TOKENS } from './home'

type View = 'log' | 'runs' | 'tools' | 'metrics'
export function ActivityPage() {
  const [params, setParams] = useSearchParams()
  const view = (['runs', 'tools', 'metrics'].find((v) => v === params.get('view')) ?? 'log') as View
  const { data: overview } = useOverview()
  const open = overview?.runs.filter((r) => r.kind !== 'chat').length ?? 0
  return (
    <div className="stage">
      <PageHead title="Activity" about={`${open ? `${plural(open, 'trabajo abierto', 'trabajos abiertos')}. ` : ''}Todo lo que JARVIS hace y decide, y también lo que falla.`}>
        <Button variant="primary" icon={Rocket} onClick={() => setParams({ view: 'runs', new: '1' }, { replace: true })}>
          Nueva misión
        </Button>
      </PageHead>
      <div style={{ marginBottom: 20 }}>
        <Segmented
          tabs
          label="Vista"
          value={view}
          onChange={(v) => setParams(v === 'log' ? {} : { view: v }, { replace: true })}
          options={[
            { value: 'log', label: 'Registro', icon: ScrollText },
            { value: 'runs', label: 'Misiones y encargos', icon: ListTree, count: open },
            { value: 'tools', label: 'Herramientas', icon: Wrench },
            { value: 'metrics', label: 'Métricas', icon: Gauge },
          ]}
        />
      </div>
      {view === 'log' && <Log />}
      {view === 'runs' && <Runs />}
      {view === 'tools' && <Calls />}
      {view === 'metrics' && <MetricsView />}
      {params.get('new') && <NewMission onClose={() => setParams({ view: 'runs' }, { replace: true })} />}
    </div>
  )
}

/* ── Registro ──────────────────────────────────────────────────────── */
const GROUPS = [
  { value: '', label: 'Todo' },
  { value: 'agents', label: 'Agentes' },
  { value: 'decisions', label: 'Decisiones' },
  { value: 'errors', label: 'Errores' },
  { value: 'automations', label: 'Automatizaciones' },
  { value: 'data', label: 'Datos' },
  { value: 'system', label: 'Sistema' },
]
const EVENT_TONE: Record<Level, Tone> = { info: 'idle', success: 'good', warning: 'caution', error: 'bad' }

/** «Hoy», «Ayer» o la fecha completa. */
export function dayName(day: string, today = isoDay(new Date())): string {
  const days = Math.round((toDate(today).getTime() - toDate(day).getTime()) / 86_400_000)
  if (days === 0) return 'Hoy'
  if (days === 1) return 'Ayer'
  const text = new Intl.DateTimeFormat('es-ES', { weekday: 'long', day: 'numeric', month: 'long' }).format(toDate(day))
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function Log() {
  const [group, setGroup] = useState('')
  const [text, setText] = useState('')
  const [limit, setLimit] = useState(80)
  const search = useDebounced(text.trim())
  const events = useApi<{ items: JarvisEvent[]; more: boolean }>(query('/events', { group, text: search, limit }), { keep: true })
  useEffect(() => setLimit(80), [group, search])
  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="row wrap">
        <SearchBox value={text} onChange={setText} label="Buscar en el registro" />
        <div className="row wrap" role="group" aria-label="Filtrar" style={{ gap: 6 }}>
          {GROUPS.map((g) => (
            <button key={g.value} type="button" className="chip" aria-pressed={group === g.value} onClick={() => setGroup(g.value)}>
              {g.label}
            </button>
          ))}
        </div>
      </div>
      <Load of={events} rows={8}>
        {({ items, more }) => {
          const days = Object.entries(Object.groupBy(items, (e) => isoDay(toDate(e.ts))))
          return items.length ? (
            <>
              {days.map(([day, list]) => (
                <section key={day}>
                  <h2 className="day">{dayName(day)}</h2>
                  <Panel className="tight">
                    <div className="list">
                      {list!.map((e) => (
                        <EventLine key={e.id} event={e} />
                      ))}
                    </div>
                  </Panel>
                </section>
              ))}
              {more && limit < 300 && (
                <Button icon={ChevronDown} busy={events.isFetching} onClick={() => setLimit(Math.min(300, limit + 110))} style={{ justifySelf: 'center' }}>
                  Cargar más
                </Button>
              )}
              {more && limit >= 300 && <p className="small dim" style={{ textAlign: 'center' }}>Se muestran los 300 más recientes. Busca o filtra para encontrar algo anterior.</p>}
            </>
          ) : (
            <Empty title={search || group ? 'Nada coincide' : 'El registro está vacío'} big />
          )
        }}
      </Load>
    </div>
  )
}

function EventLine({ event: e }: { event: JarvisEvent }) {
  const names = useAgentNames()
  const who = names[e.actor] ?? { user: 'Tú', system: 'Sistema', automation: 'Automatización' }[e.actor] ?? e.actor
  const data = Object.entries(e.data ?? {}).filter(([, v]) => v !== null && v !== '')
  const to = e.run_id ? `/activity/${e.run_id}` : e.project_id ? `/projects/${e.project_id}` : e.data?.automation_id ? `/automation/${e.data.automation_id}` : null
  return (
    <details className="event">
      <summary>
        <time className="num dim">{time(e.ts)}</time>
        <i className={cx('dot', EVENT_TONE[e.level])} />
        <span className="grow clip-2">{e.message}</span>
        <span className="small dim only-wide">{who}</span>
      </summary>
      <div className="stack small" style={{ gap: 8 }}>
        <span className="soft">
          {who}, {e.type}
        </span>
        {data.length > 0 && <pre className="raw">{JSON.stringify(e.data, null, 2)}</pre>}
        {to && (
          <Link to={to} className="link">
            {e.run_id ? 'Abrir el trabajo' : e.project_id ? 'Abrir el proyecto' : 'Abrir la automatización'}
          </Link>
        )}
      </div>
    </details>
  )
}

/* ── Misiones y encargos ───────────────────────────────────────────── */
type State = 'all' | 'open' | 'completed' | 'failed' | 'cancelled'
function Runs() {
  const [state, setState] = useState<State>('all')
  const [agent, setAgent] = useState('')
  const { data: agents } = useAgents()
  const runs = useApi<Run[]>(query('/runs', { status: state === 'all' ? null : state === 'open' ? 'active' : state, agent_id: agent, limit: 100 }), { keep: true })
  const names = useAgentNames()
  const now = useNow()
  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="row wrap">
        <Segmented
          size="s"
          label="Estado"
          value={state}
          onChange={setState}
          options={[
            { value: 'all', label: 'Todos' },
            { value: 'open', label: 'Abiertos' },
            { value: 'completed', label: 'Terminados' },
            { value: 'failed', label: 'Fallidos' },
            { value: 'cancelled', label: 'Cancelados' },
          ]}
        />
        <Select className="s" style={{ width: 200 }} aria-label="Agente" value={agent} onChange={setAgent} options={[{ value: '', label: 'Todos los agentes' }, ...(agents ?? []).map((a) => ({ value: a.id, label: a.name }))]} />
      </div>
      <Load of={runs} height={64} rows={5}>
        {(items) =>
          items.length ? (
            <Panel className="tight">
              <div className="list">
                {items.map((r) => (
                  <Link key={r.id} to={`/activity/${r.id}`} className="line">
                    <AgentFace id={r.agent_id} />
                    <span className="grow">
                      <b className="clip" style={{ display: 'block', fontWeight: 580 }}>
                        {r.title}
                      </b>
                      <span className="small dim clip" style={{ display: 'block' }}>
                        {[
                          r.kind === 'mission' ? 'Misión' : `Encargo a ${names[r.agent_id] ?? r.agent_id}`,
                          r.tasks_total > 1 && `${r.tasks_done} de ${r.tasks_total} pasos`,
                          r.project_name,
                          r.automation_run_id && 'desde una automatización',
                        ]
                          .filter(Boolean)
                          .join(', ')}
                      </span>
                    </span>
                    {!!r.usage.tokens && <span className="small dim only-wide">{short(r.usage.tokens)} tokens</span>}
                    <span className="small dim">{ago(r.created_at, now)}</span>
                    <Status tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].name}</Status>
                  </Link>
                ))}
              </div>
            </Panel>
          ) : (
            <Empty title={state === 'all' && !agent ? 'Aún no hay ninguna misión' : 'Ninguno en ese estado'} big>
              {state === 'all' && !agent && <p>Escribe un objetivo y el equipo se reparte los pasos. Verás el plan antes de que empiece, y cada resultado lo comprueba el Auditor.</p>}
            </Empty>
          )
        }
      </Load>
    </div>
  )
}

export function NewMission({ onClose, goal: initial = '', project: from = '' }: { onClose: () => void; goal?: string; project?: string }) {
  const { data: settings } = useSettings()
  const { data: projects } = useApi<Project[]>('/projects')
  const [goal, setGoal] = useState(initial)
  const [project, setProject] = useState(from)
  const [options, setOptions] = useState<{ review_plan?: boolean; audit?: boolean; max_parallel?: number; max_attempts?: number }>({})
  const [limits, setLimits] = useState<Record<string, number>>({})
  const navigate = useNavigate()
  const base = settings?.autonomy
  const limit = (key: 'max_minutes' | 'max_llm_calls' | 'max_tool_calls' | 'max_tokens', label: string, min: number, max: number) => (
    <Field label={label}>
      <Input type="number" className="s" min={min} max={max} value={limits[key] ?? base?.[key] ?? ''} onChange={(e) => setLimits({ ...limits, [key]: Number(e.target.value) })} />
    </Field>
  )
  return (
    <Layer
      title="Nueva misión"
      width={640}
      onClose={onClose}
      onSubmit={async () => {
        const run = await attempt(api.post<Run>('/runs', { goal, project_id: project || null, options: { ...options, limits } }))
        if (!run) return
        await refresh('/runs', '/overview')
        navigate(`/activity/${run.id}`)
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" icon={Rocket} disabled={goal.trim().length < 5}>
            Empezar
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Qué quieres conseguir" hint="Di qué resultado esperas y con qué datos cuentas. JARVIS lo divide y reparte el trabajo.">
          <Area autoFocus required rows={5} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="Compara las tres opciones de envío que hay en mis documentos y prepárame una tabla con el coste por pedido y una recomendación." />
        </Field>
        {!!projects?.length && (
          <Field label="Proyecto" hint="Los agentes podrán usar sus archivos y dejarán ahí lo que hagan.">
            <Select value={project} onChange={setProject} options={[{ value: '', label: 'Ninguno' }, ...projects.map((p) => ({ value: p.id, label: p.name }))]} />
          </Field>
        )}
        <label className="row">
          <Switch checked={options.review_plan ?? base?.review_plan ?? true} onChange={(review_plan) => setOptions({ ...options, review_plan })} label="Enseñarme el plan antes de empezar" />
          Enseñarme el plan antes de empezar
        </label>
        <label className="row">
          <Switch checked={options.audit ?? base?.audit_tasks ?? true} onChange={(audit) => setOptions({ ...options, audit })} label="Que el Auditor revise cada paso" />
          Que el Auditor revise cada paso
        </label>
        <details className="more">
          <summary>Límites de esta misión</summary>
          <div className="two">
            {limit('max_minutes', 'Minutos de trabajo', 1, 480)}
            {limit('max_llm_calls', 'Consultas al modelo', 4, 1000)}
            {limit('max_tool_calls', 'Usos de herramientas', 4, 2000)}
            {limit('max_tokens', 'Tokens', 5000, 10_000_000)}
          </div>
          <p className="small dim" style={{ marginTop: 10 }}>
            Al llegar a cualquiera de ellos la misión se detiene y te enseña lo que tenga. Ningún límite ni opción cambia los permisos.
          </p>
        </details>
      </div>
    </Layer>
  )
}

/* ── Herramientas ──────────────────────────────────────────────────── */
function Calls() {
  const [filters, setFilters] = useState({ agent_id: '', status: '', level: '', tool: '' })
  const calls = useApi<ToolCall[]>(query('/tool-calls', { ...filters, limit: 150 }), { keep: true })
  const { data: tools } = useApi<Tool[]>('/tools')
  const { data: agents } = useAgents()
  const names = useAgentNames()
  const set = (key: keyof typeof filters) => (value: string) => setFilters({ ...filters, [key]: value })
  const title = (name: string) => tools?.find((t) => t.name === name)?.title ?? name
  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="filters">
        <Select className="s" aria-label="Herramienta" value={filters.tool} onChange={set('tool')} options={[{ value: '', label: 'Todas las herramientas' }, ...(tools ?? []).map((t) => ({ value: t.name, label: t.title }))]} />
        <Select className="s" aria-label="Agente" value={filters.agent_id} onChange={set('agent_id')} options={[{ value: '', label: 'Todos los agentes' }, ...(agents ?? []).map((a) => ({ value: a.id, label: a.name }))]} />
        <Select className="s" aria-label="Resultado" value={filters.status} onChange={set('status')} options={[{ value: '', label: 'Cualquier resultado' }, ...['ok', 'error', 'denied', 'interrupted', 'running'].map((value) => ({ value, label: STEP_STATUS[value]!.name }))]} />
        <Select className="s" aria-label="Nivel" value={filters.level} onChange={set('level')} options={[{ value: '', label: 'Todos los niveles' }, ...LEVELS.map((name, i) => ({ value: String(i), label: `Nivel ${i}: ${name.toLowerCase()}` }))]} />
      </div>
      <Load of={calls} rows={6}>
        {(items) =>
          items.length ? (
            <Panel className="tight">
              <div className="list usage">
                {items.map((c) => (
                  <details key={c.id} className="event">
                    <summary>
                      <i className={cx('dot', STEP_STATUS[c.status]?.tone)} />
                      <span className="grow clip">{title(c.tool)}</span>
                      <span className="small soft">{names[c.agent_id ?? ''] ?? 'Automatización'}</span>
                      <span className="small dim only-wide">Nivel {c.level}</span>
                      <span className="small dim num">{c.duration_ms != null ? duration(c.duration_ms / 1000) : ''}</span>
                      <span className="small dim">{ago(c.created_at)}</span>
                    </summary>
                    <div className="stack small" style={{ gap: 9 }}>
                      <span className="soft">
                        {STEP_STATUS[c.status]?.name}
                        {c.approval_id && ', con tu autorización'}
                      </span>
                      {c.error && <p className="late">{c.error}</p>}
                      <pre className="raw">{JSON.stringify(c.args, null, 2)}</pre>
                      {c.result && <pre className="raw">{c.result}</pre>}
                      {c.run_id && (
                        <Link className="link" to={`/activity/${c.run_id}`}>
                          Abrir el trabajo
                        </Link>
                      )}
                    </div>
                  </details>
                ))}
              </div>
            </Panel>
          ) : (
            <Empty title="Ninguna herramienta usada con esos filtros" big>
              <p>Cada vez que un agente lee, crea, ejecuta o consulta algo queda aquí con lo que pidió y lo que obtuvo.</p>
            </Empty>
          )
        }
      </Load>
    </div>
  )
}

/* ── Métricas ──────────────────────────────────────────────────────── */
function MetricsView() {
  const [hours, setHours] = useState('24')
  const metrics = useApi<Metrics>(`/metrics?hours=${hours}`, { keep: true })
  const { data: agents } = useAgents()
  const { data: tools } = useApi<Tool[]>('/tools')
  const names = useAgentNames()
  const ms = (value: number | null) => (value == null ? 'Sin datos' : duration(value / 1000))
  return (
    <div className="stack" style={{ gap: 'var(--gap)' }}>
      <div>
        <Segmented
          size="s"
          label="Periodo"
          value={hours}
          onChange={setHours}
          options={[
            { value: '24', label: 'Últimas 24 horas' },
            { value: '168', label: '7 días' },
            { value: '720', label: '30 días' },
          ]}
        />
      </div>
      <Load of={metrics} height={120}>
        {(m) => (
          <>
            <dl className="figures">
              <div>
                <dt>Consultas a los modelos</dt>
                <dd>{short(m.calls)}</dd>
                <dd>{m.errors ? <span className="late">{plural(m.errors, 'error', 'errores')}</span> : 'sin errores'}</dd>
              </div>
              <div>
                <dt>Tokens</dt>
                <dd>{short(m.tokens.input + m.tokens.output)}</dd>
                <dd>{m.external_tokens ? `${short(m.external_tokens)} enviados fuera` : 'ninguno ha salido de este Mac'}</dd>
              </div>
              <div>
                <dt>Velocidad al escribir</dt>
                <dd>{m.tokens_per_second.p50 ? Math.round(m.tokens_per_second.p50) : '–'}</dd>
                <dd>tokens por segundo, valor típico</dd>
              </div>
              <div>
                <dt>Espera hasta la primera palabra</dt>
                <dd>{m.first_token_ms.p50 == null ? '–' : ms(m.first_token_ms.p50)}</dd>
                <dd>{m.first_token_ms.p95 == null ? 'sin datos' : `${ms(m.first_token_ms.p95)} en los casos lentos`}</dd>
              </div>
            </dl>
            {m.calls > 0 ? (
              <ChartPanel title="Tokens leídos y escritos" first={m.hours > 48 ? 'Día' : 'Hora'} unit="tokens" rows={hourly(m)} series={TOKENS}>
                <Columns rows={hourly(m)} series={TOKENS} unit="tokens" height={230} label="Tokens leídos y escritos en el periodo" />
              </ChartPanel>
            ) : (
              <Panel>
                <Empty title="Sin consultas en este periodo" />
              </Panel>
            )}
            <div className="columns even">
              <Table title="Por modelo" head={['Modelo', 'Consultas', 'Tokens', 'Típico', 'Lento']} rows={m.models.map((x) => [x.model, count(x.calls), short(x.tokens), ms(x.latency_p50), ms(x.latency_p95)])} />
              <Table title="Por función" head={['Función', 'Consultas', 'Tokens', 'Típico', 'Lento']} rows={m.roles.map((x) => [roleName(x.role, agents), count(x.calls), short(x.tokens), ms(x.latency_p50), ms(x.latency_p95)])} />
              <Table title="Herramientas" head={['Herramienta', 'Usos', 'Bien', 'Errores', 'Denegadas', 'Media']} rows={m.tools.map((x) => [tools?.find((t) => t.name === x.tool)?.title ?? x.tool, count(x.total), count(x.ok), count(x.errors), count(x.denied), ms(x.avg_ms)])} />
              <Table title="Agentes" head={['Agente', 'Encargos', 'Terminados', 'Fallidos']} rows={m.agents.map((x) => [names[x.agent_id] ?? x.agent_id, count(x.total), count(x.completed), count(x.failed)])} />
            </div>
          </>
        )}
      </Load>
    </div>
  )
}

function Table({ title, head, rows }: { title: string; head: string[]; rows: string[][] }) {
  return (
    <Panel title={title}>
      {rows.length ? (
        <div className="scroll-x">
          <table className="table">
            <thead>
              <tr>
                {head.map((h, i) => (
                  <th key={h} className={i ? 'right' : undefined}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r[0]}>
                  {r.map((c, i) => (
                    <td key={i} className={i ? 'right' : undefined}>
                      {c}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="soft">Sin datos en este periodo.</p>
      )}
    </Panel>
  )
}

