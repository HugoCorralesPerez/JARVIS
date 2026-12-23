import { ArrowLeft, CalendarDays, Ellipsis, FileText, FolderOpen, GanttChart, Kanban, List, Pencil, Plus, Sparkles, Trash2, TrendingUp, Upload } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { ago, bytes, date, due, duration, plural } from '../lib/format'
import { PRIORITY, PROJECT_STATUS } from '../lib/labels'
import { attempt, toast } from '../lib/store'
import type { Artifact, Doc, JarvisEvent, Priority, Project, ProjectDetail, ProjectPlan, ProjectStatus } from '../lib/types'
import { AgentFace, Area, Button, confirm, cx, Dot, Empty, Field, IconButton, Input, Item, Layer, Load, Meter, PageHead, Panel, Popover, Segmented, Select, Status, useNow } from '../ui'
import { Markdown } from '../ui/markdown'
import { ArtifactLine } from './artifact'
import { Board, Calendar, Listing, Progress, Schedule } from './project-views'
import { NewTask, TaskDrawer } from './task'

const priorities = (Object.keys(PRIORITY) as Priority[]).map((value) => ({ value, label: PRIORITY[value].name }))

/** En qué punto está todo, en una frase. */
function standing(items: Project[] | undefined, archived: boolean) {
  if (!items) return undefined
  if (archived) return plural(items.length, 'proyecto archivado', 'proyectos archivados')
  const overdue = items.reduce((sum, p) => sum + p.summary.overdue, 0)
  const open = items.reduce((sum, p) => sum + p.summary.total - p.summary.done, 0)
  if (!items.length) return 'Todavía no hay ninguno.'
  return `${plural(open, 'tarea abierta', 'tareas abiertas')} en ${plural(items.length, 'proyecto', 'proyectos')}${overdue ? `, ${plural(overdue, 'vencida', 'vencidas')}` : ''}.`
}

/* ── Lista ─────────────────────────────────────────────────────────── */
export function Projects() {
  const [params, setParams] = useSearchParams()
  const [archived, setArchived] = useState(false)
  const projects = useApi<Project[]>(archived ? '/projects?archived=true' : '/projects', { keep: true })
  const creating = params.get('new')
  const open = (kind: 'idea' | 'blank' | null) => setParams(kind ? { new: kind } : {}, { replace: true })
  return (
    <div className="stage">
      <PageHead title="Projects" about={standing(projects.data, archived)}>
        <Button icon={Plus} onClick={() => open('blank')}>
          En blanco
        </Button>
        <Button variant="primary" icon={Sparkles} onClick={() => open('idea')}>
          Desde una idea
        </Button>
      </PageHead>
      <Load of={projects} height={150}>
        {(items) =>
          items.length ? (
            <div className="project-grid">
              {items.map((p) => (
                <ProjectCard key={p.id} p={p} />
              ))}
            </div>
          ) : (
            <Empty title={archived ? 'No hay proyectos archivados' : 'Convierte una idea en un plan'} big>
              {!archived && <p>Describe lo que quieres conseguir en una frase. JARVIS propone tareas, orden, horas y responsables, y tú lo ajustas antes de crearlo.</p>}
            </Empty>
          )
        }
      </Load>
      <button type="button" className="link small" style={{ marginTop: 24 }} onClick={() => setArchived(!archived)}>
        {archived ? 'Ver los proyectos activos' : 'Ver los archivados'}
      </button>
      {creating === 'blank' && <EditProject onClose={() => open(null)} />}
      {creating && creating !== 'blank' && <FromIdea onClose={() => open(null)} />}
    </div>
  )
}

function ProjectCard({ p }: { p: Project }) {
  const late = p.due_date && p.status !== 'completed' && p.due_date < new Date().toISOString().slice(0, 10)
  return (
    <article className="panel lift project-card">
      <header className="row">
        <Status tone={PROJECT_STATUS[p.status].tone}>{PROJECT_STATUS[p.status].name}</Status>
        {p.priority !== 'medium' && <span className="small dim">Prioridad {PRIORITY[p.priority].name.toLowerCase()}</span>}
        <span className="push row" style={{ gap: 0 }}>
          {p.agents.slice(0, 4).map((a) => (
            <AgentFace key={a} id={a} size="s" />
          ))}
        </span>
      </header>
      <h2>
        <Link to={`/projects/${p.id}`} className="cover">
          {p.name}
        </Link>
      </h2>
      <p className="soft clip-2">{p.description}</p>
      <div className="stack" style={{ gap: 8, marginTop: 'auto' }}>
        <div className="row small">
          <span className="grow soft">
            {p.summary.total ? `${p.summary.done} de ${plural(p.summary.total, 'tarea', 'tareas')}` : 'Sin tareas'}
            {p.summary.overdue > 0 && <span className="late">, {plural(p.summary.overdue, 'vencida', 'vencidas')}</span>}
          </span>
          {p.due_date && <span className={late ? 'late' : 'dim'}>{late ? 'venció' : 'entrega'} {due(p.due_date)}</span>}
        </div>
        <Meter value={p.summary.progress} label="Progreso" />
      </div>
    </article>
  )
}

