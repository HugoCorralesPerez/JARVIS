import { ArrowDownToLine, BookOpen, Brain, Ellipsis, File, FileCode, FileSpreadsheet, FileText, Folder, FolderOpen, type LucideIcon, Plus, RefreshCw, Trash2, Upload } from 'lucide-react'
import { type DragEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, query } from '../lib/api'
import { refresh, useApi, useOverview } from '../lib/data'
import { bytes, count, date, plural } from '../lib/format'
import { attempt, toast } from '../lib/store'
import type { Chunk, Doc, Hit, Project } from '../lib/types'
import { Bones, Button, confirm, cx, Draft, Empty, Field, IconButton, Item, Layer, Load, Note, PageHead, Panel, Popover, SearchBox, Segmented, Select, Status, useDebounced } from '../ui'
import { Markdown } from '../ui/markdown'
import { MemoryView, NewMemory } from './memory'

interface Library {
  items: Doc[]
  folders: { folder: string; documents: number }[]
  supported: string[]
  inbox: string
}

export function Knowledge() {
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'memory' ? 'memory' : 'documents'
  const { data: overview } = useOverview()
  const [adding, setAdding] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const { upload, sending } = useUpload()
  const memories = overview ? Object.values(overview.memory.by_type).reduce((a, b) => a + b, 0) : 0
  return (
    <div className="stage">
      <PageHead
        title="Knowledge"
        about={
          overview &&
          (overview.knowledge.documents || memories
            ? `${plural(overview.knowledge.documents, 'documento', 'documentos')} y ${plural(memories, 'recuerdo', 'recuerdos')}. Todo se lee y se guarda en este Mac.`
            : 'Lo que añadas aquí es lo que JARVIS sabe. Todo se lee y se guarda en este Mac.')
        }
      >
        {view === 'documents' ? (
          <Button variant="primary" icon={Upload} busy={sending} onClick={() => picker.current?.click()}>
            Añadir documentos
          </Button>
        ) : (
          <Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>
            Añadir recuerdo
          </Button>
        )}
      </PageHead>
      <input ref={picker} type="file" multiple hidden onChange={(e) => (upload([...e.target.files!], params.get('folder') ?? ''), (e.target.value = ''))} />
      <div style={{ marginBottom: 20 }}>
        <Segmented
          tabs
          label="Vista"
          value={view}
          onChange={(v) => setParams(v === 'memory' ? { view: v } : {}, { replace: true })}
          options={[
            { value: 'documents', label: 'Documentos', icon: BookOpen },
            { value: 'memory', label: 'Memoria', icon: Brain, count: overview?.memory.attention },
          ]}
        />
      </div>
      {view === 'documents' ? <Documents upload={upload} /> : <MemoryView onAdd={() => setAdding(true)} />}
      {adding && <NewMemory onClose={() => setAdding(false)} />}
    </div>
  )
}

/* ── Añadir ────────────────────────────────────────────────────────── */
function useUpload() {
  const [sending, setSending] = useState(false)
  const upload = async (files: File[], folder: string) => {
    if (!files.length) return
    const form = new FormData()
    for (const file of files) form.append('files', file)
    if (folder) form.append('folder', folder)
    setSending(true)
    const result = await attempt(api.post<{ documents: Doc[]; rejected: { filename: string; message: string }[] }>('/documents', form))
    setSending(false)
    if (!result) return
    await refresh('/documents', '/overview')
    if (result.documents.length) toast(result.documents.length === 1 ? `«${result.documents[0]!.title}» añadido` : `${result.documents.length} documentos añadidos`, 'success', { detail: 'Se están leyendo; podrás preguntar por ellos en cuanto terminen.' })
    if (result.rejected.length) toast(plural(result.rejected.length, 'archivo no se pudo añadir', 'archivos no se pudieron añadir'), 'warning', { detail: result.rejected.map((r) => `${r.filename}: ${r.message}`).join(' · ') })
  }
  return { upload, sending }
}

const SHEETS = /\.(csv|tsv|xlsx?|ods|parquet|db|sqlite3?)$/i
const CODE = /\.(py|jsx?|tsx?|json|ya?ml|toml|sh|sql|css|html?|swift|go|rs|java|c|h|cpp|rb|php)$/i
const PROSE = /\.(pdf|docx?|pptx?|md|markdown|txt|rtf|epub|odt)$/i
const iconOf = (name: string): LucideIcon => (SHEETS.test(name) ? FileSpreadsheet : CODE.test(name) ? FileCode : PROSE.test(name) ? FileText : File)

