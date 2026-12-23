import {
  Archive,
  ArchiveRestore,
  ArrowUp,
  Brain,
  Check,
  Copy,
  Download,
  Ellipsis,
  EyeOff,
  FileText,
  Library,
  Mic,
  Paperclip,
  Pencil,
  Plus,
  RotateCw,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  Wrench,
  X,
} from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApprovalList } from '../app/approval'
import { api, query } from '../lib/api'
import { client, refresh, saveSettings, useAgents, useApi, useSettings } from '../lib/data'
import { ago, dateTime, daysBetween, decimal, isoDay, plural, short, toDate } from '../lib/format'
import { ACTIVITY, RUN_STATUS, STEP_STATUS, undone } from '../lib/labels'
import { attempt, useLive } from '../lib/store'
import type { Approval, ChatMessage, Conversation, ConversationDetail, Doc, Project, RunDetail, Source, Tool } from '../lib/types'
import { allowSound, speak, stopSpeaking, useRecorder, useSpeaking } from '../lib/voice'
import { AgentFace, Bones, Button, confirm, copy, cx, Draft, IconButton, Item, Layer, Load, Note, Popover, SearchBox, Select, Status, Switch, useActivity, useDebounced } from '../ui'
import { Markdown } from '../ui/markdown'
import { useStick } from './home'

/** La respuesta que hay que leer en voz alta: la de lo último que se ha dictado en esta ventana. */
let aloud: string | null = null

export function Chat() {
  const { id } = useParams()
  const [listing, setListing] = useState(false)
  useEffect(() => setListing(false), [id])
  useEffect(
    () => () => {
      stopSpeaking()
      if (id) aloud = null
    },
    [id],
  )
  return (
    <div className="stage flush chat">
      <aside className={cx('threads', listing && 'open')}>
        <Conversations current={id} onClose={() => setListing(false)} />
      </aside>
      {id ? <Thread key={id} id={id} onList={() => setListing(true)} /> : <NewThread onList={() => setListing(true)} />}
    </div>
  )
}

/* ── Lista ─────────────────────────────────────────────────────────── */
export function bucket(iso: string, today = isoDay(new Date())): string {
  const days = daysBetween(isoDay(toDate(iso)), today)
  return days <= 0 ? 'Hoy' : days === 1 ? 'Ayer' : days < 7 ? 'Esta semana' : days < 31 ? 'Este mes' : 'Antes'
}

function Conversations({ current, onClose }: { current?: string; onClose: () => void }) {
  const [text, setText] = useState('')
  const [archived, setArchived] = useState(false)
  const term = useDebounced(text.trim())
  const list = useApi<Conversation[]>(query('/conversations', { text: term, archived }), { keep: true })
  return (
    <>
      <div className="row">
        <Link to="/chat" className="btn grow" onClick={onClose}>
          <Plus /> Nueva conversación
        </Link>
        <IconButton icon={X} label="Cerrar lista" className="only-small" onClick={onClose} />
      </div>
      <div className="row" style={{ gap: 4 }}>
        <SearchBox value={text} onChange={setText} label="Buscar" className="s" />
        <IconButton icon={Archive} label={archived ? 'Ver las activas' : 'Ver las archivadas'} size="s" aria-pressed={archived} onClick={() => setArchived(!archived)} />
      </div>
      <nav className="threads-list" aria-label="Conversaciones">
        <Load of={list} rows={5} height={40}>
          {(items) =>
            items.length ? (
              Object.entries(Object.groupBy(items, (c) => bucket(c.updated_at))).map(([name, group]) => (
                <section key={name}>
                  <h3 className="small dim">{name}</h3>
                  {group!.map((c) => (
                    <Link key={c.id} to={`/chat/${c.id}`} className={cx('thread-link', c.id === current && 'on')} aria-current={c.id === current ? 'page' : undefined} title={c.preview ?? undefined}>
                      <span className="clip grow">{c.title}</span>
                      {c.private && <EyeOff size={14} aria-label="Privada" />}
                      {c.busy > 0 && <i className="dot cold" aria-label="Respondiendo" />}
                    </Link>
                  ))}
                </section>
              ))
            ) : (
              <p className="small dim" style={{ padding: '8px 10px' }}>
                {term ? 'Ninguna conversación coincide.' : archived ? 'No hay conversaciones archivadas.' : 'Tus conversaciones aparecerán aquí.'}
              </p>
            )
          }
        </Load>
      </nav>
    </>
  )
}