/* ── Crear y editar ────────────────────────────────────────────────── */
function EditProject({ project, onClose }: { project?: ProjectDetail; onClose: () => void }) {
  const [form, setForm] = useState({
    name: project?.name ?? '',
    description: project?.description ?? '',
    objectives: project?.objectives.join('\n') ?? '',
    priority: project?.priority ?? ('medium' as Priority),
    status: project?.status ?? ('active' as ProjectStatus),
    start_date: project?.start_date ?? '',
    due_date: project?.due_date ?? '',
  })
  const navigate = useNavigate()
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value })
  const save = async () => {
    const body = { ...form, objectives: form.objectives.split('\n').map((o) => o.trim()).filter(Boolean), start_date: form.start_date || null, due_date: form.due_date || null }
    const saved = await attempt(project ? api.patch<Project>(`/projects/${project.id}`, body) : api.post<Project>('/projects', body), project ? 'Proyecto actualizado' : 'Proyecto creado')
    if (!saved) return
    await refresh('/projects', '/overview')
    if (project) onClose()
    else navigate(`/projects/${saved.id}`)
  }
  return (
    <Layer
      title={project ? 'Editar proyecto' : 'Proyecto en blanco'}
      width={620}
      onClose={onClose}
      onSubmit={save}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" disabled={!form.name.trim()}>
            {project ? 'Guardar' : 'Crear'}
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Nombre">
          <Input autoFocus required maxLength={120} value={form.name} onChange={set('name')} />
        </Field>
        <Field label="Descripción">
          <Area value={form.description} onChange={set('description')} rows={3} />
        </Field>
        <Field label="Objetivos" hint="Uno por línea. Mejor si se puede comprobar que se han cumplido.">
          <Area value={form.objectives} onChange={set('objectives')} rows={3} />
        </Field>
        <div className="two">
          <Field label="Inicio">
            <Input type="date" value={form.start_date} onChange={set('start_date')} />
          </Field>
          <Field label="Entrega">
            <Input type="date" min={form.start_date || undefined} value={form.due_date} onChange={set('due_date')} />
          </Field>
          <Field label="Prioridad">
            <Select value={form.priority} onChange={(v) => setForm({ ...form, priority: v as Priority })} options={priorities} />
          </Field>
          {project && (
            <Field label="Estado">
              <Select value={form.status} onChange={(v) => setForm({ ...form, status: v as ProjectStatus })} options={Object.entries(PROJECT_STATUS).map(([value, s]) => ({ value, label: s.name }))} />
            </Field>
          )}
        </div>
      </div>
    </Layer>
  )
}

function Elapsed({ children }: { children: ReactNode }) {
  const started = useRef(Date.now())
  const now = useNow(1000)
  return (
    <p className="doing" role="status">
      {children} {duration(Math.max(1, Math.round((now - started.current) / 1000)))}
    </p>
  )
}

