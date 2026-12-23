import { Link2, Lock, Play, Plus, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { client, refresh, useAgents, useApi } from '../lib/data'
import { dateTime } from '../lib/format'
import { OPEN_RUNS, PRIORITY, RUN_STATUS, TASK_STATUS } from '../lib/labels'
import { attempt, toast } from '../lib/store'
import type { Priority, ProjectDetail, Run, Task, TaskStatus } from '../lib/types'
import { Area, Button, confirm, cx, Draft, Field, IconButton, Input, Layer, Note, Panel, Select, Status } from '../ui'
import { Editable } from './projects'

export const statuses = (Object.keys(TASK_STATUS) as TaskStatus[]).map((value) => ({ value, label: TASK_STATUS[value].name }))
export const priorities = (Object.keys(PRIORITY) as Priority[]).map((value) => ({ value, label: PRIORITY[value].name }))

/** Cambia una tarea y lo enseña al momento; si el servidor lo rechaza, vuelve a como estaba. */
export async function patchTask(task: Task, change: Partial<Task>, done?: string) {
  const key = [`/projects/${task.project_id}`]
  const before = client.getQueryData<ProjectDetail>(key)
  client.setQueryData<ProjectDetail>(key, (old) => old && { ...old, tasks: old.tasks.map((t) => (t.id === task.id ? { ...t, ...change } : t)) })
  const saved = await attempt(api.patch<Task>(`/tasks/${task.id}`, change), done)
  if (!saved) client.setQueryData(key, before)
  await refresh('/projects', '/overview')
  return saved
}

/** Quién puede encargarse: tú o cualquier agente activo que no sea quien coordina ni quien audita. */
export function useOwners(current?: string | null) {
  const { data: agents } = useAgents()
  return [
    { value: '', label: 'Yo' },
    ...(agents ?? []).filter((a) => a.id === current || (a.enabled && a.id !== 'jarvis')).map((a) => ({ value: a.id, label: a.name })),
  ]
}

export function Tick({ task, onChange }: { task: Task; onChange?: () => void }) {
  const done = task.status === 'done'
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={done}
      aria-label={done ? `Reabrir ${task.title}` : `Marcar como hecha: ${task.title}`}
      className={cx('tick', done && 'on')}
      onClick={async (e) => {
        e.stopPropagation()
        await patchTask(task, { status: done ? 'todo' : 'done' })
        onChange?.()
      }}
    />
  )
}