const ListButton = ({ onClick }: { onClick: () => void }) => <IconButton icon={Library} label="Conversaciones" className="only-small" onClick={onClick} />

/* ── Conversación nueva ────────────────────────────────────────────── */
function NewThread({ onList }: { onList: () => void }) {
  const [agent, setAgent] = useState('jarvis')
  const [hidden, setHidden] = useState(false)
  const { data: agents } = useAgents()
  const navigate = useNavigate()
  const chosen = agents?.find((a) => a.id === agent)
  const send = async (message: Outgoing) => {
    const created = await attempt(api.post<Conversation>('/conversations', { agent_id: agent, private: hidden }))
    if (!created) return false
    // Los archivos se suben cuando ya existe la conversación a la que pertenecen.
    if (!(await deliver(created.id, message))) return false
    navigate(`/chat/${created.id}`)
    return true
  }
  return (
    <section className="thread new-thread">
      <header className="thread-head">
        <ListButton onClick={onList} />
      </header>
      <div className="new-thread-body">
        <h1 className="display">{agent === 'jarvis' ? '¿Qué hacemos?' : chosen?.name}</h1>
        <p className="soft">{chosen?.description}</p>
        <div className="row wrap" role="radiogroup" aria-label="Con quién hablar" style={{ gap: 8 }}>
          {agents
            ?.filter((a) => a.enabled)
            .map((a) => (
              <button key={a.id} type="button" role="radio" aria-checked={a.id === agent} aria-pressed={a.id === agent} className="chip pick" onClick={() => setAgent(a.id)}>
                <AgentFace id={a.id} size="s" />
                {a.name}
              </button>
            ))}
        </div>
      </div>
      <Composer onSend={send} placeholder={agent === 'jarvis' ? 'Escribe a JARVIS' : `Escribe a ${chosen?.name ?? ''}`}>
        <label className="row small soft" title="No se guardan recuerdos de esta conversación ni se usan los que ya hay">
          <Switch checked={hidden} onChange={setHidden} label="Conversación privada" /> Privada
        </label>
      </Composer>
    </section>
  )
}

/* ── Enviar ────────────────────────────────────────────────────────── */
interface Outgoing {
  text: string
  files: File[]
  documents: Doc[]
  voice: boolean
}

async function deliver(conversation: string, { text, files, documents, voice }: Outgoing): Promise<boolean> {
  let ids = documents.map((d) => d.id)
  if (files.length) {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    form.append('conversation_id', conversation)
    const result = await attempt(api.post<{ documents: Doc[]; rejected: { filename: string; message: string }[] }>('/documents', form))
    if (!result) return false
    for (const r of result.rejected) await attempt(Promise.reject(new Error(`${r.filename}: ${r.message}`)))
    ids = [...ids, ...result.documents.map((d) => d.id)]
  }
  const sent = await attempt(api.post<{ user: ChatMessage; assistant: ChatMessage }>(`/conversations/${conversation}/messages`, { text, documents: ids, voice }))
  if (sent && voice) aloud = sent.assistant.id
  if (sent)
    client.setQueryData<ConversationDetail>([`/conversations/${conversation}`], (old) =>
      old ? { ...old, items: [...old.items.filter((m) => m.id !== sent.user.id && m.id !== sent.assistant.id), sent.user, sent.assistant] } : old,
    )
  return !!sent
}