function FromIdea({ onClose }: { onClose: () => void }) {
  const [idea, setIdea] = useState('')
  const [plan, setPlan] = useState<ProjectPlan | null>(null)
  const [until, setUntil] = useState('')
  const [thinking, setThinking] = useState(false)
  const { data: agents } = useAgents()
  const navigate = useNavigate()
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => void (alive.current = false)
  }, [])

  const propose = async () => {
    setThinking(true)
    const proposal = await attempt(api.post<ProjectPlan>('/projects/propose', { instruction: idea }))
    if (!alive.current) return
    setThinking(false)
    if (proposal) setPlan(proposal)
  }
  const create = async () => {
    const made = await attempt(api.post<Project>('/projects/from-plan', { plan, due_date: until || null }), 'Proyecto creado')
    if (!made) return
    await refresh('/projects', '/overview')
    navigate(`/projects/${made.id}`)
  }
  const edit = (i: number, change: Partial<ProjectPlan['tasks'][number]>) => setPlan((p) => p && { ...p, tasks: p.tasks.map((t, n) => (n === i ? { ...t, ...change } : t)) })
  /** Al quitar una tarea, las que dependían de ella dejan de hacerlo y el resto se renumera. */
  const drop = (i: number) =>
    setPlan(
      (p) => p && { ...p, tasks: p.tasks.filter((_, n) => n !== i).map((t) => ({ ...t, depends_on: t.depends_on.filter((d) => d !== i + 1).map((d) => (d > i + 1 ? d - 1 : d)) })) },
    )

  return (
    <Layer
      title={plan ? 'Revisa el plan' : '¿Qué quieres conseguir?'}
      width={plan ? 820 : 600}
      onClose={onClose}
      onSubmit={plan ? create : propose}
      foot={
        plan ? (
          <>
            <Button variant="ghost" onClick={() => setPlan(null)}>
              Volver a la idea
            </Button>
            <Button variant="primary" type="submit" disabled={plan.tasks.length < 2}>
              Crear proyecto con {plural(plan.tasks.length, 'tarea', 'tareas')}
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose}>
              Cancelar
            </Button>
            <Button variant="primary" type="submit" icon={Sparkles} busy={thinking} disabled={idea.trim().length < 8}>
              Proponer un plan
            </Button>
          </>
        )
      }
    >
      {plan ? (
        <div className="stack" style={{ gap: 18 }}>
          <div className="two">
            <Field label="Nombre">
              <Input value={plan.name} onChange={(e) => setPlan({ ...plan, name: e.target.value })} />
            </Field>
            <Field label="Fecha de entrega" hint="Las tareas se reparten hacia atrás desde aquí.">
              <Input type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
            </Field>
          </div>
          <Field label="Descripción">
            <Area rows={2} value={plan.description} onChange={(e) => setPlan({ ...plan, description: e.target.value })} />
          </Field>
          <Field label="Objetivos">
            <Area rows={2} value={plan.objectives.join('\n')} onChange={(e) => setPlan({ ...plan, objectives: e.target.value.split('\n') })} />
          </Field>
          <div>
            <p className="sub" style={{ marginBottom: 8 }}>
              Tareas
            </p>
            <ol className="draft-tasks">
              {plan.tasks.map((t, i) => (
                <li key={i}>
                  <span className="num dim">{i + 1}</span>
                  <div className="grow stack" style={{ gap: 7 }}>
                    <Input className="s" value={t.title} aria-label={`Título de la tarea ${i + 1}`} onChange={(e) => edit(i, { title: e.target.value })} />
                    <p className="small soft">
                      {[t.description.replace(/\.$/, ''), t.depends_on.length > 0 && `Después de ${t.depends_on.join(' y ')}`, t.subtasks.length > 0 && `Con ${plural(t.subtasks.length, 'subtarea', 'subtareas')}`].filter(Boolean).join('. ')}.
                    </p>
                  </div>
                  <Select className="s" style={{ width: 150 }} aria-label="Responsable" value={t.agent} onChange={(agent) => edit(i, { agent })} options={[{ value: '', label: 'Yo' }, ...(agents ?? []).filter((a) => a.id !== 'jarvis').map((a) => ({ value: a.id, label: a.name }))]} />
                  <span className="small dim num" style={{ width: 44, textAlign: 'right' }}>
                    {t.estimate_hours} h
                  </span>
                  <IconButton size="s" icon={Trash2} label="Quitar tarea" onClick={() => drop(i)} />
                </li>
              ))}
            </ol>
          </div>
        </div>
      ) : (
        <div className="stack">
          <Area
            autoFocus
            rows={5}
            aria-label="Idea"
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="Quiero abrir una tienda en línea para vender mi cerámica antes de marzo. Tengo 40 piezas y dos tardes por semana."
          />
          {thinking ? <Elapsed>El modelo está preparando el plan.</Elapsed> : <p className="small dim">Cuantos más datos des (plazos, medios, límites), más ajustado será el plan. No se crea nada hasta que lo revises.</p>}
        </div>
      )}
    </Layer>
  )
}

/* ── Proyecto ──────────────────────────────────────────────────────── */
const VIEWS = [
  { value: 'board', label: 'Kanban', icon: Kanban },
  { value: 'list', label: 'Lista', icon: List },
  { value: 'calendar', label: 'Calendario', icon: CalendarDays },
  { value: 'timeline', label: 'Cronograma', icon: GanttChart },
  { value: 'progress', label: 'Progreso', icon: TrendingUp },
  { value: 'files', label: 'Archivos', icon: FolderOpen },
  { value: 'docs', label: 'Documentación', icon: FileText },
] as const
type View = (typeof VIEWS)[number]['value']

