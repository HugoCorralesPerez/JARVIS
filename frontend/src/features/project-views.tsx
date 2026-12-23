import { ChevronLeft, ChevronRight, Lock, Plus } from 'lucide-react'
import { motion } from 'motion/react'
import { type DragEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useApi } from '../lib/data'
import { addDays, date, daysBetween, decimal, due, isoDay, plural, toDate } from '../lib/format'
import { PRIORITY, TASK_STATUS } from '../lib/labels'
import type { ProjectDetail, Task, TaskStatus, Timeline } from '../lib/types'
import { AgentFace, Button, cx, Empty, IconButton, Load, Note, Panel, SearchBox, Select, Status } from '../ui'
import { Bars, ChartPanel, Columns } from '../ui/charts'
import { useAgentNames } from './chat'
import { NewTask, patchTask, Tick } from './task'

interface ViewProps {
  project: ProjectDetail
  onOpen: (task: string) => void
}
const closed = (t: Task) => t.status === 'done' || t.status === 'cancelled'
const top = (p: ProjectDetail) => p.tasks.filter((t) => !t.parent_id)

/* ── Kanban ────────────────────────────────────────────────────────── */
const COLUMNS: TaskStatus[] = ['backlog', 'todo', 'in_progress', 'review', 'blocked', 'done']

/** Posición entre dos vecinas: se guarda solo la tarea movida, sin renumerar el resto. */
export function placed(list: { position: number }[], index: number): number {
  const before = list[index - 1]?.position
  const after = list[index]?.position
  if (before != null && after != null) return (before + after) / 2
  return before != null ? before + 1024 : after != null ? after - 1024 : 1024
}

export function Board({ project, onOpen }: ViewProps) {
  const [dragging, setDragging] = useState<string | null>(null)
  const [target, setTarget] = useState<{ status: TaskStatus; index: number } | null>(null)
  const [adding, setAdding] = useState<TaskStatus | null>(null)
  const columns = useMemo(() => {
    const tasks = top(project).sort((a, b) => a.position - b.position)
    return COLUMNS.map((status) => ({ status, items: tasks.filter((t) => t.status === status) }))
  }, [project])

  const over = (e: DragEvent<HTMLElement>, status: TaskStatus) => {
    e.preventDefault()
    const cards = [...e.currentTarget.querySelectorAll<HTMLElement>('[data-task]')].filter((c) => c.dataset.task !== dragging)
    const index = cards.findIndex((c) => {
      const box = c.getBoundingClientRect()
      return e.clientY < box.top + box.height / 2
    })
    const next = { status, index: index < 0 ? cards.length : index }
    if (target?.status !== next.status || target.index !== next.index) setTarget(next)
  }
  const drop = () => {
    const task = project.tasks.find((t) => t.id === dragging)
    if (task && target) {
      const rest = columns.find((c) => c.status === target.status)!.items.filter((t) => t.id !== task.id)
      const position = placed(rest, target.index)
      if (task.status !== target.status || position !== task.position) void patchTask(task, { status: target.status, position })
    }
    setDragging(null)
    setTarget(null)
  }

  return (
    <>
      <div className="board" onDragEnd={() => (setDragging(null), setTarget(null))}>
        {columns.map(({ status, items }) => {
          const visible = items.filter((t) => t.id !== dragging)
          return (
            <section key={status} className={cx('lane', target?.status === status && 'over')} onDragOver={(e) => over(e, status)} onDrop={drop} aria-label={TASK_STATUS[status].name}>
              <header className="row">
                <i className={cx('dot', TASK_STATUS[status].tone)} />
                <h3 className="grow">{TASK_STATUS[status].name}</h3>
                <span className="small dim num">{items.length || ''}</span>
                <IconButton size="s" icon={Plus} label={`Añadir en ${TASK_STATUS[status].name}`} onClick={() => setAdding(status)} />
              </header>
              <div className="lane-body">
                {items.map((t) => (
                  <motion.div key={t.id} layout="position" layoutId={t.id} transition={{ type: 'spring', stiffness: 520, damping: 40 }}>
                    {target?.status === status && visible[target.index]?.id === t.id && <i className="drop-mark" />}
                    <Card task={t} project={project} dragging={dragging === t.id} onOpen={() => onOpen(t.id)} onGrab={() => setDragging(t.id)} />
                  </motion.div>
                ))}
                {target?.status === status && target.index >= visible.length && <i className="drop-mark" />}
              </div>
            </section>
          )
        })}
      </div>
      {adding && <NewTask project={project} status={adding} onClose={() => setAdding(null)} />}
    </>
  )
}