function Composer({ onSend, onStop, busy, placeholder, children, conversation }: { onSend: (m: Outgoing) => Promise<boolean>; onStop?: () => unknown; busy?: boolean; placeholder: string; children?: ReactNode; conversation?: string }) {
  const [text, setText] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [documents, setDocuments] = useState<Doc[]>([])
  const [sending, setSending] = useState(false)
  const [picking, setPicking] = useState(false)
  const [consent, setConsent] = useState(false)
  const [over, setOver] = useState(false)
  const spoken = useRef(false)
  const area = useRef<HTMLTextAreaElement>(null)
  const chooser = useRef<HTMLInputElement>(null)
  const { data: settings } = useSettings()

  const heard = useCallback((said: string) => {
    spoken.current = true
    setText((t) => (t ? `${t} ${said}` : said))
    area.current?.focus()
  }, [])
  const mic = useRecorder(heard, conversation)

  const send = async () => {
    if ((!text.trim() && !files.length && !documents.length) || sending || busy) return
    setSending(true)
    const message = { text: text.trim(), files, documents, voice: spoken.current }
    if (message.voice && settings?.voice.speak_replies) allowSound()
    // Se vacía al momento, pero si algo falla el texto vuelve: nunca se pierde lo escrito.
    setText('')
    const ok = await onSend(message)
    setSending(false)
    if (ok) {
      setFiles([])
      setDocuments([])
      spoken.current = false
    } else setText(message.text)
    area.current?.focus()
  }
  const record = () => (settings?.voice.microphone ? mic.start() : setConsent(true))

  return (
    <div className="composer-wrap">
      <form
        className={cx('ask composer', over && 'over')}
        onSubmit={(e) => {
          e.preventDefault()
          void send()
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          setFiles((f) => [...f, ...e.dataTransfer.files])
        }}
      >
        {(files.length > 0 || documents.length > 0) && (
          <ul className="row wrap" style={{ padding: '8px 8px 0' }}>
            {[...documents.map((d) => [d.id, d.title, () => setDocuments((x) => x.filter((y) => y !== d))] as const), ...files.map((f) => [f.name + f.size, f.name, () => setFiles((x) => x.filter((y) => y !== f))] as const)].map(([key, name, drop]) => (
              <li key={key} className="chip">
                <FileText />
                <span className="clip">{name}</span>
                <button type="button" aria-label={`Quitar ${name}`} onClick={drop}>
                  <X />
                </button>
              </li>
            ))}
          </ul>
        )}
        {mic.state === 'idle' ? (
          <textarea
            ref={area}
            rows={1}
            autoFocus
            value={text}
            placeholder={placeholder}
            aria-label="Mensaje"
            onChange={(e) => {
              setText(e.target.value)
              if (!e.target.value.trim()) spoken.current = false
            }}
            onPaste={(e) => e.clipboardData.files.length && setFiles((f) => [...f, ...e.clipboardData.files])}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void send()
              }
            }}
          />
        ) : (
          <div className="recording" role="status">
            {mic.state === 'recording' ? (
              <>
                <i className="pulse" style={{ scale: 1 + mic.level * 1.3 }} />
                Grabando, {Math.floor(mic.seconds / 60)}:{String(mic.seconds % 60).padStart(2, '0')}
              </>
            ) : (
              'Transcribiendo en este Mac…'
            )}
          </div>
        )}
        <div className="row" style={{ gap: 4 }}>
          {mic.state === 'recording' ? (
            <Button variant="ghost" size="s" onClick={() => mic.stop(false)}>
              Descartar
            </Button>
          ) : (
            <>
              <Popover
                align="left"
                up
                trigger={(p) => <IconButton icon={Paperclip} label="Adjuntar" {...p} />}
              >
                {(close) => (
                  <>
                    <Item
                      icon={Paperclip}
                      onClick={() => {
                        chooser.current?.click()
                        close()
                      }}
                    >
                      Subir archivos
                    </Item>
                    <Item
                      icon={Library}
                      onClick={() => {
                        setPicking(true)
                        close()
                      }}
                    >
                      Elegir de Knowledge
                    </Item>
                  </>
                )}
              </Popover>
              <input ref={chooser} type="file" multiple hidden onChange={(e) => setFiles((f) => [...f, ...(e.target.files ?? [])])} />
              {children}
            </>
          )}
          <span className="push" />
          {mic.state !== 'recording' && <IconButton icon={Mic} label="Dictar" disabled={mic.state === 'transcribing'} onClick={record} />}
          {mic.state === 'recording' ? (
            <button type="button" className="send" aria-label="Terminar y transcribir" onClick={() => mic.stop()}>
              <Check size={20} strokeWidth={2.4} />
            </button>
          ) : busy ? (
            <button type="button" className="send stop" aria-label="Detener respuesta" onClick={() => onStop?.()}>
              <Square size={16} fill="currentColor" />
            </button>
          ) : (
            <button type="submit" className="send" aria-label="Enviar" disabled={sending || (!text.trim() && !files.length && !documents.length)}>
              <ArrowUp size={20} strokeWidth={2.4} />
            </button>
          )}
        </div>
      </form>
      {picking && <PickDocuments chosen={documents} onClose={() => setPicking(false)} onPick={setDocuments} />}
      {consent && (
        <Layer
          title="¿Activar el micrófono?"
          width={480}
          onClose={() => setConsent(false)}
          foot={
            <>
              <Button variant="ghost" onClick={() => setConsent(false)}>
                Ahora no
              </Button>
              <Button
                variant="primary"
                icon={Mic}
                onClick={async () => {
                  if (!(await attempt(saveSettings('voice', { microphone: true })))) return
                  setConsent(false)
                  await mic.start()
                }}
              >
                Activar y grabar
              </Button>
            </>
          }
        >
          <div className="stack soft">
            <p>Solo se graba desde que pulsas el botón del micrófono hasta que lo vuelves a pulsar. JARVIS no escucha en segundo plano.</p>
            <p>El audio se convierte en texto en este Mac y se borra al terminar. Puedes desactivarlo cuando quieras en Settings, Voz.</p>
          </div>
        </Layer>
      )}
    </div>
  )
}