export function ProjectPage() {
  const { id = '' } = useParams()
  const project = useApi<ProjectDetail>(`/projects/${id}`)
  const [params, setParams] = useSearchParams()
  const [editing, setEditing] = useState(false)
  const [adding, setAdding] = useState(false)
  const navigate = useNavigate()
  const view = (VIEWS.find((v) => v.value === params.get('view'))?.value ?? 'board') as View
  const change = (next: Record<string, string | null>) =>
    setParams((p) => {
      for (const [k, v] of Object.entries(next)) v === null ? p.delete(k) : p.set(k, v)
      return p
    }, { replace: true })
  const p = project.data
  if (!p)
    return (
      <div className="stage">
        <Load of={project} height={120}>
          {() => null}
        </Load>
      </div>
    )
  const openTask = (task: string) => change({ task })
  const late = p.health.state === 'retrasado'
  const patch = (body: object, done?: string) => attempt(api.patch(`/projects/${id}`, body).then(() => refresh('/projects', '/overview')), done)
  const remove = async () => {
    const sure = await confirm({
      title: `¿Eliminar «${p.name}»?`,
      body: `Se borran ${plural(p.tasks.length, 'tarea', 'tareas')} y su historial. Los archivos generados se conservan en su carpeta. Si solo quieres apartarlo, archívalo.`,
      action: 'Eliminar',
      danger: true,
    })
    if (sure && (await attempt(api.delete(`/projects/${id}`), 'Proyecto eliminado'))) navigate('/projects')
  }
  return (
    <div className="stage">
      <PageHead
        back={
          <Link to="/projects" className="crumb">
            <ArrowLeft size={15} /> Projects
          </Link>
        }
        title={p.name}
        about={p.description}
      />
      <div className="row wrap" style={{ gap: '10px 18px', marginBottom: 20 }}>
        <Status tone={PROJECT_STATUS[p.status].tone}>{PROJECT_STATUS[p.status].name}</Status>
        {p.status === 'active' && p.health.summary.total > 0 && (
          <span className="row small" style={{ gap: 7 }}>
            <Dot tone={late ? 'bad' : p.health.state === 'atención' ? 'caution' : 'good'} />
            {late ? (p.health.summary.overdue ? plural(p.health.summary.overdue, 'tarea vencida', 'tareas vencidas') : 'No llega a la fecha') : p.health.state === 'atención' ? 'Necesita atención' : 'En plazo'}
          </span>
        )}
        {p.due_date && <span className="small soft">Entrega {date(p.due_date)}</span>}
        <span className="small soft">{p.health.summary.progress} % terminado</span>
        <div className="row push">
          <Button icon={Plus} variant="primary" onClick={() => setAdding(true)}>
            Tarea
          </Button>
          <Popover trigger={(t) => <IconButton icon={Ellipsis} label="Más acciones" {...t} />}>
            {(close) => (
              <>
                <Item icon={Pencil} onClick={() => (setEditing(true), close())}>
                  Editar proyecto
                </Item>
                <Item
                  icon={FileText}
                  onClick={async () => {
                    close()
                    const made = await attempt(api.post<Artifact>(`/projects/${id}/report`))
                    if (made) toast('Informe creado en Archivos', 'success', { link: `/projects/${id}?view=files` })
                  }}
                >
                  Generar informe
                </Item>
                <Item icon={FolderOpen} onClick={() => (void patch({ status: p.status === 'archived' ? 'active' : 'archived' }, p.status === 'archived' ? 'Proyecto recuperado' : 'Proyecto archivado'), close())}>
                  {p.status === 'archived' ? 'Recuperar' : 'Archivar'}
                </Item>
                <Item icon={Trash2} danger onClick={() => (close(), remove())}>
                  Eliminar
                </Item>
              </>
            )}
          </Popover>
        </div>
      </div>
      <div style={{ marginBottom: 20 }}>
        <Segmented tabs label="Vista del proyecto" value={view} onChange={(v) => change({ view: v === 'board' ? null : v })} options={VIEWS} />
      </div>
      {view === 'board' && <Board project={p} onOpen={openTask} />}
      {view === 'list' && <Listing project={p} onOpen={openTask} />}
      {view === 'calendar' && <Calendar project={p} onOpen={openTask} />}
      {view === 'timeline' && <Schedule project={p} onOpen={openTask} />}
      {view === 'progress' && <Progress project={p} onOpen={openTask} />}
      {view === 'files' && <Files project={p} />}
      {view === 'docs' && <Notes project={p} patch={patch} />}
      {editing && <EditProject project={p} onClose={() => setEditing(false)} />}
      {adding && <NewTask project={p} onClose={() => setAdding(false)} />}
      {params.get('task') && <TaskDrawer key={params.get('task')} id={params.get('task')!} project={p} onOpen={openTask} onClose={() => change({ task: null })} />}
    </div>
  )
}

