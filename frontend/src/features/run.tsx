import { ArrowDown, ArrowLeft, ArrowUp, Ban, Ellipsis, GitBranch, type LucideIcon, MessageSquareText, Pause, Pencil, Play, Plus, RotateCw, ScanSearch, Trash2, TriangleAlert, Wrench } from 'lucide-react'
import { type ReactNode, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApprovalList } from '../app/approval'
import { api } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { between, count, dateTime, decimal, duration, plural, short, time } from '../lib/format'
import { tidy } from '../lib/graph'
import { OPEN_RUNS, RUN_STATUS, STEP_STATUS } from '../lib/labels'
import { attempt } from '../lib/store'
import type { Audit, Plan, RunDetail, RunMessage, RunStep, RunTask, Source } from '../lib/types'
import { AgentFace, Area, Button, Checks, confirm, cx, Empty, Field, IconButton, Input, Item, Layer, Load, Meter, Note, PageHead, Panel, Popover, Segmented, Select, Status, useNow } from '../ui'
import { Markdown } from '../ui/markdown'
import { NewMission } from './activity'
import { ArtifactLine } from './artifact'
import { Cite, useAgentNames } from './chat'

const cite = (s: Source) => <Cite source={s} />

type Run = RunDetail & { options: RunDetail['options'] & { sources?: Source[] } }

export function RunPage() {
  const { id = '' } = useParams()
  const run = useApi<Run>(`/runs/${id}`)
  return (
    <div className="stage">
      <Load of={run} height={110}>
        {(r) => <Work key={r.id} run={r} />}
      </Load>
    </div>
  )
}

