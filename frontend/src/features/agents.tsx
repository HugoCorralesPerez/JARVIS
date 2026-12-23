import { ArrowLeft, MessageCircle, Plus, RotateCcw, Send, Trash2, Wrench } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { ago, decimal, duration, plural } from '../lib/format'
import { ACTIVITY, LEVELS, MODE, RUN_STATUS, STEP_STATUS, TASK_STATUS } from '../lib/labels'
import { attempt } from '../lib/store'
import type { Activity, Agent, AgentDetail, Models, Project, Run, Tool } from '../lib/types'
import { AgentFace, Area, Button, confirm, cx, Empty, Field, IconButton, Input, Layer, Load, PageHead, Panel, Segmented, Select, Status, Switch, useActivity } from '../ui'

export function Agents() {
  const { id } = useParams()
  return id ? <AgentPage key={id} id={id} /> : <Team />
}

const TONE = { idle: 'good', thinking: 'cold', tool: 'cold', waiting: 'warm' } as const
export function Doing({ activity, enabled = true }: { activity: Activity; enabled?: boolean }) {
  if (!enabled) return <Status tone="idle">Desactivado</Status>
  return <Status tone={TONE[activity.state]}>{activity.state === 'tool' ? activity.detail || ACTIVITY.tool : ACTIVITY[activity.state]}</Status>
}

/* ── Equipo ────────────────────────────────────────────────────────── */
function Team() {
  const agents = useAgents()
  const [creating, setCreating] = useState(false)
  const [assigning, setAssigning] = useState<Agent | null>(null)
  return (
    <div className="stage">
      <PageHead title="Agents" about="Cada agente tiene sus propias instrucciones, herramientas y límite de permisos. JARVIS reparte el trabajo y el Auditor lo revisa.">
        <Button icon={Plus} onClick={() => setCreating(true)}>
          Crear agente
        </Button>
      </PageHead>
      <Load of={agents} height={150}>
        {(items) => (
          <div className="team">
            {items.map((a) => (
              <Card key={a.id} agent={a} onAssign={() => setAssigning(a)} />
            ))}
          </div>
        )}
      </Load>
      {creating && <CreateAgent onClose={() => setCreating(false)} />}
      {assigning && <Assign agent={assigning} onClose={() => setAssigning(null)} />}
    </div>
  )
}

function Card({ agent: a, onAssign }: { agent: Agent; onAssign: () => void }) {
  const activity = useActivity(a.id, a.activity)
  return (
    <article className={cx('panel agent-card', a.id === 'jarvis' && 'lead', activity.state !== 'idle' && 'busy')}>
      <header className="row" style={{ alignItems: 'flex-start', gap: 14 }}>
        <AgentFace id={a.id} size="l" activity={activity} enabled={a.enabled} />
        <div className="grow">
          <h2>
            <Link to={`/agents/${a.id}`} className="cover">
              {a.name}
            </Link>
          </h2>
          <p className="soft small">{a.role}</p>
        </div>
      </header>
      <p className="soft">{a.description}</p>
      <ul className="row wrap" style={{ gap: 6 }}>
        {a.capabilities.slice(0, a.id === 'jarvis' ? 6 : 3).map((c) => (
          <li key={c} className="chip">
            {c}
          </li>
        ))}
      </ul>
      <footer className="row">
        <Doing activity={activity} enabled={a.enabled} />
        <span className="small dim clip grow">
          {a.stats.total > 0 ? plural(a.stats.total, 'encargo', 'encargos') : 'Sin encargos todavía'}
        </span>
        <IconButton icon={Send} label={`Encargar algo a ${a.name}`} size="s" disabled={!a.enabled} onClick={onAssign} />
      </footer>
    </article>
  )
}