const DOC_STATUS: Record<Doc['status'], { name: string; tone: 'cold' | 'caution' | 'bad' | 'good' }> = {
  queued: { name: 'En cola', tone: 'cold' },
  indexing: { name: 'Leyendo', tone: 'cold' },
  ready: { name: 'Listo', tone: 'good' },
  partial: { name: 'Solo por palabras', tone: 'caution' },
  error: { name: 'No se pudo leer', tone: 'bad' },
}

function Documents({ upload }: { upload: (files: File[], folder: string) => Promise<void> }) {
  const [params, setParams] = useSearchParams()
  const library = useApi<Library>('/documents')
  const folder = params.get('folder') ?? ''
  const open = params.get('document')
  const [text, setText] = useState('')
  const search = useDebounced(text.trim(), 280)
  const [over, setOver] = useState(0)
  const set = (change: Record<string, string | null>) =>
    setParams((p) => {
      for (const [key, value] of Object.entries(change)) value ? p.set(key, value) : p.delete(key)
      return p
    }, { replace: true })
  const files = (e: DragEvent) => e.dataTransfer.types.includes('Files')
  return (
    <div
      className={cx('drop', over > 0 && 'over')}
      onDragEnter={(e) => files(e) && setOver((n) => n + 1)}
      onDragLeave={(e) => files(e) && setOver((n) => Math.max(0, n - 1))}
      onDragOver={(e) => files(e) && e.preventDefault()}
      onDrop={(e) => {
        if (!files(e)) return
        e.preventDefault()
        setOver(0)
        void upload([...e.dataTransfer.files], folder)
      }}
    >
      <Load of={library}>
        {({ items, folders, supported }) =>
          !items.length ? (
            <Empty title="Dale algo que leer" big>
              <p>Arrastra aquí tus documentos o elígelos con el botón de arriba. Después podrás preguntar por ellos y cada respuesta dirá de qué página sale.</p>
              <p className="small dim">Admite {['PDF', 'Word', 'Excel', 'PowerPoint', 'Markdown', 'texto', 'CSV', 'HTML'].join(', ')} y código: {supported.length} formatos en total.</p>
              <InboxButton />
            </Empty>
          ) : (
            <div className="stack" style={{ gap: 18 }}>
              <div className="row wrap">
                <SearchBox value={text} onChange={setText} label="Buscar en lo que dicen tus documentos" />
                <InboxButton />
              </div>
              {folders.length > 1 && (
                <div className="row wrap" role="group" aria-label="Carpetas" style={{ gap: 7 }}>
                  <button type="button" className="chip" aria-pressed={!folder} onClick={() => set({ folder: null })}>
                    Todas
                  </button>
                  {folders.map((f) => (
                    <button key={f.folder} type="button" className="chip" aria-pressed={folder === f.folder} onClick={() => set({ folder: f.folder })}>
                      <Folder /> {f.folder || 'Sin carpeta'} <span className="dim num">{f.documents}</span>
                    </button>
                  ))}
                </div>
              )}
              {search.length > 1 ? (
                <Results text={search} folder={folder} onOpen={(h) => set({ document: h.document_id, chunk: String(h.seq) })} />
              ) : (
                <Panel className="tight">
                  <div className="list">
                    {items
                      .filter((d) => !folder || d.folder === folder || d.folder.startsWith(`${folder}/`))
                      .map((d) => (
                        <DocLine key={d.id} doc={d} onOpen={() => set({ document: d.id, chunk: null })} />
                      ))}
                  </div>
                </Panel>
              )}
            </div>
          )
        }
      </Load>
      {open && <DocumentDrawer key={open} id={open} chunk={params.get('chunk')} folders={library.data?.folders.map((f) => f.folder) ?? []} onClose={() => set({ document: null, chunk: null })} />}
    </div>
  )
}

const InboxButton = () => (
  <Button variant="ghost" icon={FolderOpen} title="Todo lo que dejes en esta carpeta se añade solo" onClick={() => attempt(api.post('/inbox/reveal'))}>
    Carpeta de entrada
  </Button>
)