function PickDocuments({ chosen, onPick, onClose }: { chosen: Doc[]; onPick: (d: Doc[]) => void; onClose: () => void }) {
  const list = useApi<{ items: Doc[] }>('/documents')
  const [text, setText] = useState('')
  const toggle = (d: Doc) => onPick(chosen.some((c) => c.id === d.id) ? chosen.filter((c) => c.id !== d.id) : [...chosen, d])
  return (
    <Layer
      title="Adjuntar documentos"
      onClose={onClose}
      foot={
        <Button variant="primary" onClick={onClose}>
          {chosen.length ? `Adjuntar ${chosen.length}` : 'Cerrar'}
        </Button>
      }
    >
      <div className="stack">
        <SearchBox value={text} onChange={setText} label="Filtrar por nombre" />
        <Load of={list}>
          {({ items }) => (
            <div className="list bleed">
              {items
                .filter((d) => ['ready', 'partial'].includes(d.status) && d.title.toLowerCase().includes(text.toLowerCase()))
                .map((d) => (
                  <Item key={d.id} icon={FileText} on={chosen.some((c) => c.id === d.id)} onClick={() => toggle(d)}>
                    {d.title}
                  </Item>
                ))}
              {!items.length && <p className="soft">Todavía no hay documentos en Knowledge.</p>}
            </div>
          )}
        </Load>
      </div>
    </Layer>
  )
}

/* ── Hilo ──────────────────────────────────────────────────────────── */
function Thread({ id, onList }: { id: string; onList: () => void }) {
  const detail = useApi<ConversationDetail>(`/conversations/${id}`)
  const { data: approvals } = useApi<Approval[]>('/approvals?status=pending')
  const { data: agents } = useAgents()
  const { data: settings } = useSettings()
  const last = detail.data?.items.at(-1)
  const draft = useLive((s) => (last ? s.drafts[last.id] : undefined))
  const waiting = approvals?.filter((a) => a.conversation_id === id) ?? []
  const { ref, onScroll, pin } = useStick<HTMLDivElement>(`${detail.data?.items.length}:${draft?.length}:${last?.status}:${waiting.length}`)
  const busy = last?.status === 'streaming'

  useEffect(() => {
    if (!last || last.id !== aloud || last.status === 'streaming') return
    aloud = null
    if (settings?.voice.speak_replies && last.status === 'complete') void speak(last.id, last.content, { conversation_id: id })
  }, [last, settings, id])

  if (!detail.data)
    return (
      <section className="thread" style={{ paddingTop: 70 }}>
        <Load of={detail} height={70}>
          {() => null}
        </Load>
      </section>
    )
  const c = detail.data
  const agent = agents?.find((a) => a.id === c.agent_id)
  return (
    <section className="thread">
      <ThreadHead c={c} onList={onList} />
      <div ref={ref} onScroll={onScroll} className="messages" aria-live="polite" aria-busy={busy}>
        <div>
          {c.items.map((m, i) => (
            <Message key={m.id} m={m} last={i === c.items.length - 1} name={agents?.find((a) => a.id === m.agent_id)?.name ?? 'JARVIS'} />
          ))}
          <ApprovalList items={waiting} />
        </div>
      </div>
      <Composer
        conversation={id}
        busy={busy}
        placeholder={agent && c.agent_id !== 'jarvis' ? `Escribe a ${agent.name}` : 'Escribe a JARVIS'}
        onStop={() => attempt(api.post(`/chat/${last!.run_id}/stop`))}
        onSend={(m) => {
          pin()
          return deliver(id, m)
        }}
      >
        {agents && (
          <Select
            className="s agent-select"
            aria-label="Quién responde"
            value={c.agent_id}
            onChange={(agent_id) => attempt(api.patch(`/conversations/${id}`, { agent_id }).then(() => refresh('/conversations')))}
            options={agents.filter((a) => a.enabled || a.id === c.agent_id).map((a) => ({ value: a.id, label: a.name }))}
          />
        )}
      </Composer>
    </section>
  )
}