function Work({ run: r }: { run: Run }) {
  const names = useAgentNames()
  const open = OPEN_RUNS.includes(r.status)
  useNow(open ? 1000 : 60_000)
  const [picked, setPicked] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [again, setAgain] = useState(false)
  const navigate = useNavigate()
  const act = (what: 'pause' | 'resume' | 'cancel', done: string) => attempt(api.post(`/runs/${r.id}/${what}`).then(() => refresh('/runs', '/overview', '/approvals')), done)
  const pending = r.approvals.filter((a) => a.status === 'pending')
  const active = r.tasks.find((t) => ['running', 'auditing', 'waiting_approval'].includes(t.status))
  const task = r.tasks.find((t) => t.id === picked) ?? active ?? (r.tasks.length === 1 ? r.tasks[0] : undefined)
  const sources = r.options.sources ?? []
  const mission = r.kind === 'mission'
  return (
    <>
      <PageHead
        back={
          <Link to="/activity?view=runs" className="crumb">
            <ArrowLeft size={15} /> Activity
          </Link>
        }
        title={<span className="run-title">{r.title}</span>}
      >
        {r.status === 'paused' ? (
          <Button variant="primary" icon={Play} onClick={() => act('resume', 'En marcha otra vez')}>
            Reanudar
          </Button>
        ) : (
          open && (
            <Button icon={Pause} onClick={() => act('pause', 'En pausa: retomará donde estaba')}>
              Pausar
            </Button>
          )
        )}
        {(open || r.status === 'paused') && (
          <Button
            icon={Ban}
            onClick={async () => {
              if (await confirm({ title: '¿Cancelar este trabajo?', body: 'Se detiene ahora. Lo que ya esté hecho se conserva, pero no se podrá reanudar.', action: 'Cancelar el trabajo', danger: true })) await act('cancel', 'Cancelado')
            }}
          >
            Cancelar
          </Button>
        )}
        {!open && r.status !== 'paused' && (
          <Button icon={RotateCw} onClick={() => setAgain(true)}>
            Repetir
          </Button>
        )}
        {!open && (
          <Popover width={230} trigger={(p) => <IconButton icon={Ellipsis} label="Más opciones" {...p} />}>
            {(close) => (
              <Item
                icon={Trash2}
                danger
                onClick={async () => {
                  close()
                  if (!(await confirm({ title: '¿Eliminar del historial?', body: 'Se borra el registro de este trabajo. Los archivos que creó siguen en su carpeta.', action: 'Eliminar', danger: true }))) return
                  if (await attempt(api.delete(`/runs/${r.id}`), 'Eliminado')) {
                    navigate('/activity?view=runs')
                    await refresh('/runs', '/overview')
                  }
                }}
              >
                Eliminar del historial
              </Item>
            )}
          </Popover>
        )}
      </PageHead>
      <div className="row wrap small soft" style={{ gap: '8px 16px', marginBottom: 22 }}>
        <Status tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].name}</Status>
        <span>{mission ? 'Misión' : `Encargo a ${names[r.agent_id] ?? r.agent_id}`}</span>
        {r.project_id && (
          <Link className="link" to={`/projects/${r.project_id}`}>
            {r.project_name}
          </Link>
        )}
        {r.conversation_id && (
          <Link className="link" to={`/chat/${r.conversation_id}`}>
            Ver la conversación
          </Link>
        )}
        <span className="dim">
          {dateTime(r.created_at)}
          {r.started_at && `, ${between(r.started_at, r.finished_at)}`}
        </span>
      </div>

      <div className="stack" style={{ gap: 'var(--gap)' }}>
        {pending.length > 0 && <ApprovalList items={pending} />}
        {r.status === 'awaiting_plan' && r.plan && (
          <div>
            <Button icon={Pencil} onClick={() => setEditing(true)}>
              Cambiar el plan antes de aprobarlo
            </Button>
          </div>
        )}
        {r.error && <Note tone="bad">{r.error}</Note>}
        {!r.error && r.status_reason && r.status !== 'awaiting_plan' && r.status !== 'completed' && <Note tone={r.status === 'paused' ? 'caution' : 'info'}>{r.status_reason}</Note>}
        {r.goal !== r.title && (
          <details className="more">
            <summary>Lo que pediste</summary>
            <p style={{ whiteSpace: 'pre-line', maxWidth: '80ch' }}>{r.goal}</p>
          </details>
        )}

        <div className="columns">
          <div className="stack" style={{ gap: 'var(--gap)', minWidth: 0 }}>
            {r.result && (
              <Panel title="Resultado">
                <Markdown text={r.result} sources={sources} cite={cite} />
              </Panel>
            )}
            {r.tasks.length > 1 && (
              <Panel title="Reparto del trabajo" extra={<span className="small dim">{`${r.tasks.filter((t) => t.status === 'completed').length} de ${plural(r.tasks.length, 'paso', 'pasos')}`}</span>}>
                <TaskMap tasks={r.tasks} selected={task?.id} onPick={setPicked} names={names} />
              </Panel>
            )}
            {task && <TaskPanel task={task} tasks={r.tasks} names={names} sources={sources} alone={r.tasks.length === 1 && !!r.result} />}
            {r.status === 'planning' && !r.tasks.length && (
              <Panel>
                <p className="doing">JARVIS está preparando el plan</p>
              </Panel>
            )}
          </div>
          <div className="stack" style={{ gap: 'var(--gap)', minWidth: 0 }}>
            {r.artifacts.length > 0 && (
              <Panel title="Archivos creados">
                <div className="list bleed">
                  {r.artifacts.map((a) => (
                    <ArtifactLine key={a.id} artifact={a} />
                  ))}
                </div>
              </Panel>
            )}
            {r.audit && mission && <AuditPanel audit={r.audit} criteria={r.plan?.success_criteria} />}
            <Budget run={r} />
          </div>
        </div>
        <Diary run={r} task={picked} names={names} onClear={() => setPicked(null)} />
      </div>
      {editing && r.plan && <PlanEditor id={r.id} plan={r.plan} onClose={() => setEditing(false)} />}
      {again && <NewMission goal={r.goal} project={r.project_id ?? ''} onClose={() => setAgain(false)} />}
    </>
  )
}

