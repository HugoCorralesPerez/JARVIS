import { ArrowDownToLine, Check, Ellipsis, Eraser, RotateCcw, Trash2, TriangleAlert, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, query } from '../lib/api'
import { refresh, useApi, useSettings } from '../lib/data'
import { ago, date, dateTime, isoDay, plural } from '../lib/format'
import { MEMORY_TYPE } from '../lib/labels'
import { attempt, toast } from '../lib/store'
import type { Memory, MemoryType, Project } from '../lib/types'
import { Area, Button, confirm, cx, Draft, Empty, Field, IconButton, Input, Item, Layer, Load, Note, Panel, Popover, SearchBox, Segmented, Select, useDebounced } from '../ui'

const TYPES = Object.entries(MEMORY_TYPE).map(([value, t]) => ({ value, label: t.name }))
const changed = () => refresh('/memories', '/overview')
const restore = (id: number) => attempt(api.post(`/memories/${id}/restore`).then(changed), 'Recuperado: vuelve a tenerlo en cuenta')

const STATE: Partial<Record<Memory['status'], string>> = { superseded: 'Sustituido', expired: 'Caducado', proposed: 'Sin confirmar', conflict: 'En conflicto' }

type Filter = 'all' | MemoryType | 'old'
export function MemoryView({ onAdd }: { onAdd: () => void }) {
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState<Filter>('all')
  const [text, setText] = useState('')
  const search = useDebounced(text.trim(), 280)
  const { data: settings } = useSettings()
  const memories = useApi<{ items: Memory[]; stats: { by_type: Record<string, number>; attention: number; stale: number } }>('/memories')
  const found = useApi<Memory[]>(search.length > 1 ? query('/memories/search', { q: search, limit: 40 }) : null, { keep: true })
  const [forgetting, setForgetting] = useState(false)
  const open = params.get('memory')
  const show = (id: number | null) =>
    setParams((p) => {
      id === null ? p.delete('memory') : p.set('memory', String(id))
      return p
    }, { replace: true })
  return (
    <div className="stack" style={{ gap: 20 }}>
      {settings && !settings.memory.enabled && (
        <Note tone="caution">
          La memoria está desactivada: JARVIS no consulta estos recuerdos ni aprende otros nuevos.{' '}
          <Link className="link" to="/settings?section=memory">
            Cambiarlo en Settings
          </Link>
        </Note>
      )}
      <Load of={memories}>
        {({ items, stats }) => {
          const pending = items.filter((m) => m.status === 'proposed' || m.status === 'conflict')
          const total = Object.values(stats.by_type).reduce((a, b) => a + b, 0)
          const pool = search.length > 1 ? (found.data ?? []) : items
          const visible = pool.filter((m) => (filter === 'old' ? m.stale || m.status === 'superseded' || m.status === 'expired' : m.status === 'active' && (filter === 'all' || m.type === filter)))
          if (!items.length)
            return (
              <Empty title="Todavía no recuerda nada de ti" big>
                <p>Aprende de lo que le cuentas al conversar: preferencias, decisiones y datos estables. También puedes escribirlos tú.</p>
                <Button variant="primary" onClick={onAdd}>
                  Añadir el primero
                </Button>
              </Empty>
            )
          return (
            <>
              {pending.length > 0 && (
                <section className="stack" aria-label="Recuerdos que necesitan tu respuesta">
                  {pending.map((m) => (m.status === 'conflict' ? <Conflict key={m.id} memory={m} rival={items.find((x) => x.id === m.conflict_with)} /> : <Proposal key={m.id} memory={m} />))}
                </section>
              )}
              <div className="row wrap">
                <SearchBox value={text} onChange={setText} label="Buscar en la memoria" />
                <Segmented
                  size="s"
                  label="Tipo de recuerdo"
                  value={filter}
                  onChange={setFilter}
                  options={[
                    { value: 'all', label: 'Todos', count: total },
                    ...Object.entries(MEMORY_TYPE).map(([value, t]) => ({ value: value as Filter, label: t.many, count: stats.by_type[value] })),
                    { value: 'old', label: 'Antiguos', count: stats.stale },
                  ]}
                />
                <Popover width={250} trigger={(p) => <IconButton icon={Ellipsis} label="Más opciones" {...p} />}>
                  {(close) => (
                    <>
                      <a className="item" href="/api/memories/export" download="recuerdos-jarvis.json" onClick={close}>
                        <ArrowDownToLine />
                        <span className="grow">Exportar todo</span>
                      </a>
                      <Item icon={Eraser} danger onClick={() => (close(), setForgetting(true))}>
                        Olvidar en bloque
                      </Item>
                    </>
                  )}
                </Popover>
              </div>
              {visible.length ? (
                <Panel className="tight">
                  <div className="list">
                    {visible.map((m) => (
                      <Line key={m.id} memory={m} onOpen={() => show(m.id)} />
                    ))}
                  </div>
                </Panel>
              ) : (
                <Empty title={search ? 'No recuerda nada de eso' : filter === 'old' ? 'Nada caducado ni en duda' : 'Ningún recuerdo de este tipo'}>
                  {filter === 'old' && <p>Aquí aparecerá lo que lleve meses sin usarse, lo que hayas sustituido y lo que tuviera fecha de fin.</p>}
                </Empty>
              )}
            </>
          )
        }}
      </Load>
      {open && <MemoryDrawer key={open} id={open} onClose={() => show(null)} />}
      {forgetting && <ForgetAll onClose={() => setForgetting(false)} />}
    </div>
  )
}