function DocLine({ doc: d, onOpen }: { doc: Doc; onOpen: () => void }) {
  const Icon = iconOf(d.filename)
  const status = DOC_STATUS[d.status]
  return (
    <button type="button" className="line" onClick={onOpen}>
      <span className="block-icon action">
        <Icon size={18} />
      </span>
      <span className="grow">
        <b className="clip" style={{ display: 'block', fontWeight: 580 }}>
          {d.title}
        </b>
        <span className="small dim clip" style={{ display: 'block' }}>
          {[d.filename, d.pages && plural(d.pages, 'página', 'páginas'), bytes(d.size)].filter(Boolean).join(', ')}
        </span>
      </span>
      {d.folder && (
        <span className="small soft row only-wide" style={{ gap: 6 }}>
          <Folder size={14} /> {d.folder}
        </span>
      )}
      {d.status !== 'ready' && <Status tone={status.tone}>{status.name}</Status>}
      <span className="small dim">{date(d.created_at)}</span>
    </button>
  )
}

/* ── Buscar ────────────────────────────────────────────────────────── */
/** Resalta las palabras buscadas sin distinguir tildes ni mayúsculas. */
export function highlight(text: string, terms: string): ReactNode[] {
  const plain = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  const words = plain(terms).split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 2)
  if (!words.length) return [text]
  // Se compara palabra a palabra: al quitar tildes cambia la longitud y los índices no coincidirían.
  return text.split(/([\p{L}\p{N}]+)/u).map((part, i) => (i % 2 && words.some((w) => plain(part).startsWith(w.slice(0, Math.max(3, w.length - 2)))) ? <mark key={i}>{part}</mark> : part))
}

const MATCH: Record<string, string> = { ambas: 'coincide en palabras y significado', palabras: 'coincide en palabras', significado: 'coincide en significado' }

function Results({ text, folder, onOpen }: { text: string; folder: string; onOpen: (hit: Hit) => void }) {
  const results = useApi<{ items: Hit[]; semantic: boolean }>(query('/knowledge/search', { q: text, folder }), { keep: true })
  return (
    <Load of={results} height={96}>
      {({ items, semantic }) => (
        <div className="stack">
          {!semantic && (
            <Note tone="caution">
              Ahora solo busco por palabras exactas: falta el modelo que entiende el significado. Puedes descargarlo en{' '}
              <Link to="/settings?section=models" className="link">
                Settings, Modelos
              </Link>
              .
            </Note>
          )}
          {items.length ? (
            items.map((h) => (
              <button key={h.chunk_id} type="button" className="panel lift hit" onClick={() => onOpen(h)}>
                <span className="row small">
                  <b className="clip">{h.title}</b>
                  <span className="soft clip grow">{[h.page && `página ${h.page}`, h.heading].filter(Boolean).join(', ')}</span>
                  <span className="dim only-wide">{MATCH[h.match] ?? h.match}</span>
                </span>
                <span className="soft clip-4">{highlight(h.text, text)}</span>
              </button>
            ))
          ) : (
            <Empty title="Ningún documento habla de eso">
              <p>Prueba con otras palabras{folder && ' o busca en todas las carpetas'}.</p>
            </Empty>
          )}
        </div>
      )}
    </Load>
  )
}

