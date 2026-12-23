import { ArrowUp, ChevronLeft, ChevronRight, Eye, EyeOff, GripVertical, LayoutDashboard, Maximize2, Minimize2, RotateCcw } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApprovalList } from '../app/approval'
import { type Mood, useMood } from '../app/shell'
import { api } from '../lib/api'
import { saveSettings, useApi, useOverview, useSettings } from '../lib/data'
import { ago, bytes, count, due, duration, plural, short, time } from '../lib/format'
import { ACTIVITY, PROJECT_STATUS, RUN_STATUS } from '../lib/labels'
import { attempt, openInbox } from '../lib/store'
import type { Conversation, Metrics, Models, Overview, Resources, Run } from '../lib/types'
import { AgentFace, Bones, Button, cx, Dot, Empty, IconButton, Load, Meter, Panel, Segmented, Status, useNow } from '../ui'
import { ChartPanel, Columns, type Series } from '../ui/charts'
import { Core } from './core'

/* ── Titular: el estado real en una frase ──────────────────────────── */
export function headline(mood: Mood, agents: { id: string; name: string }[], ready: boolean): string {
  if (mood.offline) return 'Sin conexión'
  if (mood.needs) return mood.needs === 1 ? 'Necesito que decidas algo' : `Necesito ${mood.needs} decisiones tuyas`
  if (mood.working.length > 1) return `${mood.working.length} agentes trabajando`
  if (mood.working.length) {
    const id = mood.working[0]!
    return id === 'jarvis' ? 'Estoy en ello' : `${agents.find((a) => a.id === id)?.name ?? 'Un agente'} trabajando`
  }
  return ready ? 'Todo en orden' : 'Falta el modelo'
}

export function Home() {
  const overview = useOverview()
  const { data: models } = useApi<Models>('/models')
  const mood = useMood(overview.data)
  const chatModel = models?.assignments[0]?.model
  const ready = !models || models.installed.some((m) => m.name === chatModel)
  const o = overview.data
  if (!o)
    return (
      <div className="stage">
        <Load of={overview} height={120}>
          {() => null}
        </Load>
      </div>
    )
  const memories = Object.values(o.memory.by_type).reduce((a, b) => a + b, 0)
  const fresh = !o.projects.length && !o.knowledge.documents && !memories
  return (
    <div className="stage home">
      <section className="hero">
        <div className="hero-text">
          <h1 className="display">{headline(mood, o.agents, ready)}</h1>
          <Ask ready={ready} />
          <nav className="readings" aria-label="Resumen">
            <Reading to="/projects" n={o.tasks.open} one="tarea abierta" many="tareas abiertas" extra={o.tasks.overdue ? plural(o.tasks.overdue, 'vencida', 'vencidas') : null} />
            <Reading to="/knowledge" n={o.knowledge.documents} one="documento" many="documentos" />
            <Reading to="/knowledge?view=memory" n={memories} one="recuerdo" many="recuerdos" />
            <Reading to="/automation" n={o.automations.enabled} one="automatización activa" many="automatizaciones activas" />
          </nav>
        </div>
        <Core overview={o} mood={mood} />
      </section>
      {o.approvals.length > 0 && (
        <section className="needs">
          <ApprovalList items={o.approvals.slice(0, 2)} />
          {o.approvals.length > 2 && (
            <Button variant="ghost" onClick={openInbox}>
              Ver las {o.approvals.length} decisiones
            </Button>
          )}
        </section>
      )}
      {fresh ? <FirstSteps /> : <Dashboard overview={o} />}
    </div>
  )
}

function Reading({ to, n, one, many, extra }: { to: string; n: number; one: string; many: string; extra?: string | null }) {
  return (
    <Link to={to}>
      <b>{short(n)}</b>
      <span>
        {n === 1 ? one : many}
        {extra && <em>{extra}</em>}
      </span>
    </Link>
  )
}