function Line({ memory: m, onOpen }: { memory: Memory; onOpen: () => void }) {
  return (
    <div className="line memory-line">
      <button type="button" className="grow" onClick={onOpen}>
        <span className={cx(m.status !== 'active' && 'struck')}>{m.content}</span>
        <span className="small dim">
          {[MEMORY_TYPE[m.type].name, m.project_name, STATE[m.status], m.valid_until && m.status === 'active' && `hasta el ${date(m.valid_until)}`, `actualizado ${ago(m.updated_at)}`].filter(Boolean).join(', ')}
        </span>
      </button>
      {!!m.stale && m.status === 'active' && (
        <Button size="s" icon={Check} title="Hace meses que no se usa. Confírmalo si sigue siendo cierto." onClick={() => attempt(api.post(`/memories/${m.id}/confirm`).then(changed), 'Confirmado')}>
          Sigue siendo cierto
        </Button>
      )}
      <IconButton size="s" icon={Trash2} label="Olvidar" onClick={() => forget(m)} />
    </div>
  )
}

async function forget(m: Memory) {
  if (!(await confirm({ title: '¿Olvidar esto para siempre?', body: `«${m.content}»`, action: 'Olvidar', danger: true }))) return false
  return !!(await attempt(api.delete(`/memories/${m.id}`).then(changed), 'Olvidado'))
}

/* ── Lo que necesita respuesta ─────────────────────────────────────── */
function Proposal({ memory: m }: { memory: Memory }) {
  return (
    <article className="approval">
      <h3>¿Quieres que recuerde esto?</h3>
      <p>{m.content}</p>
      <p className="small soft">
        {m.sensitivity === 'personal' ? 'Es información personal y no se usará hasta que la confirmes.' : 'No sale de algo que hayas dicho tú, así que no se usará hasta que lo confirmes.'}
        {m.source_excerpt && m.source_excerpt !== m.content && ` Viene de: «${m.source_excerpt}»`}
      </p>
      <footer className="row">
        <Button variant="warm" icon={Check} onClick={() => attempt(api.post(`/memories/${m.id}/confirm`).then(changed), 'Guardado')}>
          Recordar
        </Button>
        <Button variant="ghost" icon={X} onClick={() => attempt(api.delete(`/memories/${m.id}`).then(changed), 'Descartado')}>
          Descartar
        </Button>
      </footer>
    </article>
  )
}

function Conflict({ memory: m, rival }: { memory: Memory; rival?: Memory }) {
  const resolve = (keep: 'new' | 'old' | 'both', done: string) => attempt(api.post(`/memories/${m.id}/resolve`, { keep }).then(changed), done)
  return (
    <article className="approval">
      <h3>Dos recuerdos se contradicen</h3>
      <div className="two">
        <div className="version">
          <p className="small soft">Lo que sabía{rival && `, desde el ${date(rival.created_at)}`}</p>
          <p>{rival?.content ?? 'Ya no existe'}</p>
          <Button onClick={() => resolve('old', 'Se queda lo que sabía')}>Sigue valiendo</Button>
        </div>
        <div className="version">
          <p className="small soft">Lo nuevo, {ago(m.created_at)}</p>
          <p>{m.content}</p>
          <Button variant="warm" onClick={() => resolve('new', 'Actualizado')}>
            Vale lo nuevo
          </Button>
        </div>
      </div>
      <footer className="row">
        <Button variant="ghost" onClick={() => resolve('both', 'Se guardan los dos')}>
          Los dos son ciertos
        </Button>
      </footer>
    </article>
  )
}