function ThreadHead({ c, onList }: { c: ConversationDetail; onList: () => void }) {
  const [renaming, setRenaming] = useState(false)
  const { data: projects } = useApi<Project[]>('/projects')
  const navigate = useNavigate()
  const patch = (body: object) => attempt(api.patch(`/conversations/${c.id}`, body).then(() => refresh('/conversations')))
  return (
    <header className="thread-head">
      <ListButton onClick={onList} />
      {renaming ? (
        <Draft
          value={c.title}
          autoFocus
          aria-label="Título"
          onSave={async (title) => {
            if (title.trim()) await patch({ title: title.trim() })
            setRenaming(false)
          }}
          onKeyUp={(e) => e.key === 'Escape' && setRenaming(false)}
        />
      ) : (
        <h1 className="clip">{c.title}</h1>
      )}
      {c.private && (
        <span className="chip" title="No aprende de esta conversación ni usa tus recuerdos">
          <EyeOff /> Privada
        </span>
      )}
      <Popover align="left" width={250} trigger={(p) => <IconButton icon={Ellipsis} label="Más opciones" {...p} />}>
        {(close) => (
          <>
            <Item icon={Pencil} onClick={() => (setRenaming(true), close())}>
              Cambiar título
            </Item>
            <Item icon={EyeOff} on={c.private} onClick={() => (void patch({ private: !c.private }), close())}>
              Privada
            </Item>
            <a className="item" href={`/api/conversations/${c.id}/export`} download onClick={close}>
              <Download /> Exportar en Markdown
            </a>
            <Item icon={c.archived ? ArchiveRestore : Archive} onClick={() => (void patch({ archived: !c.archived }), close())}>
              {c.archived ? 'Recuperar' : 'Archivar'}
            </Item>
            <Item
              icon={Trash2}
              danger
              onClick={async () => {
                close()
                if (!(await confirm({ title: '¿Eliminar esta conversación?', body: 'Se borran todos sus mensajes. Los recuerdos que ya se guardaron y los archivos que se crearon se conservan.', action: 'Eliminar', danger: true }))) return
                if (await attempt(api.delete(`/conversations/${c.id}`), 'Conversación eliminada')) navigate('/chat')
              }}
            >
              Eliminar
            </Item>
            {!!projects?.length && (
              <label className="field" style={{ padding: '8px 12px 10px' }}>
                <span className="label">Proyecto</span>
                <Select
                  className="s"
                  value={c.project_id ?? ''}
                  onChange={(project_id) => patch({ project_id: project_id || null })}
                  options={[{ value: '', label: 'Ninguno' }, ...projects.map((p) => ({ value: p.id, label: p.name }))]}
                />
              </label>
            )}
          </>
        )}
      </Popover>
    </header>
  )
}

/* ── Mensajes ──────────────────────────────────────────────────────── */
function Message({ m, last, name }: { m: ChatMessage; last: boolean; name: string }) {
  if (m.role === 'user')
    return (
      <article className="msg mine">
        <div className="bubble" title={dateTime(m.created_at)}>
          {!!m.meta.attachments?.length && (
            <div className="row wrap" style={{ marginBottom: m.content ? 8 : 0 }}>
              {m.meta.attachments.map((a) => (
                <Link key={a.id} to={`/knowledge?document=${a.id}`} className="chip">
                  <FileText /> <span className="clip">{a.title}</span>
                </Link>
              ))}
            </div>
          )}
          {m.content}
        </div>
      </article>
    )
  return (
    <article className="msg">
      <AgentFace id={m.agent_id ?? 'jarvis'} size="s" activity={m.status === 'streaming' ? { state: 'thinking' } : undefined} />
      <div className="grow">{m.status === 'streaming' ? <Writing m={m} name={name} /> : <Answer m={m} last={last} name={name} />}</div>
    </article>
  )
}