function Ask({ ready }: { ready: boolean }) {
  const [text, setText] = useState('')
  const [mode, setMode] = useState<'chat' | 'mission'>('chat')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  const send = async () => {
    if (!text.trim() || busy) return
    setBusy(true)
    const target = await attempt(
      mode === 'mission'
        ? api.post<Run>('/runs', { goal: text.trim() }).then((r) => `/activity/${r.id}`)
        : api.post<Conversation>('/conversations').then(async (c) => {
            await api.post(`/conversations/${c.id}/messages`, { text: text.trim() })
            return `/chat/${c.id}`
          }),
    )
    setBusy(false)
    if (target) navigate(target)
  }
  return (
    <form
      className="ask"
      onSubmit={(e) => {
        e.preventDefault()
        void send()
      }}
    >
      <textarea
        rows={1}
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label={mode === 'chat' ? 'Mensaje para JARVIS' : 'Objetivo de la misión'}
        placeholder={mode === 'chat' ? 'Pregunta o pide algo a JARVIS' : 'Describe el resultado que quieres; el equipo se reparte el trabajo'}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            void send()
          }
        }}
      />
      <div className="row">
        <Segmented
          size="s"
          label="Qué hacer con el texto"
          value={mode}
          onChange={setMode}
          options={[
            { value: 'chat', label: 'Conversación' },
            { value: 'mission', label: 'Misión' },
          ]}
        />
        {!ready && (
          <Link to="/settings?section=models" className="link small clip">
            Descarga un modelo para empezar
          </Link>
        )}
        <button type="submit" className="send push" aria-label="Enviar" disabled={!text.trim() || busy}>
          <ArrowUp size={20} strokeWidth={2.4} />
        </button>
      </div>
    </form>
  )
}

function FirstSteps() {
  const steps = [
    { to: '/knowledge', title: 'Añade tus documentos', text: 'PDF, Word, notas u hojas de cálculo. JARVIS los lee en este Mac y cita de dónde sale cada respuesta.' },
    { to: '/knowledge?view=memory', title: 'Cuéntale cómo trabajas', text: 'Escribe tus preferencias y datos estables. Puedes corregirlos o borrarlos cuando quieras.' },
    { to: '/projects?new=1', title: 'Crea un proyecto', text: 'Describe una idea y recibirás un plan con tareas, fechas y responsables para revisar.' },
    { to: '/automation', title: 'Automatiza una rutina', text: 'Por ejemplo, un resumen de tus tareas cada mañana a las nueve.' },
  ]
  return (
    <section className="first">
      <h2>Para empezar</h2>
      <div>
        {steps.map((s) => (
          <Link key={s.to} to={s.to} className="panel lift">
            <h3>{s.title}</h3>
            <p className="soft">{s.text}</p>
          </Link>
        ))}
      </div>
    </section>
  )
}

/* ── Paneles personalizables ───────────────────────────────────────── */
interface Slot {
  id: string
  span: number
  hidden: boolean
}
const PANELS: Record<string, { name: string; span: number; render: (o: Overview) => ReactNode }> = {
  missions: { name: 'Misiones en marcha', span: 7, render: (o) => <MissionsPanel runs={o.runs.filter((r) => r.kind !== 'chat')} /> },
  tasks: { name: 'Tareas pendientes', span: 5, render: (o) => <TasksPanel tasks={o.tasks.next} /> },
  metrics: { name: 'Uso de los modelos', span: 7, render: () => <UsagePanel /> },
  machine: { name: 'Este Mac', span: 5, render: () => <MachinePanel /> },
  projects: { name: 'Proyectos', span: 5, render: (o) => <ProjectsPanel projects={o.projects} /> },
  activity: { name: 'Actividad reciente', span: 7, render: (o) => <RecentPanel events={o.recent} /> },
  automations: { name: 'Automatizaciones', span: 6, render: (o) => <AutomationsPanel info={o.automations} /> },
  agents: { name: 'Agentes', span: 6, render: (o) => <AgentsPanel agents={o.agents} /> },
}

/** Respeta tu orden y añade al final los paneles que hayan aparecido desde que lo guardaste. */
export function arrange(saved: Slot[]): Slot[] {
  const known = saved.filter((s) => PANELS[s.id])
  const rest = Object.entries(PANELS).filter(([id]) => !known.some((s) => s.id === id))
  return [...known, ...rest.map(([id, p]) => ({ id, span: p.span, hidden: false }))]
}