function Card({ task: t, project, dragging, onOpen, onGrab }: { task: Task; project: ProjectDetail; dragging: boolean; onOpen: () => void; onGrab: () => void }) {
  const children = project.tasks.filter((c) => c.parent_id === t.id)
  const waits = t.waiting_for.length > 0 && !closed(t)
  return (
    <button
      type="button"
      draggable
      data-task={t.id}
      className={cx('card', dragging && 'dragging', t.status === 'done' && 'finished')}
      onClick={onOpen}
      onDragStart={(e) => {
        e.dataTransfer.effectAllowed = 'move'
        e.dataTransfer.setData('text/plain', t.title)
        onGrab()
      }}
    >
      <span className="card-title">{t.title}</span>
      <span className="row small wrap" style={{ gap: '4px 10px' }}>
        {t.agent_id && <AgentFace id={t.agent_id} size="s" />}
        {(t.priority === 'high' || t.priority === 'critical') && !closed(t) && <span className="prio">{PRIORITY[t.priority].name}</span>}
        {children.length > 0 && (
          <span className="dim num">
            {children.filter((c) => c.status === 'done').length}/{children.length}
          </span>
        )}
        {waits && (
          <span className="row dim" style={{ gap: 4 }} title={`Espera a: ${t.waiting_for.join(', ')}`}>
            <Lock size={13} /> Espera
          </span>
        )}
        {t.due_date && !closed(t) && <span className={cx('push', t.overdue ? 'late' : 'dim')}>{due(t.due_date)}</span>}
      </span>
    </button>
  )
}