/** Mientras escribe: el texto que ya ha llegado y qué está haciendo en este momento. */
function Writing({ m, name }: { m: ChatMessage; name: string }) {
  const text = useLive((s) => s.drafts[m.id]) ?? m.content
  const activity = useActivity(m.agent_id ?? 'jarvis')
  const doing = activity.state === 'tool' ? activity.detail || ACTIVITY.tool : activity.state === 'waiting' ? 'Espera tu permiso' : 'Pensando'
  return (
    <>
      {text && <Markdown text={text} />}
      {(!text || activity.state === 'tool' || activity.state === 'waiting') && (
        <p className="doing" role="status">
          {name}: {doing.charAt(0).toLowerCase() + doing.slice(1)}
        </p>
      )}
    </>
  )
}

function Answer({ m, last, name }: { m: ChatMessage; last: boolean; name: string }) {
  const { meta } = m
  const [done, setDone] = useState(false)
  const speaking = useSpeaking()
  const mine = speaking.id === m.id
  const cite = useCallback((s: Source) => <Cite source={s} />, [])
  const navigate = useNavigate()
  const retry = () => attempt(api.post(`/messages/${m.id}/regenerate`).then(() => refresh('/conversations')))
  return (
    <>
      {m.content && <Markdown text={m.content} sources={meta.sources} cite={cite} />}
      {meta.mission && <MissionCard id={meta.mission} />}
      {m.status === 'error' && (
        <Note tone="bad">
          <p>{meta.error || 'La respuesta no se pudo completar.'}</p>
          <div className="row" style={{ marginTop: 10 }}>
            <Button size="s" icon={RotateCw} onClick={retry}>
              Reintentar
            </Button>
            {meta.hint === 'models' && (
              <Button size="s" variant="ghost" onClick={() => navigate('/settings?section=models')}>
                Ver modelos
              </Button>
            )}
          </div>
        </Note>
      )}
      {!!meta.tools?.length && <Undone calls={meta.tools} />}
      {!!meta.sources?.length && (
        <ol className="sources" aria-label="Fuentes">
          {meta.sources.map((s) => (
            <li key={s.n}>
              <Cite source={s} full />
            </li>
          ))}
        </ol>
      )}
      <footer className={cx('msg-foot', last && 'show')}>
        <IconButton
          size="s"
          icon={done ? Check : Copy}
          label={done ? 'Copiado' : 'Copiar'}
          onClick={async () => {
            await copy(m.content)
            setDone(true)
            setTimeout(() => setDone(false), 1500)
          }}
        />
        {m.content && <IconButton size="s" icon={mine ? VolumeX : Volume2} label={mine ? 'Parar de leer' : 'Leer en voz alta'} aria-pressed={mine} onClick={() => (mine ? stopSpeaking() : speak(m.id, m.content, { conversation_id: m.conversation_id }))} />}
        {last && m.status !== 'error' && <IconButton size="s" icon={RotateCw} label="Volver a responder" onClick={retry} />}
        <Details m={m} name={name} />
      </footer>
    </>
  )
}

/** Lo que intentó crear o cambiar y no salió. Un modelo pequeño puede darlo por hecho al contestar; esto sale del registro. */
function Undone({ calls }: { calls: NonNullable<ChatMessage['meta']['tools']> }) {
  const { data: tools } = useApi<Tool[]>('/tools')
  const missed = undone(calls, tools ?? [])
  if (!missed.length) return null
  return (
    <Note tone="caution">
      <p>No se ha hecho: {missed.map((t) => t.title.toLowerCase()).join(', ')}.</p>
    </Note>
  )
}