/* ── Un documento ──────────────────────────────────────────────────── */
const PAGE = 40
function DocumentDrawer({ id, chunk, folders, onClose }: { id: string; chunk: string | null; folders: string[]; onClose: () => void }) {
  const doc = useApi<Doc>(`/documents/${id}`)
  const { data: projects } = useApi<Project[]>('/projects')
  const target = chunk === null ? null : Number(chunk)
  // Se abre un poco antes del fragmento citado, para leerlo en su contexto.
  const [start] = useState(target === null ? 0 : Math.max(0, target - 4))
  const [limit, setLimit] = useState(PAGE)
  const chunks = useApi<Chunk[]>(query(`/documents/${id}/chunks`, { start: start || null, limit }), { keep: true })
  const mark = useRef<HTMLElement>(null)
  const shown = chunks.data !== undefined
  useEffect(() => {
    if (shown) mark.current?.scrollIntoView({ block: 'center' })
  }, [shown])
  const change = (body: object, done?: string) => attempt(api.patch(`/documents/${id}`, body).then(() => refresh('/documents', '/overview')), done)
  const d = doc.data
  const file = `/api/documents/${id}/file`
  return (
    <Layer
      kind="drawer"
      width={820}
      title={d?.title ?? 'Documento'}
      onClose={onClose}
      head={
        d && (
          <Popover width={230} trigger={(p) => <IconButton icon={Ellipsis} label="Más opciones" {...p} />}>
            {(close) => (
              <>
                <Item icon={RefreshCw} onClick={() => (close(), void attempt(api.post(`/documents/${id}/reindex`).then(() => refresh('/documents')), 'Se volverá a leer'))}>
                  Volver a leer
                </Item>
                <a className="item" href={`${file}?download=true`} download onClick={close}>
                  <ArrowDownToLine />
                  <span className="grow">Descargar</span>
                </a>
                <Item
                  icon={Trash2}
                  danger
                  onClick={async () => {
                    close()
                    if (!(await confirm({ title: `¿Eliminar «${d.title}»?`, body: 'Se borra la copia que guarda JARVIS y todo lo que leyó en ella. Tu archivo original no se toca.', action: 'Eliminar', danger: true }))) return
                    onClose()
                    await attempt(api.delete(`/documents/${id}`).then(() => refresh('/documents', '/overview')), 'Documento eliminado')
                  }}
                >
                  Eliminar
                </Item>
              </>
            )}
          </Popover>
        )
      }
    >
      <Load of={doc} height={60}>
        {(d) => (
          <div className="stack" style={{ gap: 18 }}>
            <p className="small dim">
              {[d.filename, bytes(d.size), d.pages && plural(d.pages, 'página', 'páginas'), d.chars > 0 && `${count(d.chars)} caracteres`, `añadido el ${date(d.created_at)}`].filter(Boolean).join(', ')}
              {d.origin === 'inbox' && ' desde la carpeta de entrada'}
              {d.origin === 'agent' && ' por un agente'}
            </p>
            {d.status === 'error' && <Note tone="bad">{d.error}</Note>}
            {d.status === 'partial' && <Note tone="caution">{d.error || 'Se puede buscar por palabras, pero no por significado, porque faltaba el modelo de búsqueda. Pulsa «Volver a leer» cuando esté instalado.'}</Note>}
            <div className="two three">
              <Field label="Título">
                <Draft className="s" value={d.title} maxLength={200} onSave={(title) => title.trim() && change({ title }, 'Título guardado')} />
              </Field>
              <Field label="Carpeta">
                <Draft className="s" value={d.folder} list="folders" placeholder="Sin carpeta" onSave={(folder) => change({ folder }, 'Carpeta guardada')} />
                <datalist id="folders">
                  {folders.filter(Boolean).map((f) => (
                    <option key={f} value={f} />
                  ))}
                </datalist>
              </Field>
              <Field label="Proyecto">
                <Select className="s" value={d.project_id ?? ''} onChange={(project_id) => change({ project_id: project_id || null }, 'Proyecto guardado')} options={[{ value: '', label: 'Ninguno' }, ...(projects ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
              </Field>
            </div>
            {d.status === 'queued' || d.status === 'indexing' ? (
              <div className="stack">
                <p className="doing">Leyendo el documento</p>
                <Bones rows={3} height={80} />
              </div>
            ) : (
              <Load of={chunks} height={90}>
                {(items) => (
                  <div className="chunks">
                    {start > 0 && <p className="small dim">Empieza unos párrafos antes del fragmento citado.</p>}
                    {items.map((c, i) => (
                      <section key={c.seq} ref={c.seq === target ? mark : undefined} className={cx('chunk', c.seq === target && 'on')}>
                        {(c.page !== items[i - 1]?.page || c.heading !== items[i - 1]?.heading) && (
                          <p className="small dim">{[c.page && `Página ${c.page}`, c.heading].filter(Boolean).join(', ')}</p>
                        )}
                        <Markdown text={c.text} />
                      </section>
                    ))}
                    {!items.length && <p className="soft">No hay texto que mostrar.</p>}
                    {items.length >= limit && limit < 200 && (
                      <Button size="s" onClick={() => setLimit(limit + 80)}>
                        Seguir leyendo
                      </Button>
                    )}
                  </div>
                )}
              </Load>
            )}
          </div>
        )}
      </Load>
    </Layer>
  )
}