/* ── Lista ─────────────────────────────────────────────────────────── */
type Order = 'board' | 'due' | 'priority'
export function Listing({ project, onOpen }: ViewProps) {
  const [text, setText] = useState('')
  const [order, setOrder] = useState<Order>('board')
  const [owner, setOwner] = useState('*')
  const [all, setAll] = useState(false)
  const names = useAgentNames()
  const owners = [...new Set(project.tasks.map((t) => t.agent_id ?? ''))]
  const visible = top(project)
    .filter((t) => (all || !closed(t)) && (owner === '*' || (t.agent_id ?? '') === owner) && t.title.toLowerCase().includes(text.toLowerCase()))
    .sort((a, b) =>
      order === 'due'
        ? (a.due_date ?? '9').localeCompare(b.due_date ?? '9')
        : order === 'priority'
          ? PRIORITY[b.priority].rank - PRIORITY[a.priority].rank
          : a.position - b.position,
    )
  const line = (t: Task, child = false) => (
    <tr key={t.id} className={cx(t.status === 'done' && 'finished')} onClick={() => onOpen(t.id)}>
      <td style={{ width: 40, paddingLeft: child ? 36 : undefined }}>
        <Tick task={t} />
      </td>
      <td>
        <button type="button" className={cx(t.status === 'done' && 'struck')} style={{ textAlign: 'left', fontWeight: child ? 400 : 560 }}>
          {t.title}
        </button>
        {t.waiting_for.length > 0 && !closed(t) && <span className="small dim"> Espera a {t.waiting_for.join(', ')}</span>}
      </td>
      <td>{!child && <Status tone={TASK_STATUS[t.status].tone}>{TASK_STATUS[t.status].name}</Status>}</td>
      <td className="soft">{!child && (t.agent_id ? names[t.agent_id] : 'Yo')}</td>
      <td className="soft">{!child && PRIORITY[t.priority].name}</td>
      <td className={cx('date', t.overdue ? 'late' : 'soft')}>{t.due_date && date(t.due_date)}</td>
      <td className="right soft">{t.estimate_hours ? `${decimal(t.estimate_hours)} h` : ''}</td>
    </tr>
  )
  return (
    <Panel>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <SearchBox value={text} onChange={setText} label="Filtrar tareas" className="s" />
        <Select className="s auto" aria-label="Responsable" value={owner} onChange={setOwner} options={[{ value: '*', label: 'Todo el equipo' }, ...owners.map((o) => ({ value: o, label: o ? (names[o] ?? o) : 'Yo' }))]} />
        <Select className="s auto" aria-label="Orden" value={order} onChange={(v) => setOrder(v as Order)} options={[{ value: 'board', label: 'Orden del tablero' }, { value: 'due', label: 'Por vencimiento' }, { value: 'priority', label: 'Por prioridad' }]} />
        <button type="button" className="chip" aria-pressed={all} onClick={() => setAll(!all)}>
          Incluir terminadas
        </button>
      </div>
      {visible.length ? (
        <div className="scroll-x">
          <table className="table rows">
            <thead>
              <tr>
                <th />
                <th>Tarea</th>
                <th>Estado</th>
                <th>Responsable</th>
                <th>Prioridad</th>
                <th>Vence</th>
                <th className="right">Horas</th>
              </tr>
            </thead>
            <tbody>{visible.flatMap((t) => [line(t), ...project.tasks.filter((c) => c.parent_id === t.id && (all || !closed(c))).map((c) => line(c, true))])}</tbody>
          </table>
        </div>
      ) : (
        <Empty title={project.tasks.length ? 'Nada que mostrar con estos filtros' : 'Este proyecto aún no tiene tareas'} />
      )}
    </Panel>
  )
}

/* ── Calendario ────────────────────────────────────────────────────── */
const monthName = new Intl.DateTimeFormat('es-ES', { month: 'long', year: 'numeric' })
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
const weekdays = ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom']

/** Semanas completas (de lunes a domingo) que cubren un mes. */
export function monthGrid(month: string): string[] {
  const first = `${month}-01`
  const lead = (toDate(first).getDay() + 6) % 7
  const start = addDays(first, -lead)
  const [y, m] = month.split('-').map(Number)
  const days = new Date(y!, m!, 0).getDate()
  return Array.from({ length: Math.ceil((lead + days) / 7) * 7 }, (_, i) => addDays(start, i))
}
const shift = (month: string, by: number) => {
  const [y, m] = month.split('-').map(Number)
  return isoDay(new Date(y!, m! - 1 + by, 1)).slice(0, 7)
}