/** De dónde sale la respuesta: herramientas, recuerdos, modelo y coste. */
function Details({ m, name }: { m: ChatMessage; name: string }) {
  const { meta } = m
  const { data: tools } = useApi<Tool[]>(meta.tools?.length ? '/tools' : null)
  const bits = [
    meta.tools?.length ? { icon: Wrench, text: plural(meta.tools.length, 'herramienta', 'herramientas') } : null,
    meta.memories?.length ? { icon: Brain, text: plural(meta.memories.length, 'recuerdo', 'recuerdos') } : null,
  ].filter((b) => b !== null)
  return (
    <Popover
      align="left"
      width={340}
      up
      trigger={(p) => (
        <button type="button" className="chip" style={{ background: 'none' }} {...p}>
          {bits.map((b) => (
            <span key={b.text} className="row" style={{ gap: 5 }}>
              <b.icon /> {b.text}
            </span>
          ))}
          {!bits.length && ago(m.created_at)}
        </button>
      )}
    >
      {() => (
        <div className="stack small" style={{ padding: '10px 12px', gap: 12 }}>
          <p className="soft">
            {name}, {dateTime(m.created_at)}
          </p>
          {!!meta.tools?.length && (
            <ul className="stack" style={{ gap: 5 }}>
              {meta.tools.map((t) => (
                <li key={t.id} className="row">
                  <i className={cx('dot', STEP_STATUS[t.status]?.tone)} />
                  <span className="grow">{tools?.find((x) => x.name === t.tool)?.title ?? t.tool}</span>
                  <span className="dim">{STEP_STATUS[t.status]?.name}</span>
                </li>
              ))}
            </ul>
          )}
          {!!meta.memories?.length && (
            <div>
              <b className="sub">Recuerdos que tuvo en cuenta</b>
              <ul className="stack" style={{ gap: 5, marginTop: 5 }}>
                {meta.memories.map((x) => (
                  <li key={x.id}>
                    <Link to={`/knowledge?view=memory&memory=${x.id}`} className="soft">
                      {x.content}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="dim">
            {meta.model}
            {meta.usage?.tokens ? `, ${short(meta.usage.tokens)} tokens` : ''}
            {meta.usage?.seconds ? ` en ${decimal(meta.usage.seconds)} s` : ''}
          </p>
          {m.run_id && (
            <Link to={`/activity/${m.run_id}`} className="link">
              Ver el registro completo
            </Link>
          )}
        </div>
      )}
    </Popover>
  )
}

export function Cite({ source: s, full }: { source: Source; full?: boolean }) {
  const where = s.page ? `${s.title}, página ${s.page}` : s.title
  return (
    <Popover
      align="left"
      width={360}
      trigger={(p) =>
        full ? (
          <button type="button" className="source-chip" {...p}>
            <b className="num">{s.n}</b>
            <span className="clip">{where}</span>
          </button>
        ) : (
          <button type="button" className="cite" aria-label={`Fuente ${s.n}: ${where}`} {...p}>
            {s.n}
          </button>
        )
      }
    >
      {() => (
        <span className="stack small" style={{ padding: '10px 12px', gap: 9 }}>
          <b>{where}</b>
          <span className="soft" style={{ whiteSpace: 'pre-line' }}>
            {s.snippet}
          </span>
          {s.document_id && (
            <Link className="link" to={`/knowledge?document=${s.document_id}${s.seq != null ? `&chunk=${s.seq}` : ''}`}>
              Abrir el documento
            </Link>
          )}
          {s.url && (
            <a className="link" href={s.url} target="_blank" rel="noreferrer noopener" style={{ wordBreak: 'break-all' }}>
              {s.url}
            </a>
          )}
        </span>
      )}
    </Popover>
  )
}

function MissionCard({ id }: { id: string }) {
  const { data: run } = useApi<RunDetail>(`/runs/${id}`)
  if (!run) return <Bones rows={1} height={64} />
  const done = run.tasks.filter((t) => t.status === 'completed').length
  return (
    <Link to={`/activity/${id}`} className="panel lift mission-card">
      <div className="grow">
        <b className="clip" style={{ display: 'block' }}>
          {run.title}
        </b>
        <span className="small soft">{run.tasks.length ? `${done} de ${plural(run.tasks.length, 'paso', 'pasos')}` : 'Preparando el plan'}</span>
      </div>
      <Status tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].name}</Status>
    </Link>
  )
}

export const useAgentNames = () => {
  const { data } = useAgents()
  return useMemo(() => Object.fromEntries((data ?? []).map((a) => [a.id, a.name])) as Record<string, string>, [data])
}