function Files({ project: p }: { project: ProjectDetail }) {
  const artifacts = useApi<Artifact[]>(`/artifacts?project_id=${p.id}`)
  const documents = useApi<{ items: Doc[] }>('/documents')
  const chooser = useRef<HTMLInputElement>(null)
  const upload = async (files: FileList | null) => {
    if (!files?.length) return
    const form = new FormData()
    for (const f of files) form.append('files', f)
    form.append('project_id', p.id)
    form.append('folder', p.name.replaceAll('/', '-'))
    const result = await attempt(api.post<{ documents: Doc[]; rejected: { filename: string; message: string }[] }>('/documents', form))
    for (const r of result?.rejected ?? []) toast(`${r.filename}: ${r.message}`, 'error')
    if (result?.documents.length) toast(`${plural(result.documents.length, 'documento añadido', 'documentos añadidos')}`)
  }
  return (
    <div className="columns">
      <Panel title="Resultados creados por el equipo">
        <Load of={artifacts}>
          {(items) =>
            items.length ? (
              <div className="list bleed">
                {items.map((a) => (
                  <ArtifactLine key={a.id} artifact={a} />
                ))}
              </div>
            ) : (
              <Empty title="Todavía no hay resultados">
                <p>Los informes, tablas, gráficos y programas que generen los agentes para este proyecto aparecerán aquí.</p>
              </Empty>
            )
          }
        </Load>
        <p className="small dim" style={{ marginTop: 14, wordBreak: 'break-all' }}>
          Carpeta: {p.folder}
        </p>
      </Panel>
      <Panel
        title="Documentos de consulta"
        extra={
          <Button size="s" icon={Upload} onClick={() => chooser.current?.click()}>
            Añadir
          </Button>
        }
      >
        <input ref={chooser} type="file" multiple hidden onChange={(e) => upload(e.target.files)} />
        <Load of={documents}>
          {({ items }) => {
            const mine = items.filter((d) => d.project_id === p.id)
            return mine.length ? (
              <div className="list bleed">
                {mine.map((d) => (
                  <Link key={d.id} to={`/knowledge?document=${d.id}`} className="line">
                    <FileText size={18} />
                    <span className="grow clip">{d.title}</span>
                    <span className="small dim">{bytes(d.size)}</span>
                  </Link>
                ))}
              </div>
            ) : (
              <p className="soft">Los agentes que trabajen en el proyecto podrán leer y citar lo que añadas aquí.</p>
            )
          }}
        </Load>
      </Panel>
    </div>
  )
}

function Notes({ project: p, patch }: { project: ProjectDetail; patch: (body: object, done?: string) => Promise<unknown> }) {
  const history = useApi<JarvisEvent[]>(`/projects/${p.id}/history`)
  const now = useNow()
  return (
    <div className="columns">
      <div className="stack" style={{ gap: 'var(--gap)' }}>
        <Editable title="Documentación" empty="Decisiones, contexto, enlaces: lo que el equipo debe saber. Admite Markdown." value={p.documentation} onSave={(documentation) => patch({ documentation }, 'Documentación guardada')} />
        <Editable title="Resultados" empty="Qué se ha conseguido, con sus cifras." value={p.results} onSave={(results) => patch({ results }, 'Resultados guardados')} />
      </div>
      <Panel title="Historial">
        <Load of={history}>
          {(items) => (
            <ul className="feed">
              {items.map((e) => (
                <li key={e.id} style={{ alignItems: 'baseline' }}>
                  <span className="grow">{e.message}</span>
                  <time className="small dim" style={{ whiteSpace: 'nowrap' }}>
                    {ago(e.ts, now)}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </Load>
      </Panel>
    </div>
  )
}

export function Editable({ title, value, empty, onSave }: { title: string; value: string; empty: string; onSave: (v: string) => Promise<unknown> }) {
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <Panel title={title} extra={draft === null && <IconButton size="s" icon={Pencil} label={`Editar ${title.toLowerCase()}`} onClick={() => setDraft(value)} />}>
      {draft === null ? (
        value ? (
          <Markdown text={value} />
        ) : (
          <p className="soft">{empty}</p>
        )
      ) : (
        <div className="stack">
          <Area autoFocus rows={10} className={cx('mono')} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={title} />
          <div className="row">
            <Button size="s" variant="primary" onClick={async () => (await onSave(draft)) && setDraft(null)}>
              Guardar
            </Button>
            <Button size="s" variant="ghost" onClick={() => setDraft(null)}>
              Cancelar
            </Button>
          </div>
        </div>
      )}
    </Panel>
  )
}