function Dashboard({ overview }: { overview: Overview }) {
  const { data: settings } = useSettings()
  const [draft, setDraft] = useState<Slot[] | null>(null)
  const [dragged, setDragged] = useState<string | null>(null)
  if (!settings) return <Bones height={160} />
  const slots = draft ?? arrange(settings.dashboard.panels)
  const editing = draft !== null
  const change = (id: string, patch: Partial<Slot>) => setDraft(slots.map((s) => (s.id === id ? { ...s, ...patch } : s)))
  const move = (id: string, to: number) => {
    const from = slots.findIndex((s) => s.id === id)
    if (to < 0 || to >= slots.length || from === to) return
    const next = [...slots]
    next.splice(to, 0, ...next.splice(from, 1))
    setDraft(next)
  }
  const save = async () => {
    if (await attempt(saveSettings('dashboard', { panels: slots }), 'Paneles guardados')) setDraft(null)
  }
  const hidden = slots.filter((s) => s.hidden)
  return (
    <section>
      <header className="row dash-head">
        {editing ? (
          <>
            <p className="soft grow">Arrastra los paneles o usa sus botones para moverlos, ensancharlos u ocultarlos.</p>
            <Button size="s" variant="ghost" icon={RotateCcw} onClick={() => setDraft(arrange([]))}>
              Restablecer
            </Button>
            <Button size="s" variant="ghost" onClick={() => setDraft(null)}>
              Cancelar
            </Button>
            <Button size="s" variant="primary" onClick={save}>
              Guardar
            </Button>
          </>
        ) : (
          <IconButton icon={LayoutDashboard} label="Personalizar paneles" className="push" onClick={() => setDraft(slots)} />
        )}
      </header>
      {editing && hidden.length > 0 && (
        <div className="row wrap" style={{ marginBottom: 16 }}>
          <span className="small dim">Ocultos:</span>
          {hidden.map((s) => (
            <button key={s.id} type="button" className="chip" onClick={() => change(s.id, { hidden: false })}>
              <Eye /> {PANELS[s.id]!.name}
            </button>
          ))}
        </div>
      )}
      <div className="dash">
        {slots.map(
          (slot, i) =>
            !slot.hidden && (
              <div
                key={slot.id}
                className={cx('slot', editing && 'editing', dragged === slot.id && 'dragged')}
                style={{ '--span': slot.span } as React.CSSProperties}
                draggable={editing}
                onDragStart={(e) => {
                  e.dataTransfer.effectAllowed = 'move'
                  setDragged(slot.id)
                }}
                onDragEnd={() => setDragged(null)}
                onDragOver={(e) => editing && e.preventDefault()}
                onDragEnter={() => dragged && move(dragged, i)}
              >
                {editing && (
                  <div className="slot-tools">
                    <GripVertical size={18} />
                    <b className="grow clip">{PANELS[slot.id]!.name}</b>
                    <IconButton size="s" icon={ChevronLeft} label="Mover antes" disabled={i === 0} onClick={() => move(slot.id, i - 1)} />
                    <IconButton size="s" icon={ChevronRight} label="Mover después" disabled={i === slots.length - 1} onClick={() => move(slot.id, i + 1)} />
                    <IconButton size="s" icon={Minimize2} label="Más estrecho" disabled={slot.span <= 4} onClick={() => change(slot.id, { span: slot.span - 1 })} />
                    <IconButton size="s" icon={Maximize2} label="Más ancho" disabled={slot.span >= 12} onClick={() => change(slot.id, { span: slot.span + 1 })} />
                    <IconButton size="s" icon={EyeOff} label="Ocultar" onClick={() => change(slot.id, { hidden: true })} />
                  </div>
                )}
                <div inert={editing} className="slot-body">
                  {PANELS[slot.id]!.render(overview)}
                </div>
              </div>
            ),
        )}
      </div>
    </section>
  )
}

const More = ({ to, children = 'Ver todo' }: { to: string; children?: ReactNode }) => (
  <Link to={to} className="link small">
    {children}
  </Link>
)

function MissionsPanel({ runs }: { runs: Run[] }) {
  return (
    <Panel title="Misiones en marcha" extra={<More to="/activity?view=runs" />}>
      {runs.length ? (
        <div className="list bleed">
          {runs.slice(0, 5).map((r) => (
            <Link key={r.id} to={`/activity/${r.id}`} className="line">
              <AgentFace id={r.agent_id} />
              <div className="grow">
                <b className="clip" style={{ display: 'block', fontWeight: 580 }}>
                  {r.title}
                </b>
                <span className="small dim">
                  {r.tasks_total > 0 && `${r.tasks_done} de ${plural(r.tasks_total, 'paso', 'pasos')} · `}
                  {r.usage.tokens ? `${short(r.usage.tokens)} tokens` : ago(r.created_at)}
                </span>
              </div>
              <Status tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].name}</Status>
            </Link>
          ))}
        </div>
      ) : (
        <Empty title="Ningún trabajo en marcha">
          <p>Escribe un objetivo arriba y elige «Misión»: el equipo se reparte los pasos y tú apruebas el plan.</p>
        </Empty>
      )}
    </Panel>
  )
}