/* ── Mapa de pasos: quién hace qué y qué espera a qué ──────────────── */
const BOX = { w: 236, h: 82, x: 292, y: 106 }
function TaskMap({ tasks, selected, onPick, names }: { tasks: RunTask[]; selected?: string; onPick: (id: string) => void; names: Record<string, string> }) {
  const links = useMemo(() => tasks.flatMap((t) => t.depends_on.map((source) => ({ source, target: t.key }))), [tasks])
  const at = useMemo(() => tidy(tasks.map((t) => t.key), links, { x: BOX.x, y: BOX.y }), [tasks, links])
  const width = Math.max(...Object.values(at).map((p) => p.x)) + BOX.w
  const height = Math.max(...Object.values(at).map((p) => p.y)) + BOX.h
  const status = Object.fromEntries(tasks.map((t) => [t.key, t.status]))
  return (
    <div className="scroll-x map">
      <div style={{ width, height, position: 'relative' }}>
        <svg width={width} height={height} aria-hidden>
          {links.map((l) => {
            const a = at[l.source]
            const b = at[l.target]
            if (!a || !b) return null
            const [x1, y1, x2, y2] = [a.x + BOX.w, a.y + BOX.h / 2, b.x, b.y + BOX.h / 2]
            const bend = Math.max(24, (x2 - x1) / 2)
            return <path key={`${l.source}-${l.target}`} d={`M${x1},${y1}C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`} className={status[l.source] === 'completed' ? 'done' : undefined} />
          })}
        </svg>
        {tasks.map((t) => (
          <button key={t.id} type="button" className={cx('map-task', `st-${t.status}`)} aria-pressed={t.id === selected} style={{ left: at[t.key]!.x, top: at[t.key]!.y, width: BOX.w, height: BOX.h }} onClick={() => onPick(t.id)}>
            <AgentFace id={t.agent_id} activity={t.status === 'running' ? { state: 'thinking' } : t.status === 'waiting_approval' ? { state: 'waiting' } : undefined} />
            <span className="grow">
              <b className="clip-2">{t.title}</b>
              <span className="small row" style={{ gap: 6 }}>
                <i className={cx('dot', STEP_STATUS[t.status]?.tone)} />
                <span className="clip">
                  {names[t.agent_id] ?? t.agent_id}, {STEP_STATUS[t.status]?.name.toLowerCase()}
                </span>
              </span>
            </span>
          </button>
        ))}
      </div>
    </div>
  )
}

function TaskPanel({ task: t, tasks, names, sources, alone }: { task: RunTask; tasks: RunTask[]; names: Record<string, string>; sources: Source[]; alone: boolean }) {
  const before = t.depends_on.map((key) => tasks.find((x) => x.key === key)?.title).filter(Boolean)
  return (
    <Panel title={tasks.length > 1 ? t.title : 'Encargo'} extra={<Status tone={STEP_STATUS[t.status]!.tone}>{STEP_STATUS[t.status]!.name}</Status>}>
      <div className="stack">
        <p className="small soft">
          {[names[t.agent_id] ?? t.agent_id, t.started_at && between(t.started_at, t.finished_at), t.attempts > 1 && `${t.attempts} intentos`, before.length && `después de «${before.join('» y «')}»`].filter(Boolean).join(', ')}
        </p>
        <details className="more" open={!t.output && !alone}>
          <summary>Lo que se le pidió</summary>
          <p style={{ whiteSpace: 'pre-line' }}>{t.instructions}</p>
          <p className="soft" style={{ marginTop: 6 }}>
            Debe entregar: {t.deliverable}
          </p>
        </details>
        {t.error && <Note tone="bad">{t.error}</Note>}
        {t.output && !alone && <Markdown text={t.output} sources={sources} cite={cite} />}
        {t.audit && <Verdict audit={t.audit} />}
      </div>
    </Panel>
  )
}

/** Hechos que comprueba el programa y, después, lo que ha repasado el Auditor. */
const reviewed = (a: Pick<Audit, 'checks' | 'points'>) => [
  ...(a.checks ?? []).map((c) => ({ text: c.name, ok: c.ok, detail: c.detail })),
  ...(a.points ?? []).map((p) => ({ text: p.asked, ok: p.met, detail: p.found })),
]