export function NewTask({ project, status = 'todo', due, onClose }: { project: ProjectDetail; status?: TaskStatus; due?: string; onClose: () => void }) {
  const [form, setForm] = useState({ title: '', description: '', status, priority: 'medium' as Priority, agent_id: '', due_date: due ?? '', estimate_hours: '' })
  const [after, setAfter] = useState('')
  const owners = useOwners()
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value })
  return (
    <Layer
      title="Nueva tarea"
      width={580}
      onClose={onClose}
      onSubmit={async () => {
        const made = await attempt(
          api.post(`/projects/${project.id}/tasks`, {
            ...form,
            agent_id: form.agent_id || null,
            due_date: form.due_date || null,
            estimate_hours: Number(form.estimate_hours) || null,
            depends_on: after ? [after] : [],
          }),
          'Tarea creada',
        )
        if (!made) return
        await refresh('/projects', '/overview')
        onClose()
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" disabled={!form.title.trim()}>
            Crear tarea
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Qué hay que hacer">
          <Input autoFocus required maxLength={200} value={form.title} onChange={set('title')} />
        </Field>
        <Field label="Detalles" hint="Cómo se sabe que está terminada. Si la hace un agente, es lo que leerá.">
          <Area rows={3} value={form.description} onChange={set('description')} />
        </Field>
        <div className="two">
          <Field label="Responsable">
            <Select value={form.agent_id} onChange={(agent_id) => setForm({ ...form, agent_id })} options={owners} />
          </Field>
          <Field label="Prioridad">
            <Select value={form.priority} onChange={(v) => setForm({ ...form, priority: v as Priority })} options={priorities} />
          </Field>
          <Field label="Vence">
            <Input type="date" value={form.due_date} onChange={set('due_date')} />
          </Field>
          <Field label="Horas estimadas">
            <Input type="number" min={0.5} step={0.5} value={form.estimate_hours} onChange={set('estimate_hours')} />
          </Field>
        </div>
        {project.tasks.length > 0 && (
          <Field label="Empieza después de">
            <Select value={after} onChange={setAfter} options={[{ value: '', label: 'Nada, se puede empezar ya' }, ...project.tasks.filter((t) => !t.parent_id && t.status !== 'done').map((t) => ({ value: t.id, label: t.title }))]} />
          </Field>
        )}
      </div>
    </Layer>
  )
}

export function TaskDrawer({ id, project, onOpen, onClose }: { id: string; project: ProjectDetail; onOpen: (id: string) => void; onClose: () => void }) {
  const task = project.tasks.find((t) => t.id === id)
  if (!task)
    return (
      <Layer kind="drawer" title="Tarea" onClose={onClose}>
        <Note tone="caution">Esta tarea ya no existe en el proyecto.</Note>
      </Layer>
    )
  return <TaskForm task={task} project={project} onOpen={onOpen} onClose={onClose} />
}

function TaskForm({ task, project, onOpen, onClose }: { task: Task; project: ProjectDetail; onOpen: (id: string) => void; onClose: () => void }) {
  const owners = useOwners(task.agent_id)
  const patch = (change: Partial<Task>) => patchTask(task, change)
  const parent = project.tasks.find((t) => t.id === task.parent_id)
  const others = project.tasks.filter((t) => t.id !== task.id && !t.parent_id && !task.depends_on.includes(t.id))
  const remove = async () => {
    if (!(await confirm({ title: '¿Eliminar esta tarea?', body: 'También se eliminan sus subtareas. Lo que dependía de ella podrá empezar.', action: 'Eliminar', danger: true }))) return
    if (!(await attempt(api.delete(`/tasks/${task.id}`), 'Tarea eliminada'))) return
    onClose()
    await refresh('/projects', '/overview')
  }
  return (
    <Layer
      kind="drawer"
      width={620}
      title={<Draft value={task.title} aria-label="Título" className="title-draft" onSave={(title) => title.trim() && patch({ title: title.trim() })} />}
      head={<IconButton icon={Trash2} label="Eliminar tarea" onClick={remove} />}
      onClose={onClose}
    >
      <div className="stack" style={{ gap: 22 }}>
        {parent && (
          <button type="button" className="link small" onClick={() => onOpen(parent.id)}>
            Parte de {parent.title}
          </button>
        )}
        {task.waiting_for.length > 0 && task.status !== 'done' && (
          <Note tone="info">
            Espera a que termine {task.waiting_for.join(' y ')}.
          </Note>
        )}
        <div className="two">
          <Field label="Estado">
            <Select value={task.status} onChange={(v) => patch({ status: v as TaskStatus })} options={statuses} />
          </Field>
          <Field label="Responsable">
            <Select value={task.agent_id ?? ''} onChange={(v) => patch({ agent_id: v || null })} options={owners} />
          </Field>
          <Field label="Prioridad">
            <Select value={task.priority} onChange={(v) => patch({ priority: v as Priority })} options={priorities} />
          </Field>
          <Field label="Horas estimadas">
            <Draft type="number" min={0.5} step={0.5} value={task.estimate_hours?.toString() ?? ''} onSave={(v) => patch({ estimate_hours: Number(v) || null })} />
          </Field>
          <Field label="Empieza">
            <Input type="date" value={task.start_date ?? ''} onChange={(e) => patch({ start_date: e.target.value || null })} />
          </Field>
          <Field label="Vence">
            <Input type="date" value={task.due_date ?? ''} onChange={(e) => patch({ due_date: e.target.value || null })} />
          </Field>
        </div>
        <Field label="Detalles">
          <Draft multiline value={task.description} onSave={(description) => patch({ description })} placeholder="Qué hay que hacer y cómo se sabe que está terminado" />
        </Field>
        {!task.parent_id && <Subtasks task={task} project={project} onOpen={onOpen} />}
        {!task.parent_id && (
          <Field group label="Empieza después de">
            <div className="stack" style={{ gap: 8 }}>
              {task.depends_on.map((dep) => {
                const other = project.tasks.find((t) => t.id === dep)
                return (
                  <div key={dep} className="row">
                    <Link2 size={15} className="dim" />
                    <button type="button" className="grow clip" style={{ textAlign: 'left' }} onClick={() => onOpen(dep)}>
                      {other?.title}
                    </button>
                    {other && <Status tone={TASK_STATUS[other.status].tone}>{TASK_STATUS[other.status].name}</Status>}
                    <IconButton size="s" icon={X} label="Quitar dependencia" onClick={() => patch({ depends_on: task.depends_on.filter((d) => d !== dep) })} />
                  </div>
                )
              })}
              {others.length > 0 && <Select className="s" aria-label="Añadir dependencia" value="" onChange={(v) => v && patch({ depends_on: [...task.depends_on, v] })} options={[{ value: '', label: 'Añadir una tarea previa' }, ...others.map((t) => ({ value: t.id, label: t.title }))]} />}
            </div>
          </Field>
        )}
        <Delegate key={task.agent_id} task={task} />
        <Editable title="Resultado" value={task.result} empty="Cuando un agente termine, su entrega aparecerá aquí. También puedes escribirlo tú." onSave={(result) => patch({ result })} />
        <p className="small dim">
          Creada {dateTime(task.created_at)}
          {task.completed_at && `. Terminada ${dateTime(task.completed_at)}`}
        </p>
      </div>
    </Layer>
  )
}

function Subtasks({ task, project, onOpen }: { task: Task; project: ProjectDetail; onOpen: (id: string) => void }) {
  const [title, setTitle] = useState('')
  const children = project.tasks.filter((t) => t.parent_id === task.id)
  const add = async () => {
    if (!title.trim()) return
    if (!(await attempt(api.post(`/projects/${project.id}/tasks`, { title: title.trim(), parent_id: task.id })))) return
    setTitle('')
    await refresh('/projects')
  }
  return (
    <Field group label={children.length ? `Subtareas (${children.filter((c) => c.status === 'done').length} de ${children.length})` : 'Subtareas'}>
      <ul className="stack" style={{ gap: 6 }}>
        {children.map((c) => (
          <li key={c.id} className="row">
            <Tick task={c} />
            <button type="button" className={cx('grow clip', c.status === 'done' && 'struck')} style={{ textAlign: 'left' }} onClick={() => onOpen(c.id)}>
              {c.title}
            </button>
          </li>
        ))}
      </ul>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault()
          void add()
        }}
      >
        <Input className="s grow" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Añadir subtarea" aria-label="Añadir subtarea" />
        <IconButton size="s" icon={Plus} label="Añadir" disabled={!title.trim()} onClick={add} />
      </form>
    </Field>
  )
}