export function Calendar({ project, onOpen }: ViewProps) {
  const today = isoDay(new Date())
  const [month, setMonth] = useState(today.slice(0, 7))
  const [grabbed, setGrabbed] = useState<string | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const [adding, setAdding] = useState<string | null>(null)
  const tasks = project.tasks.filter((t) => t.due_date && t.status !== 'cancelled')
  const undated = top(project).filter((t) => !t.due_date && !closed(t))
  const drop = (day: string) => {
    const task = project.tasks.find((t) => t.id === grabbed)
    if (task && task.due_date !== day) void patchTask(task, { due_date: day })
    setGrabbed(null)
    setOver(null)
  }
  const chip = (t: Task) => (
    <button key={t.id} type="button" draggable className={cx('cal-task', t.status === 'done' && 'finished', t.overdue && 'overdue')} title={t.title} onClick={() => onOpen(t.id)} onDragStart={() => setGrabbed(t.id)} onDragEnd={() => (setGrabbed(null), setOver(null))}>
      {t.title}
    </button>
  )
  return (
    <Panel
      title={capital(monthName.format(toDate(`${month}-01`)))}
      extra={
        <>
          <Button size="s" variant="ghost" onClick={() => setMonth(today.slice(0, 7))}>
            Hoy
          </Button>
          <IconButton size="s" icon={ChevronLeft} label="Mes anterior" onClick={() => setMonth(shift(month, -1))} />
          <IconButton size="s" icon={ChevronRight} label="Mes siguiente" onClick={() => setMonth(shift(month, 1))} />
        </>
      }
    >
      <div className="cal">
        {weekdays.map((d) => (
          <span key={d} className="cal-head small dim">
            {d}
          </span>
        ))}
        {monthGrid(month).map((day) => {
          const list = tasks.filter((t) => t.due_date === day)
          return (
            <div
              key={day}
              className={cx('cal-day', day.slice(0, 7) !== month && 'other', day === today && 'today', over === day && 'over', !list.length && 'none')}
              onDragOver={(e) => (e.preventDefault(), setOver(day))}
              onDrop={() => drop(day)}
            >
              <header>
                <time dateTime={day} className="num small" aria-label={date(day)}>
                  {Number(day.slice(8))}
                </time>
                {day === project.due_date && <span className="small cal-due">Entrega</span>}
                <button type="button" aria-label={`Añadir tarea el ${date(day)}`} onClick={() => setAdding(day)}>
                  <Plus size={14} />
                </button>
              </header>
              {list.map(chip)}
            </div>
          )
        })}
      </div>
      {undated.length > 0 && (
        <div style={{ marginTop: 18 }}>
          <p className="sub" style={{ marginBottom: 8 }}>
            Sin fecha
          </p>
          <div className="row wrap" style={{ gap: 6 }}>
            {undated.map(chip)}
          </div>
          <p className="small dim" style={{ marginTop: 8 }}>
            Arrástralas a un día para ponerles vencimiento.
          </p>
        </div>
      )}
      {adding && <NewTask project={project} due={adding} onClose={() => setAdding(null)} />}
    </Panel>
  )
}

/* ── Cronograma ────────────────────────────────────────────────────── */
const ROW = 42
const NAMES = 230
export function Schedule({ project, onOpen }: ViewProps) {
  const timeline = useApi<Timeline>(`/projects/${project.id}/timeline`)
  return (
    <Panel title="Cronograma">
      <Load of={timeline} rows={6} height={34}>
        {(t) =>
          t.tasks.length ? (
            <Gantt timeline={t} onOpen={onOpen} />
          ) : (
            <Empty title="Sin tareas que ordenar">
              <p>Añade tareas con horas y dependencias, y aquí verás cuándo se puede hacer cada una y cuáles marcan la fecha final.</p>
            </Empty>
          )
        }
      </Load>
    </Panel>
  )
}