/* ── Ficha ─────────────────────────────────────────────────────────── */
type Tab = 'work' | 'profile' | 'tools'
function AgentPage({ id }: { id: string }) {
  const detail = useApi<AgentDetail>(`/agents/${id}`)
  const activity = useActivity(id, detail.data?.activity)
  const [tab, setTab] = useState<Tab>('work')
  const [assigning, setAssigning] = useState(false)
  const navigate = useNavigate()
  const a = detail.data
  const patch = (body: object, done?: string) => attempt(api.patch(`/agents/${id}`, body).then(() => refresh('/agents', '/overview', '/tools', '/models')), done)
  return (
    <div className="stage">
      <Load of={detail} height={110}>
        {() => null}
      </Load>
      {a && (
        <>
          <PageHead
            back={
              <Link to="/agents" className="crumb">
                <ArrowLeft size={15} /> Agents
              </Link>
            }
            title={
              <span className="row" style={{ gap: 18 }}>
                <AgentFace id={a.id} size="l" activity={activity} enabled={a.enabled} /> {a.name}
              </span>
            }
            about={a.description}
          />
          <div className="row wrap" style={{ marginBottom: 22 }}>
            <Button
              variant="primary"
              icon={MessageCircle}
              disabled={!a.enabled}
              onClick={async () => {
                const c = await attempt(api.post<{ id: string }>('/conversations', { agent_id: id }))
                if (c) navigate(`/chat/${c.id}`)
              }}
            >
              Conversar
            </Button>
            <Button icon={Send} disabled={!a.enabled} onClick={() => setAssigning(true)}>
              Encargar una tarea
            </Button>
            <Doing activity={activity} enabled={a.enabled} />
            {id !== 'jarvis' && (
              <label className="row small soft push">
                {a.enabled ? 'Activado' : 'Desactivado'}
                <Switch checked={a.enabled} onChange={(enabled) => patch({ enabled })} label={`${a.name} activado`} />
              </label>
            )}
          </div>
          <div style={{ marginBottom: 20 }}>
            <Segmented
              tabs
              label="Secciones del agente"
              value={tab}
              onChange={setTab}
              options={[
                { value: 'work', label: 'Trabajo' },
                { value: 'profile', label: 'Instrucciones y modelo' },
                { value: 'tools', label: 'Herramientas', count: a.tools.length },
              ]}
            />
          </div>
          {tab === 'work' && <Work a={a} />}
          {tab === 'profile' && <Profile key={a.updated_at} a={a} patch={patch} />}
          {tab === 'tools' && <Toolbox a={a} patch={patch} />}
          {assigning && <Assign agent={a} onClose={() => setAssigning(false)} />}
        </>
      )}
    </div>
  )
}