function TasksPanel({ tasks }: { tasks: Overview['tasks']['next'] }) {
  return (
    <Panel title="Tareas pendientes" extra={<More to="/projects" />}>
      {tasks.length ? (
        <div className="list bleed">
          {tasks.slice(0, 6).map((t) => (
            <Link key={t.id} to={`/projects/${t.project_id}?task=${t.id}`} className="line">
              <Dot tone={t.overdue ? 'bad' : t.status === 'in_progress' ? 'cold' : t.status === 'blocked' ? 'caution' : 'idle'} />
              <div className="grow">
                <span className="clip" style={{ display: 'block', fontWeight: 550 }}>
                  {t.title}
                </span>
                <span className="small dim clip" style={{ display: 'block' }}>
                  {t.waiting_for.length ? `Espera a «${t.waiting_for[0]}»` : t.project_name}
                </span>
              </div>
              {t.due_date && <span className={cx('small', t.overdue ? 'late' : 'dim')}>{t.overdue ? `venció ${due(t.due_date)}` : due(t.due_date)}</span>}
            </Link>
          ))}
        </div>
      ) : (
        <Empty title="Nada pendiente">
          <p>Las tareas de todos tus proyectos aparecen aquí, primero lo que vence antes.</p>
        </Empty>
      )}
    </Panel>
  )
}

export const TOKENS: Series[] = [
  { key: 'input', name: 'Leídos', color: 'var(--s1)' },
  { key: 'output', name: 'Escritos', color: 'var(--s2)' },
]
export const hourly = (m: Metrics) =>
  m.series.map((p) => ({
    label: m.hours > 48 ? p.t.slice(8, 10) + '/' + p.t.slice(5, 7) : p.t.slice(11, 13) + ' h',
    full: m.hours > 48 ? p.t.slice(8, 10) + '/' + p.t.slice(5, 7) : `${p.t.slice(11, 13)}:00`,
    values: { input: p.input, output: p.output },
  }))

function UsagePanel() {
  const metrics = useApi<Metrics>('/metrics?hours=24')
  return (
    <Load of={metrics} height={260} rows={1}>
      {(m) =>
        m.calls ? (
          <ChartPanel
            title="Uso de los modelos, últimas 24 horas"
            first="Hora"
            unit="tokens"
            rows={hourly(m)}
            series={TOKENS}
            note={`${plural(m.calls, 'consulta', 'consultas')}, todas en este Mac. ${m.tokens_per_second.p50 ? `Escribe ${Math.round(m.tokens_per_second.p50)} tokens por segundo.` : ''}`}
          >
            <Columns rows={hourly(m)} series={TOKENS} unit="tokens" label="Tokens leídos y escritos por hora en las últimas 24 horas" />
          </ChartPanel>
        ) : (
          <Panel title="Uso de los modelos">
            <Empty title="Sin consultas en las últimas 24 horas">
              <p>Aquí verás cuánto leen y escriben los modelos, hora a hora.</p>
            </Empty>
          </Panel>
        )
      }
    </Load>
  )
}

function MachinePanel() {
  const resources = useApi<Resources>('/resources', { every: 5000 })
  return (
    <Panel title="Este Mac">
      <Load of={resources}>
        {(r) => {
          const free = r.memory.total - r.memory.used
          const disk = (1 - r.disk.free / r.disk.total) * 100
          const tone = (v: number) => (v > 92 ? 'bad' : v > 82 ? 'caution' : undefined)
          return (
            <div className="stack" style={{ gap: 17 }}>
              {[
                { name: 'Procesador', value: r.cpu, text: `${Math.round(r.cpu)} % de ${r.cores} núcleos` },
                { name: 'Memoria', value: r.memory.percent, text: `${bytes(free)} libres de ${bytes(r.memory.total)}` },
                { name: 'Disco', value: disk, text: `${bytes(r.disk.free)} libres` },
              ].map((m) => (
                <div key={m.name}>
                  <div className="row" style={{ marginBottom: 7 }}>
                    <span className="grow">{m.name}</span>
                    <span className="small soft num">{m.text}</span>
                  </div>
                  <Meter value={m.value} tone={tone(m.value)} label={m.name} />
                </div>
              ))}
              <p className="small soft">
                {r.models.length ? `En memoria: ${r.models.map((m) => `${m.name} (${bytes(m.memory)})`).join(', ')}.` : 'Ningún modelo ocupa memoria ahora.'}
                {r.queue > 0 && ` ${plural(r.queue, 'consulta espera', 'consultas esperan')} turno.`} JARVIS lleva {duration(r.process.uptime_s)} en marcha.
              </p>
            </div>
          )
        }}
      </Load>
    </Panel>
  )
}