/** Encargar la tarea a un agente: trabaja con el contexto del proyecto y deja aquí lo que entregue. */
function Delegate({ task }: { task: Task }) {
  const owners = useOwners(task.agent_id).slice(1)
  const [agent, setAgent] = useState(task.agent_id ?? 'strategist')
  const [notes, setNotes] = useState('')
  const { data: run } = useApi<Run>(task.last_run_id ? `/runs/${task.last_run_id}` : null)
  const working = !!run && [...OPEN_RUNS, 'paused'].includes(run.status)
  const name = owners.find((o) => o.value === agent)?.label ?? ''
  if (!working && (task.status === 'done' || task.status === 'cancelled') && !run) return null
  return (
    <Panel title="Encargar a un agente">
      <div className="stack">
        {run && (
          <Link to={`/activity/${run.id}`} className="row">
            <Status tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].name}</Status>
            <span className="grow small soft">{working ? 'Está trabajando en ella' : 'Último encargo'}</span>
            <span className="link small">Ver el trabajo</span>
          </Link>
        )}
        {!working && task.waiting_for.length > 0 && (
          <p className="row small soft">
            <Lock size={15} /> Podrás encargarla cuando termine lo que tiene delante.
          </p>
        )}
        {!working && !task.waiting_for.length && task.status !== 'done' && task.status !== 'cancelled' && (
          <>
            <div className="two">
              <Field label="Agente">
                <Select value={agent} onChange={setAgent} options={owners} />
              </Field>
              <Field label="Indicaciones">
                <Input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Opcional" />
              </Field>
            </div>
            <Button
              variant="primary"
              icon={Play}
              onClick={async () => {
                const started = await attempt(api.post<Run>(`/tasks/${task.id}/run`, { agent_id: agent, notes }))
                if (!started) return
                toast(`${name} ha empezado`, 'success', { link: `/activity/${started.id}` })
                await refresh('/projects', '/runs', '/overview')
              }}
            >
              Que lo haga {name}
            </Button>
          </>
        )}
      </div>
    </Panel>
  )
}