function Gantt({ timeline: t, onOpen }: { timeline: Timeline; onOpen: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(900)
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([e]) => setWidth(e!.contentRect.width))
    observer.observe(box.current!)
    return () => observer.disconnect()
  }, [])
  const names = useAgentNames()
  const today = isoDay(new Date())
  const last = [t.end, t.due_date ?? '', today].sort().at(-1)!
  const days = daysBetween(t.start, last) + 2
  const names_w = width < 640 ? 130 : NAMES
  const cell = Math.max(width < 640 ? 22 : 16, (width - names_w) / days)
  const x = (day: string) => daysBetween(t.start, day) * cell
  const order = [...t.tasks].sort((a, b) => a.start.localeCompare(b.start) || a.finish.localeCompare(b.finish))
  const row = Object.fromEntries(order.map((task, i) => [task.id, i]))
  const all = Array.from({ length: days }, (_, i) => addDays(t.start, i))
  const step = cell >= 24 ? 1 : 7
  return (
    <div ref={box}>
      <div className="row wrap small soft" style={{ gap: '6px 18px', marginBottom: 14 }}>
        <span className="legend">
          <span>
            <i className="g-critical" /> Marca la fecha final
          </span>
          <span>
            <i className="g-free" /> Tiene margen
          </span>
        </span>
        <span className="push">
          Terminaría el <b>{date(t.end)}</b>
          {t.due_date && (t.late ? <span className="late">, después de la entrega ({date(t.due_date)})</span> : `, antes de la entrega (${date(t.due_date)})`)}
        </span>
      </div>
      <div className={cx('gantt scroll-x', days * cell + names_w > width + 2 && 'scrolls')}>
        <div className="gantt-names" style={{ width: names_w }}>
          <div style={{ height: 44 }} />
          {order.map((task) => (
            <button key={task.id} type="button" style={{ height: ROW }} className={cx('clip', task.status === 'done' && 'struck')} onClick={() => onOpen(task.id)}>
              {task.title}
            </button>
          ))}
        </div>
        <div style={{ position: 'relative', width: days * cell, flex: 'none' }}>
          <div className="gantt-scale">
            {all.map((day, i) => {
              const d = toDate(day)
              const monthStart = i === 0 || d.getDate() === 1
              return (
                <span key={day} style={{ left: i * cell, width: cell }}>
                  {monthStart && <b>{d.toLocaleDateString('es-ES', { month: 'short' })}</b>}
                  {(step === 1 || d.getDay() === 1) && <em className={cx(day === today && 'now')}>{d.getDate()}</em>}
                </span>
              )
            })}
          </div>
          <svg width={days * cell} height={order.length * ROW} style={{ display: 'block' }} aria-hidden>
            {all.map((day, i) => [0, 6].includes(toDate(day).getDay()) && <rect key={day} className="weekend" x={i * cell} y={0} width={cell} height={order.length * ROW} />)}
            {order.flatMap((task) =>
              task.depends_on
                .filter((d) => d in row)
                .map((d) => {
                  const from = order[row[d]!]!
                  const x1 = x(from.finish) + cell - 3
                  const y1 = row[d]! * ROW + ROW / 2
                  const x2 = x(task.start) + 3
                  const y2 = row[task.id]! * ROW + ROW / 2
                  const bend = Math.max(9, Math.min(26, (x2 - x1) / 2))
                  return <path key={`${d}-${task.id}`} className={cx('dep', task.critical && from.critical && 'on')} d={`M${x1},${y1}C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`} />
                }),
            )}
          </svg>
          {order.map((task, i) => {
            const width = x(task.finish) - x(task.start) + cell
            return (
              <button
                key={task.id}
                type="button"
                className={cx('gantt-bar', task.critical && 'critical', task.status)}
                style={{ left: x(task.start) + 2, width: width - 4, top: 44 + i * ROW + 9 }}
                title={`${task.title}: del ${date(task.start)} al ${date(task.finish)}${task.slack ? `, con ${plural(task.slack, 'día', 'días')} de margen` : ''}`}
                aria-label={`${task.title}, del ${date(task.start)} al ${date(task.finish)}`}
                onClick={() => onOpen(task.id)}
              >
                {width > 86 && <span className="clip">{task.agent_id ? names[task.agent_id] : 'Yo'}</span>}
              </button>
            )
          })}
          <i className="gantt-now" style={{ left: x(today) + cell / 2, height: order.length * ROW }} title="Hoy" />
          {t.due_date && <i className={cx('gantt-due', t.late && 'late')} style={{ left: x(t.due_date) + cell, height: order.length * ROW }} title={`Entrega: ${date(t.due_date)}`} />}
        </div>
      </div>
    </div>
  )
}