function ProjectsPanel({ projects }: { projects: Overview['projects'] }) {
  return (
    <Panel title="Proyectos" extra={<More to="/projects" />}>
      {projects.length ? (
        <div className="list bleed">
          {projects.slice(0, 5).map((p) => (
            <Link key={p.id} to={`/projects/${p.id}`} className="line">
              <div className="grow stack" style={{ gap: 7 }}>
                <div className="row">
                  <b className="clip grow" style={{ fontWeight: 580 }}>
                    {p.name}
                  </b>
                  <span className="small dim num">{p.summary.total ? `${p.summary.done} de ${count(p.summary.total)}` : PROJECT_STATUS[p.status].name}</span>
                </div>
                <Meter value={p.summary.progress} label={`Progreso de ${p.name}`} />
              </div>
            </Link>
          ))}
        </div>
      ) : (
        <Empty title="Todavía no hay proyectos">
          <Link to="/projects?new=1" className="btn s">
            Crear un proyecto
          </Link>
        </Empty>
      )}
    </Panel>
  )
}

const EVENT_TONE = { info: 'idle', success: 'good', warning: 'caution', error: 'bad' } as const
function RecentPanel({ events }: { events: Overview['recent'] }) {
  const now = useNow()
  return (
    <Panel title="Actividad reciente" extra={<More to="/activity" />}>
      {events.length ? (
        <ul className="feed">
          {events.slice(0, 9).map((e) => (
            <li key={e.id}>
              <Dot tone={EVENT_TONE[e.level]} />
              <span className="grow clip" title={e.message}>
                {e.message}
              </span>
              <time className="small dim" dateTime={e.ts} title={time(e.ts)}>
                {ago(e.ts, now)}
              </time>
            </li>
          ))}
        </ul>
      ) : (
        <p className="dim">Sin actividad todavía.</p>
      )}
    </Panel>
  )
}

function AutomationsPanel({ info }: { info: Overview['automations'] }) {
  return (
    <Panel title="Automatizaciones" extra={<More to="/automation" />}>
      {info.total ? (
        <div className="stack">
          <p className="soft">
            {info.enabled ? `${plural(info.enabled, 'activa', 'activas')} de ${info.total}.` : `Hay ${info.total}, todas apagadas.`}
            {info.running > 0 && ` ${plural(info.running, 'en marcha', 'en marcha')} ahora.`}
            {info.failed_day > 0 && ` ${plural(info.failed_day, 'fallo', 'fallos')} en las últimas 24 horas.`}
          </p>
          {info.next.length > 0 && (
            <div className="list bleed">
              {info.next.map((a) => (
                <Link key={a.id} to={`/automation/${a.id}`} className="line">
                  <span className="grow clip">{a.name}</span>
                  <span className="small dim">{ago(a.next_run_at)}</span>
                </Link>
              ))}
            </div>
          )}
        </div>
      ) : (
        <Empty title="Sin automatizaciones">
          <Link to="/automation" className="btn s">
            Ver ejemplos listos
          </Link>
        </Empty>
      )}
    </Panel>
  )
}

function AgentsPanel({ agents }: { agents: Overview['agents'] }) {
  return (
    <Panel title="Agentes" extra={<More to="/agents" />}>
      <div className="list bleed">
        {agents.map((a) => (
          <AgentLine key={a.id} agent={a} />
        ))}
      </div>
    </Panel>
  )
}
function AgentLine({ agent }: { agent: Overview['agents'][number] }) {
  return (
    <Link to={`/agents/${agent.id}`} className="line" style={{ paddingBlock: 7 }}>
      <AgentFace id={agent.id} size="s" activity={agent.activity} enabled={agent.enabled} />
      <span className="grow clip">{agent.name}</span>
      <span className="small dim clip">{agent.enabled ? agent.activity.detail || ACTIVITY[agent.activity.state] : 'Desactivado'}</span>
    </Link>
  )
}

/** Mantiene a la vista el final de una lista que crece, salvo que el usuario haya subido a leer. */
export function useStick<T extends HTMLElement>(signal: unknown) {
  const ref = useRef<T>(null)
  const pinned = useRef(true)
  useEffect(() => {
    const box = ref.current
    if (box && pinned.current) box.scrollTop = box.scrollHeight
  }, [signal])
  const onScroll = () => {
    const box = ref.current!
    pinned.current = box.scrollHeight - box.scrollTop - box.clientHeight < 90
  }
  return { ref, onScroll, pin: () => (pinned.current = true) }
}