/* ── Detalle: de dónde sale y qué le ha pasado ─────────────────────── */
interface MemoryDetail extends Memory {
  source: { type: string; excerpt: string; conversation?: { conversation_id: string; title: string; content: string; created_at: string } | null; run?: { id: string; title: string } | null }
  history: { action: string; detail: string; created_at: string }[]
  previous: { id: number; content: string; updated_at: string }[]
}

function MemoryDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const memory = useApi<MemoryDetail>(`/memories/${id}`)
  const { data: projects } = useApi<Project[]>('/projects')
  const edit = (body: object) => attempt(api.patch(`/memories/${id}`, body).then(changed), 'Guardado')
  return (
    <Layer
      kind="drawer"
      width={560}
      title="Recuerdo"
      onClose={onClose}
      head={
        memory.data && (
          <IconButton
            icon={Trash2}
            label="Olvidar"
            onClick={async () => {
              if (await forget(memory.data)) onClose()
            }}
          />
        )
      }
    >
      <Load of={memory}>
        {(m) => (
          <div className="stack" style={{ gap: 20 }}>
            {m.status !== 'active' && (
              <Note tone="caution">
                {STATE[m.status]}: JARVIS no lo usa en sus respuestas.
                {(m.status === 'superseded' || m.status === 'expired') && (
                  <Button size="s" icon={RotateCcw} style={{ marginTop: 10 }} onClick={() => restore(m.id)}>
                    Sigue siendo cierto
                  </Button>
                )}
              </Note>
            )}
            <Field label="Lo que recuerda">
              <Draft multiline value={m.content} maxLength={600} onSave={(content) => edit({ content })} />
            </Field>
            <div className="two">
              <Field label="Tipo">
                <Select value={m.type} onChange={(type) => edit({ type })} options={TYPES} />
              </Field>
              <Field label="Proyecto">
                <Select value={m.project_id ?? ''} onChange={(project_id) => edit({ project_id: project_id || null })} options={[{ value: '', label: 'Ninguno' }, ...(projects ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
              </Field>
              <Field label="Importancia, de 1 a 10" hint="Lo más importante aparece antes en sus respuestas.">
                <Draft type="number" min={1} max={10} value={String(m.importance)} onSave={(v) => edit({ importance: Number(v) })} />
              </Field>
              <Field label="Válido hasta" hint="Después deja de usarse.">
                <Input type="date" min={isoDay(new Date())} value={m.valid_until ?? ''} onChange={(e) => edit({ valid_until: e.target.value || null })} />
              </Field>
            </div>
            <section>
              <p className="sub">De dónde sale</p>
              <div className="soft">
                {m.source.conversation ? (
                  <>
                    <p>
                      Lo dijiste en{' '}
                      <Link className="link" to={`/chat/${m.source.conversation.conversation_id}`}>
                        {m.source.conversation.title || 'una conversación'}
                      </Link>
                      , {dateTime(m.source.conversation.created_at)}:
                    </p>
                    <blockquote className="quote">{m.source.conversation.content}</blockquote>
                  </>
                ) : m.source.run ? (
                  <p>
                    Lo anotó un agente en{' '}
                    <Link className="link" to={`/activity/${m.source.run.id}`}>
                      {m.source.run.title}
                    </Link>
                    .
                  </p>
                ) : m.source_type === 'user' ? (
                  <p>Lo escribiste tú, {dateTime(m.created_at)}.</p>
                ) : (
                  <p>
                    La conversación o la misión de la que salió ya no existe. Lo que decía: «{m.source.excerpt}»
                  </p>
                )}
              </div>
            </section>
            {m.previous.length > 0 && (
              <section>
                <p className="sub">Lo que sustituyó</p>
                <ul className="stack soft" style={{ gap: 6 }}>
                  {m.previous.map((p) => (
                    <li key={p.id} className="row">
                      <span className="grow">
                        <span className="struck">{p.content}</span> <span className="small dim">{date(p.updated_at)}</span>
                      </span>
                      <Button size="s" icon={RotateCcw} title="Los dos son ciertos: recupera también este recuerdo" onClick={() => restore(p.id)}>
                        Sigue siendo cierto
                      </Button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <section>
              <p className="sub">Historial</p>
              <ul className="stack small" style={{ gap: 6 }}>
                {m.history.map((h, i) => (
                  <li key={i} className="row" style={{ alignItems: 'baseline' }}>
                    <span className="grow soft">
                      {h.action.charAt(0).toUpperCase() + h.action.slice(1)}
                      {h.detail && `: ${h.detail}`}
                    </span>
                    <span className="dim">{dateTime(h.created_at)}</span>
                  </li>
                ))}
              </ul>
              <p className="small dim" style={{ marginTop: 8 }}>
                {m.access_count ? `Usado ${plural(m.access_count, 'vez', 'veces')}, la última ${ago(m.last_accessed_at)}.` : 'Todavía no se ha usado en ninguna respuesta.'}
              </p>
            </section>
          </div>
        )}
      </Load>
    </Layer>
  )
}

/* ── Añadir y olvidar ──────────────────────────────────────────────── */
export function NewMemory({ onClose }: { onClose: () => void }) {
  const [form, setForm] = useState({ content: '', type: 'preference', project_id: '', valid_until: '' })
  const { data: projects } = useApi<Project[]>('/projects')
  const save = async () => {
    const result = await attempt(api.post<{ action: string; reason?: string }>('/memories', { ...form, project_id: form.project_id || null, valid_until: form.valid_until || null }))
    if (!result) return
    if (result.action === 'rejected') return toast('No se ha guardado', 'warning', { detail: result.reason })
    toast({ created: 'Lo recordaré', reinforced: 'Ya lo sabía', superseded: 'Actualizado: sustituye a lo que sabía', conflict: 'Contradice algo que ya sabía', proposed: 'Pendiente de tu confirmación' }[result.action] ?? 'Guardado')
    await changed()
    onClose()
  }
  return (
    <Layer
      title="Añadir un recuerdo"
      width={540}
      onClose={onClose}
      onSubmit={save}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" disabled={form.content.trim().length < 4}>
            Recordar
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Qué debe recordar" hint="Una sola idea por recuerdo. No guardes contraseñas: se rechazan.">
          <Area autoFocus rows={3} maxLength={600} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} placeholder="Prefiero los informes en una página, con las cifras al principio." />
        </Field>
        <div className="two">
          <Field label="Tipo">
            <Select value={form.type} onChange={(type) => setForm({ ...form, type })} options={TYPES} />
          </Field>
          <Field label="Válido hasta">
            <Input type="date" min={isoDay(new Date())} value={form.valid_until} onChange={(e) => setForm({ ...form, valid_until: e.target.value })} />
          </Field>
        </div>
        {form.type === 'project' && (
          <Field label="Proyecto">
            <Select value={form.project_id} onChange={(project_id) => setForm({ ...form, project_id })} options={[{ value: '', label: 'Elige uno' }, ...(projects ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
          </Field>
        )}
      </div>
    </Layer>
  )
}

function ForgetAll({ onClose }: { onClose: () => void }) {
  const [type, setType] = useState('')
  const [word, setWord] = useState('')
  return (
    <Layer
      title="Olvidar en bloque"
      width={500}
      onClose={onClose}
      onSubmit={async () => {
        const done = await attempt(api.post<{ forgotten: number }>('/memories/forget', { type: type || null, confirm: word }))
        if (!done) return
        toast(`${plural(done.forgotten, 'recuerdo borrado', 'recuerdos borrados')} para siempre`)
        await changed()
        onClose()
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="danger" type="submit" icon={TriangleAlert} disabled={word !== 'OLVIDAR'}>
            Olvidar para siempre
          </Button>
        </>
      }
    >
      <div className="stack">
        <p className="soft">Se borran del todo, también de las copias de búsqueda. Las copias de seguridad anteriores a hoy los conservan hasta que se renuevan.</p>
        <Field label="Qué olvidar">
          <Select value={type} onChange={setType} options={[{ value: '', label: 'Todo lo que recuerda' }, ...Object.entries(MEMORY_TYPE).map(([value, t]) => ({ value, label: `Solo: ${t.many.toLowerCase()}` }))]} />
        </Field>
        <Field label="Escribe OLVIDAR para confirmarlo">
          <Input autoComplete="off" value={word} onChange={(e) => setWord(e.target.value)} />
        </Field>
      </div>
    </Layer>
  )
}