/* ── Progreso ──────────────────────────────────────────────────────── */
const PARTS: [string, (t: Task) => boolean, string][] = [
  ['Hechas', (t) => t.status === 'done', 'var(--good)'],
  ['En curso', (t) => t.status === 'in_progress' || t.status === 'review', 'var(--s1)'],
  ['Bloqueadas', (t) => t.status === 'blocked', 'var(--bad)'],
  ['Pendientes', (t) => t.status === 'todo' || t.status === 'backlog', 'rgb(255 255 255 / 0.22)'],
]
export function Progress({ project: p, onOpen }: ViewProps) {
  const names = useAgentNames()
  const tasks = top(p).filter((t) => t.status !== 'cancelled')
  const { health } = p
  const hours = new Map<string, number>()
  for (const t of tasks.filter((t) => !closed(t))) hours.set(t.agent_id ?? '', (hours.get(t.agent_id ?? '') ?? 0) + (t.estimate_hours ?? 1))
  const today = isoDay(new Date())
  const finished = Array.from({ length: 14 }, (_, i) => addDays(today, i - 13)).map((day) => ({
    label: String(toDate(day).getDate()),
    full: date(day),
    values: { done: tasks.filter((t) => t.completed_at && isoDay(toDate(t.completed_at)) === day).length },
  }))
  if (!tasks.length) return <Empty title="Aún no hay nada que medir">Cuando el proyecto tenga tareas, aquí verás el avance, los riesgos y lo siguiente que se puede empezar.</Empty>
  return (
    <div className="columns">
      <div className="stack" style={{ gap: 'var(--gap)' }}>
        <Panel title="Avance">
          <p className="display" style={{ fontSize: 72 }}>
            {health.summary.progress} %
          </p>
          <div className="parts" role="img" aria-label={PARTS.map(([name, is]) => `${name}: ${tasks.filter(is).length}`).join(', ')}>
            {PARTS.map(([name, is, color]) => {
              const n = tasks.filter(is).length
              return n > 0 && <i key={name} style={{ flexGrow: n, background: color }} />
            })}
          </div>
          <div className="legend" style={{ marginTop: 14 }}>
            {PARTS.map(([name, is, color]) => (
              <span key={name}>
                <i style={{ background: color }} />
                {name} <b className="num">{tasks.filter(is).length}</b>
              </span>
            ))}
          </div>
        </Panel>
        {tasks.some((t) => t.completed_at) && (
          <ChartPanel title="Tareas terminadas en 14 días" first="Día" rows={finished} series={[{ key: 'done', name: 'Terminadas', color: 'var(--s2)' }]}>
            <Columns label="Tareas terminadas por día" rows={finished} series={[{ key: 'done', name: 'Terminadas', color: 'var(--s2)' }]} height={150} />
          </ChartPanel>
        )}
        {p.objectives.length > 0 && (
          <Panel title="Objetivos">
            <ul className="prose">
              {p.objectives.map((o) => (
                <li key={o}>{o}</li>
              ))}
            </ul>
          </Panel>
        )}
      </div>
      <div className="stack" style={{ gap: 'var(--gap)' }}>
        <Panel title="Riesgos">
          {health.problems.length ? (
            <Note tone={health.state === 'retrasado' ? 'bad' : 'caution'}>
              <ul className="stack" style={{ gap: 6 }}>
                {health.problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            </Note>
          ) : (
            <p className="soft">Nada vencido ni bloqueado.{health.forecast && ` Al ritmo estimado terminaría el ${date(health.forecast)}.`}</p>
          )}
        </Panel>
        <Panel title="Se puede empezar ya">
          {health.next.length ? (
            <div className="list bleed">
              {health.next.map((n) => (
                <button key={n.id} type="button" className="line" onClick={() => onOpen(n.id)}>
                  {n.agent_id ? <AgentFace id={n.agent_id} size="s" /> : <i className="dot" />}
                  <span className="grow">{n.title}</span>
                  <span className="small dim">{PRIORITY[n.priority].name}</span>
                </button>
              ))}
            </div>
          ) : (
            <p className="soft">{tasks.every(closed) ? 'Todo está terminado.' : 'Lo que queda espera a otra tarea o ya está en marcha.'}</p>
          )}
        </Panel>
        {hours.size > 0 && (
          <Panel title="Horas pendientes por responsable">
            <Bars unit="h" rows={[...hours].sort((a, b) => b[1] - a[1]).map(([id, value]) => ({ label: id ? (names[id] ?? id) : 'Yo', value }))} />
          </Panel>
        )}
      </div>
    </div>
  )
}