function Work({ a }: { a: AgentDetail }) {
  const { data: tools } = useApi<Tool[]>('/tools')
  const title = (name: string) => tools?.find((t) => t.name === name)?.title ?? name
  return (
    <div className="columns">
      <Panel title="Encargos">
        {a.runs.length ? (
          <div className="list bleed">
            {a.runs.map((r) => (
              <Link key={r.id} to={`/activity/${r.id}`} className="line">
                <div className="grow">
                  <span className="clip" style={{ display: 'block', fontWeight: 560 }}>
                    {r.title}
                  </span>
                  <span className="small dim">
                    {ago(r.created_at)}
                    {r.usage.seconds ? `, ${duration(r.usage.seconds)}` : ''}
                    {r.project_name ? `, ${r.project_name}` : ''}
                  </span>
                </div>
                <Status tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].name}</Status>
              </Link>
            ))}
          </div>
        ) : (
          <Empty title="Todavía no ha trabajado">
            <p>Encárgale algo directamente o deja que JARVIS cuente con él en una misión.</p>
          </Empty>
        )}
      </Panel>
      <div className="stack" style={{ gap: 'var(--gap)' }}>
        <Panel title="Tareas asignadas">
          {a.tasks.length ? (
            <div className="list bleed">
              {a.tasks.map((t) => (
                <Link key={t.id} to={`/projects/${t.project_id}?task=${t.id}`} className="line">
                  <div className="grow">
                    <span className="clip" style={{ display: 'block' }}>
                      {t.title}
                    </span>
                    <span className="small dim">{t.project_name}</span>
                  </div>
                  <Status tone={TASK_STATUS[t.status].tone}>{TASK_STATUS[t.status].name}</Status>
                </Link>
              ))}
            </div>
          ) : (
            <p className="soft">Ninguna tarea de proyecto a su nombre.</p>
          )}
        </Panel>
        <Panel title="Últimas herramientas usadas" extra={a.stats.avg_seconds ? <span className="small dim">{duration(a.stats.avg_seconds)} de media por encargo</span> : undefined}>
          {a.calls.length ? (
            <ul className="stack" style={{ gap: 9 }}>
              {a.calls.slice(0, 12).map((c) => (
                <li key={c.id} className="row small">
                  <i className={cx('dot', STEP_STATUS[c.status]?.tone)} />
                  <span className="grow clip" title={c.error ?? c.result ?? undefined}>
                    {title(c.tool)}
                  </span>
                  <span className="dim">{c.status === 'ok' ? (c.duration_ms != null ? duration(c.duration_ms / 1000) : '') : STEP_STATUS[c.status]?.name}</span>
                  <span className="dim">{ago(c.created_at)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="soft">Aún no ha usado ninguna.</p>
          )}
        </Panel>
      </div>
    </div>
  )
}

function Profile({ a, patch }: { a: AgentDetail; patch: (body: object, done?: string) => Promise<unknown> }) {
  const [form, setForm] = useState({ name: a.name, role: a.role, description: a.description, instructions: a.instructions, max_steps: a.max_steps })
  const [model, setModel] = useState(a.profile.model ?? '')
  const [temperature, setTemperature] = useState(a.profile.temperature ?? null)
  const { data: models } = useApi<Models>('/models')
  const navigate = useNavigate()
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: key === 'max_steps' ? Number(e.target.value) : e.target.value })
  const save = () => patch({ ...form, profile: { ...a.profile, model: model || null, temperature } }, 'Cambios guardados')
  return (
    <div className="columns">
      <Panel title="Instrucciones">
        <div className="stack">
          <Field label="Responsabilidad y forma de trabajar" hint="Es lo primero que lee el modelo en cada encargo. Los permisos no se cambian aquí: ninguna instrucción puede ampliarlos.">
            <Area value={form.instructions} onChange={set('instructions')} rows={14} />
          </Field>
          <div className="two">
            <Field label="Nombre">
              <Input value={form.name} onChange={set('name')} disabled={a.id === 'jarvis'} />
            </Field>
            <Field label="Función">
              <Input value={form.role} onChange={set('role')} />
            </Field>
          </div>
          <Field label="Descripción" hint="JARVIS la usa para decidir a quién encarga cada paso.">
            <Area value={form.description} onChange={set('description')} rows={2} />
          </Field>
        </div>
      </Panel>
      <div className="stack" style={{ gap: 'var(--gap)' }}>
        <Panel title="Modelo">
          <div className="stack">
            <Field label="Modelo que usa" hint={`Ahora trabaja con ${a.model.model}, con ${a.model.num_ctx?.toLocaleString('es-ES')} tokens de contexto.`}>
              <Select value={model} onChange={setModel} options={[{ value: '', label: 'El general de JARVIS' }, ...(models?.installed ?? []).filter((m) => !m.capabilities.includes('embedding')).map((m) => ({ value: m.name, label: m.name }))]} />
            </Field>
            <Field label={`Creatividad: ${temperature === null ? 'la general' : decimal(temperature)}`} hint="Baja para datos y código; alta para ideas y textos.">
              <input type="range" min={0} max={1.2} step={0.1} value={temperature ?? a.model.temperature ?? 0.4} onChange={(e) => setTemperature(Number(e.target.value))} />
            </Field>
            <Field label="Máximo de pasos por encargo" hint="Al llegar al límite tiene que entregar lo que tenga.">
              <Input type="number" min={1} max={40} value={form.max_steps} onChange={set('max_steps')} />
            </Field>
          </div>
        </Panel>
        <div className="row wrap">
          <Button variant="primary" onClick={save}>
            Guardar cambios
          </Button>
          {a.builtin && a.modified && (
            <Button
              variant="ghost"
              icon={RotateCcw}
              onClick={async () => {
                if (await confirm({ title: `¿Volver a la versión original de ${a.name}?`, body: 'Se pierden los cambios que hayas hecho en sus instrucciones, herramientas y modelo.', action: 'Restablecer' }))
                  await attempt(api.post(`/agents/${a.id}/reset`).then(() => refresh('/agents')), 'Agente restablecido')
              }}
            >
              Restablecer
            </Button>
          )}
          {!a.builtin && (
            <Button
              variant="danger"
              icon={Trash2}
              onClick={async () => {
                if (!(await confirm({ title: `¿Eliminar a ${a.name}?`, body: 'Su historial de encargos se conserva en Activity.', action: 'Eliminar', danger: true }))) return
                if (await attempt(api.delete(`/agents/${a.id}`), 'Agente eliminado')) navigate('/agents')
              }}
            >
              Eliminar
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}

function Toolbox({ a, patch }: { a: AgentDetail; patch: (body: object, done?: string) => Promise<unknown> }) {
  const tools = useApi<Tool[]>('/tools')
  return (
    <div className="stack" style={{ gap: 'var(--gap)' }}>
      <Panel title="Hasta dónde puede llegar">
        <p className="soft" style={{ marginBottom: 14, maxWidth: '70ch' }}>
          Nunca podrá usar una herramienta por encima de este nivel, aunque esté marcada abajo. Lo que se permite, se pregunta o se bloquea en cada nivel se decide en Settings, Permisos.
        </p>
        <Segmented label="Nivel máximo" value={String(a.max_level)} onChange={(v) => patch({ max_level: Number(v) }, 'Nivel actualizado')} options={LEVELS.map((name, i) => ({ value: String(i), label: `${i}. ${name}` }))} />
      </Panel>
      <Load of={tools}>
        {(items) =>
          LEVELS.map((name, level) => {
            const group = items.filter((t) => t.level === level)
            return (
              group.length > 0 && (
                <Panel key={name} title={`Nivel ${level}, ${name.toLowerCase()}`} extra={level > a.max_level ? <Status tone="caution">Por encima de su límite</Status> : undefined}>
                  <div className="tool-grid" style={{ opacity: level > a.max_level ? 0.55 : 1 }}>
                    {group.map((t) => {
                      const on = a.tools.includes(t.name)
                      return (
                        <label key={t.name} className="tool">
                          <Switch checked={on} label={t.title} onChange={(add) => patch({ tools: add ? [...a.tools, t.name] : a.tools.filter((x) => x !== t.name) })} />
                          <span className="grow">
                            <b>{t.title}</b>
                            <span className="small soft clip-2">{t.description}</span>
                            <span className="small dim">{!t.available ? 'Integración desactivada en Settings' : t.mode === 'auto' ? 'Se usa sin preguntar' : t.mode === 'ask' ? 'Pregunta siempre' : `${MODE.deny}: no se puede usar`}</span>
                          </span>
                        </label>
                      )
                    })}
                  </div>
                </Panel>
              )
            )
          })
        }
      </Load>
    </div>
  )
}

/* ── Crear y encargar ──────────────────────────────────────────────── */
function CreateAgent({ onClose }: { onClose: () => void }) {
  const [form, setForm] = useState({ name: '', role: '', description: '', instructions: '', max_level: '1' })
  const [tools, setTools] = useState<string[]>(['knowledge_search', 'files_read', 'files_list', 'document_create'])
  const { data: available } = useApi<Tool[]>('/tools')
  const { data: agents } = useAgents()
  const navigate = useNavigate()
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value })
  const offered = useMemo(() => (available ?? []).filter((t) => t.level <= Number(form.max_level) && !['delegate', 'mission_start'].includes(t.name)), [available, form.max_level])
  const create = async () => {
    const made = await attempt(api.post<Agent>('/agents', { ...form, max_level: Number(form.max_level), tools: tools.filter((t) => offered.some((o) => o.name === t)) }), 'Agente creado')
    if (made) {
      await refresh('/agents', '/overview')
      navigate(`/agents/${made.id}`)
    }
  }
  return (
    <Layer
      title="Crear un agente"
      width={680}
      onClose={onClose}
      onSubmit={create}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" disabled={!form.name.trim() || form.instructions.trim().length < 20}>
            Crear
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Partir de" hint="Copia sus instrucciones y herramientas para adaptarlas.">
          <Select
            value=""
            onChange={(id) => {
              const base = agents?.find((a) => a.id === id)
              if (!base) return
              setForm({ ...form, role: base.role, description: base.description, instructions: base.instructions, max_level: String(base.max_level) })
              setTools(base.tools)
            }}
            options={[{ value: '', label: 'Empezar de cero' }, ...(agents ?? []).filter((a) => a.id !== 'jarvis').map((a) => ({ value: a.id, label: a.name }))]}
          />
        </Field>
        <div className="two">
          <Field label="Nombre">
            <Input required value={form.name} onChange={set('name')} maxLength={40} placeholder="Traductora" />
          </Field>
          <Field label="Función">
            <Input value={form.role} onChange={set('role')} maxLength={80} placeholder="Traducción y estilo" />
          </Field>
        </div>
        <Field label="Cuándo contar con él" hint="JARVIS lo lee para decidir a quién encarga cada paso.">
          <Input value={form.description} onChange={set('description')} maxLength={400} placeholder="Traduce textos entre español e inglés cuidando el tono." />
        </Field>
        <Field label="Instrucciones" hint="Qué hace, cómo trabaja, qué entrega y qué no debe hacer.">
          <Area required rows={6} value={form.instructions} onChange={set('instructions')} />
        </Field>
        <Field label="Hasta dónde puede llegar">
          <Select value={form.max_level} onChange={(max_level) => setForm({ ...form, max_level })} options={LEVELS.map((name, i) => ({ value: String(i), label: `Nivel ${i}: ${name.toLowerCase()}` }))} />
        </Field>
        <Field group label={`Herramientas (${tools.filter((t) => offered.some((o) => o.name === t)).length})`}>
          <div className="row wrap" style={{ gap: 6 }}>
            {offered.map((t) => (
              <button key={t.name} type="button" className="chip" aria-pressed={tools.includes(t.name)} title={t.description} onClick={() => setTools((x) => (x.includes(t.name) ? x.filter((y) => y !== t.name) : [...x, t.name]))}>
                <Wrench /> {t.title}
              </button>
            ))}
          </div>
        </Field>
      </div>
    </Layer>
  )
}

export function Assign({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const [task, setTask] = useState('')
  const [deliverable, setDeliverable] = useState('')
  const [project, setProject] = useState('')
  const [audit, setAudit] = useState(true)
  const { data: projects } = useApi<Project[]>('/projects')
  const navigate = useNavigate()
  return (
    <Layer
      title={`Encargar a ${agent.name}`}
      onClose={onClose}
      onSubmit={async () => {
        const run = await attempt(api.post<Run>(`/agents/${agent.id}/assign`, { task, deliverable, audit, project_id: project || null }))
        if (run) navigate(`/activity/${run.id}`)
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" icon={Send} disabled={task.trim().length < 5}>
            Encargar
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Qué tiene que hacer">
          <Area autoFocus required rows={5} value={task} onChange={(e) => setTask(e.target.value)} />
        </Field>
        <Field label="Qué tiene que entregar" hint="Si das el nombre de un archivo, se comprobará que existe.">
          <Input value={deliverable} onChange={(e) => setDeliverable(e.target.value)} placeholder="Una tabla comparativa en comparativa.md" />
        </Field>
        {!!projects?.length && (
          <Field label="Proyecto">
            <Select value={project} onChange={setProject} options={[{ value: '', label: 'Ninguno' }, ...projects.map((p) => ({ value: p.id, label: p.name }))]} />
          </Field>
        )}
        {agent.id !== 'auditor' && (
          <label className="row">
            <Switch checked={audit} onChange={setAudit} label="Revisar el resultado" />
            Que el Auditor revise el resultado
          </label>
        )}
      </div>
    </Layer>
  )
}