function Verdict({ audit: a }: { audit: Audit }) {
  const checks = reviewed(a)
  return (
    <div className="verdict">
      <p className="row">
        <ScanSearch size={18} style={{ color: a.approved ? 'var(--good)' : 'var(--caution)' }} />
        <b className="grow">{a.approved ? 'El Auditor lo da por bueno' : 'El Auditor pidió cambios'}</b>
        {checks.length > 0 && (
          <span className="num soft">
            {checks.filter((c) => c.ok).length} de {checks.length}
          </span>
        )}
      </p>
      {checks.length > 0 && <Checks items={checks} />}
      {a.issues.length > 0 && (
        <ul className="points small soft">
          {a.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      )}
      {a.corrections && !a.approved && <p className="small soft">Qué corregir: {a.corrections}</p>}
    </div>
  )
}

function AuditPanel({ audit, criteria }: { audit: Audit; criteria?: string[] }) {
  return (
    <Panel title="Revisión final">
      <Verdict audit={audit} />
      {!!criteria?.length && !audit.points?.length && (
        <div style={{ marginTop: 14 }}>
          <p className="sub">Se pedía que</p>
          <ul className="points small soft">
            {criteria.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  )
}

function Budget({ run: r }: { run: Run }) {
  const minutes = (r.usage.seconds ?? 0) / 60
  const rows = [
    { name: 'Tiempo de trabajo', used: minutes, max: r.budget.minutes, text: `${r.usage.seconds ? duration(Math.max(1, r.usage.seconds)) : 'nada'} de ${r.budget.minutes} min` },
    { name: 'Consultas al modelo', used: r.usage.llm_calls ?? 0, max: r.budget.llm_calls, text: `${count(r.usage.llm_calls ?? 0)} de ${count(r.budget.llm_calls)}` },
    { name: 'Usos de herramientas', used: r.usage.tool_calls ?? 0, max: r.budget.tool_calls, text: `${count(r.usage.tool_calls ?? 0)} de ${count(r.budget.tool_calls)}` },
    { name: 'Tokens', used: r.usage.tokens ?? 0, max: r.budget.tokens, text: `${short(r.usage.tokens ?? 0)} de ${short(r.budget.tokens)}` },
  ]
  return (
    <Panel title="Gasto y límites">
      <div className="stack" style={{ gap: 15 }}>
        {rows.map((b) => {
          const part = (b.used / b.max) * 100
          return (
            <div key={b.name}>
              <div className="row" style={{ marginBottom: 6 }}>
                <span className="grow">{b.name}</span>
                <span className="small soft num">{b.text}</span>
              </div>
              <Meter value={part} tone={part > 95 ? 'bad' : part > 80 ? 'caution' : undefined} label={`${b.name}: ${decimal(part)} %`} />
            </div>
          )
        })}
      </div>
    </Panel>
  )
}

/* ── Diario ────────────────────────────────────────────────────────── */
const STEP_ICON: Record<string, LucideIcon> = { think: MessageSquareText, tool: Wrench, decision: GitBranch, audit: ScanSearch, error: TriangleAlert }
const KIND: Record<RunMessage['kind'], string> = {
  assignment: 'encarga',
  result: 'entrega',
  review_request: 'pide una revisión',
  correction: 'pide cambios',
  approval: 'da el visto bueno',
  question: 'pregunta',
  answer: 'responde',
  report: 'informa',
}

function Diary({ run: r, task, names, onClear }: { run: Run; task: string | null; names: Record<string, string>; onClear: () => void }) {
  const [view, setView] = useState<'steps' | 'messages'>('steps')
  const steps = r.steps.filter((s) => !task || s.task_id === task)
  const messages = r.messages.filter((m) => !task || m.task_id === task)
  const chosen = r.tasks.find((t) => t.id === task)
  return (
    <Panel
      title={
        <Segmented
          size="s"
          tabs
          label="Qué ver"
          value={view}
          onChange={setView}
          options={[
            { value: 'steps', label: 'Paso a paso', count: steps.length },
            { value: 'messages', label: 'Lo que se dicen los agentes', count: messages.length },
          ]}
        />
      }
      extra={
        chosen && r.tasks.length > 1 ? (
          <button type="button" className="chip" aria-pressed onClick={onClear} title="Ver todos los pasos">
            Solo «{chosen.title}»
          </button>
        ) : undefined
      }
    >
      {view === 'steps' ? (
        steps.length ? (
          <div className="list bleed">
            {steps.map((s) => (
              <StepLine key={s.id} step={s} who={names[s.agent_id ?? ''] ?? (s.agent_id === 'user' ? 'Tú' : (s.agent_id ?? ''))} />
            ))}
          </div>
        ) : (
          <Empty title="Aún no hay nada que contar" />
        )
      ) : messages.length ? (
        <div className="stack" style={{ gap: 12 }}>
          {messages.map((m) => (
            <Exchange key={m.id} message={m} names={names} />
          ))}
        </div>
      ) : (
        <Empty title="Todavía no se han dicho nada" />
      )}
    </Panel>
  )
}

function StepLine({ step: s, who }: { step: RunStep; who: string }) {
  const Icon = STEP_ICON[s.type] ?? MessageSquareText
  const facts = Object.entries(s.content).filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && !v.length))
  return (
    <details className="event">
      <summary>
        <time className="num dim">{time(s.created_at)}</time>
        <Icon size={17} className={s.type} />
        <span className="grow clip-2">{s.title}</span>
        <span className="small dim only-wide">{who}</span>
        <span className="small dim num">{s.duration_ms != null ? duration(s.duration_ms / 1000) : ''}</span>
      </summary>
      <div className="stack small" style={{ gap: 9 }}>
        {facts.map(([key, value]) => (
          <Fact key={key} name={key} value={value} />
        ))}
        {!facts.length && <p className="soft">Sin más detalles.</p>}
      </div>
    </details>
  )
}

const FACT: Record<string, string> = {
  summary: 'Resumen',
  tasks: 'Tareas',
  text: 'Lo que escribió',
  result: 'Lo que obtuvo',
  tool: 'Herramienta',
  status: 'Estado',
  reason: 'Motivo',
  feedback: 'Lo que pediste',
  error: 'Error',
  approved: 'Aprobado',
  issues: 'Problemas',
  corrections: 'Correcciones',
  checks: 'Comprobaciones automáticas',
  points: 'Punto por punto',
  task: 'Tarea',
  agent: 'Agente',
  times: 'Veces',
}
function Fact({ name, value }: { name: string; value: unknown }): ReactNode {
  if (name === 'call_id' || name === 'reviewed_by_model' || value === '' || value === null || (Array.isArray(value) && !value.length)) return null
  const label = <b className="soft">{FACT[name] ?? name}</b>
  if (typeof value === 'string' && value.length > 90)
    return (
      <div>
        {label}
        <pre className="raw">{value}</pre>
      </div>
    )
  if (name === 'checks' || name === 'points')
    return (
      <div>
        {label}
        <Checks items={reviewed(name === 'checks' ? { checks: value as Audit['checks'] } : { points: value as Audit['points'] })} />
      </div>
    )
  if (Array.isArray(value))
    return (
      <div>
        {label}
        <ul className="points">
          {value.map((v, i) => (
            <li key={i}>{typeof v === 'string' ? v : JSON.stringify(v)}</li>
          ))}
        </ul>
      </div>
    )
  return (
    <p>
      {label}: {typeof value === 'boolean' ? (value ? 'sí' : 'no') : name === 'status' ? (STEP_STATUS[String(value)]?.name ?? String(value)) : typeof value === 'object' ? JSON.stringify(value) : String(value)}
    </p>
  )
}

function Exchange({ message: m, names }: { message: RunMessage; names: Record<string, string> }) {
  const [open, setOpen] = useState(false)
  const long = m.content.length > 340
  const name = (id: string) => names[id] ?? (id === 'user' ? 'Tú' : id)
  return (
    <article className="exchange">
      <AgentFace id={m.from_agent} />
      <div className="grow">
        <p className="small">
          <b>{name(m.from_agent)}</b> <span className="soft">{KIND[m.kind] ?? m.kind}</span> <span className="soft">a</span> <b>{name(m.to_agent)}</b> <span className="dim">{time(m.created_at)}</span>
        </p>
        <Markdown text={long && !open ? `${m.content.slice(0, 320).trimEnd()}…` : m.content} />
        {long && (
          <button type="button" className="link small" onClick={() => setOpen(!open)}>
            {open ? 'Ver menos' : 'Ver todo'}
          </button>
        )}
      </div>
    </article>
  )
}

/* ── Cambiar el plan ───────────────────────────────────────────────── */
type PlanTask = Plan['tasks'][number]
/** Quita un paso y renumera las dependencias de los demás. */
export function dropTask(tasks: PlanTask[], index: number): PlanTask[] {
  return tasks.filter((_, n) => n !== index).map((t) => ({ ...t, depends_on: t.depends_on.filter((d) => d !== index + 1).map((d) => (d > index + 1 ? d - 1 : d)) }))
}
/** Intercambia un paso con el anterior. Quien pase delante deja de depender de lo que ahora va detrás. */
export function raiseTask(tasks: PlanTask[], index: number): PlanTask[] {
  const next = [...tasks]
  ;[next[index - 1], next[index]] = [next[index]!, next[index - 1]!]
  const swap = (d: number) => (d === index ? index + 1 : d === index + 1 ? index : d)
  return next.map((t, n) => ({ ...t, depends_on: t.depends_on.map(swap).filter((d) => d <= n) }))
}

function PlanEditor({ id, plan, onClose }: { id: string; plan: Plan; onClose: () => void }) {
  const [draft, setDraft] = useState(plan)
  const { data: agents } = useAgents()
  const workers = (agents ?? []).filter((a) => a.id !== 'jarvis' && a.enabled)
  const edit = (i: number, change: Partial<PlanTask>) => setDraft((p) => ({ ...p, tasks: p.tasks.map((t, n) => (n === i ? { ...t, ...change } : t)) }))
  return (
    <Layer
      title="Cambiar el plan"
      width={820}
      onClose={onClose}
      onSubmit={async () => {
        const body = { ...draft, success_criteria: draft.success_criteria.map((c) => c.trim()).filter(Boolean) }
        if (await attempt(api.put(`/runs/${id}/plan`, body).then(() => refresh('/runs', '/approvals', '/overview')), 'Plan actualizado: revísalo y apruébalo')) onClose()
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" disabled={!draft.tasks.length}>
            Guardar el plan
          </Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 18 }}>
        <Field label="Cómo se va a conseguir">
          <Area rows={2} maxLength={700} value={draft.summary} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} />
        </Field>
        <ol className="stack">
          {draft.tasks.map((t, i) => (
            <li key={i} className="plan-task">
              <header className="row">
                <span className="num dim">{i + 1}</span>
                <Input className="s grow" required value={t.title} aria-label={`Título del paso ${i + 1}`} onChange={(e) => edit(i, { title: e.target.value })} />
                <Select className="s" style={{ width: 160 }} aria-label="Agente" value={t.agent} onChange={(agent) => edit(i, { agent })} options={workers.map((a) => ({ value: a.id, label: a.name }))} />
                <IconButton size="s" icon={ArrowUp} label="Subir" disabled={i === 0} onClick={() => setDraft({ ...draft, tasks: raiseTask(draft.tasks, i) })} />
                <IconButton size="s" icon={ArrowDown} label="Bajar" disabled={i === draft.tasks.length - 1} onClick={() => setDraft({ ...draft, tasks: raiseTask(draft.tasks, i + 1) })} />
                <IconButton size="s" icon={Trash2} label="Quitar" disabled={draft.tasks.length === 1} onClick={() => setDraft({ ...draft, tasks: dropTask(draft.tasks, i) })} />
              </header>
              <Field label="Qué tiene que hacer">
                <Area required rows={2} value={t.instructions} onChange={(e) => edit(i, { instructions: e.target.value })} />
              </Field>
              <Field label="Qué tiene que entregar">
                <Input className="s" required value={t.deliverable} onChange={(e) => edit(i, { deliverable: e.target.value })} />
              </Field>
              {i > 0 && (
                <div className="row wrap small" role="group" aria-label="Espera a" style={{ gap: 6 }}>
                  <span className="soft">Espera a</span>
                  {draft.tasks.slice(0, i).map((_, n) => (
                    <button key={n} type="button" className="chip" aria-pressed={t.depends_on.includes(n + 1)} onClick={() => edit(i, { depends_on: t.depends_on.includes(n + 1) ? t.depends_on.filter((d) => d !== n + 1) : [...t.depends_on, n + 1].sort((a, b) => a - b) })}>
                      Paso {n + 1}
                    </button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
        {draft.tasks.length < 8 && (
          <Button size="s" icon={Plus} style={{ justifySelf: 'start' }} onClick={() => setDraft({ ...draft, tasks: [...draft.tasks, { title: '', agent: workers[0]?.id ?? 'researcher', instructions: '', deliverable: '', depends_on: draft.tasks.length ? [draft.tasks.length] : [] }] })}>
            Añadir un paso
          </Button>
        )}
        <Field label="Se dará por bueno si" hint="Una condición por línea. El Auditor las comprueba al final.">
          <Area rows={3} required value={draft.success_criteria.join('\n')} onChange={(e) => setDraft({ ...draft, success_criteria: e.target.value.split('\n') })} />
        </Field>
      </div>
    </Layer>
  )
}
