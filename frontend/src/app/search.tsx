import {
  Activity,
  BookOpen,
  Brain,
  Compass,
  CornerDownLeft,
  FilePlus2,
  FolderKanban,
  FolderPlus,
  type LucideIcon,
  MessageCircle,
  MessageCirclePlus,
  Rocket,
  Search,
  Settings,
  SquareCheck,
  Users,
  Workflow,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { query } from '../lib/api'
import { useApi } from '../lib/data'
import { cx, useDebounced } from '../ui'

interface Found {
  kind: string
  id: string
  title: string
  link: string
}
interface Entry {
  icon: LucideIcon
  title: string
  hint: string
  link: string
}

const KINDS: Record<string, [LucideIcon, string]> = {
  project: [FolderKanban, 'Proyecto'],
  task: [SquareCheck, 'Tarea'],
  conversation: [MessageCircle, 'Conversación'],
  document: [BookOpen, 'Documento'],
  agent: [Users, 'Agente'],
  automation: [Workflow, 'Automatización'],
  run: [Rocket, 'Misión'],
  memory: [Brain, 'Recuerdo'],
}
const ACTIONS: Entry[] = [
  { icon: MessageCirclePlus, title: 'Nueva conversación', hint: 'Acción', link: '/chat' },
  { icon: Rocket, title: 'Nueva misión', hint: 'Acción', link: '/activity?new=1' },
  { icon: FolderPlus, title: 'Nuevo proyecto', hint: 'Acción', link: '/projects?new=1' },
  { icon: FilePlus2, title: 'Añadir documentos', hint: 'Acción', link: '/knowledge' },
  { icon: Workflow, title: 'Nueva automatización', hint: 'Acción', link: '/automation?new=1' },
  { icon: Compass, title: 'Command Center', hint: 'Sección', link: '/' },
  { icon: Users, title: 'Agents', hint: 'Sección', link: '/agents' },
  { icon: FolderKanban, title: 'Projects', hint: 'Sección', link: '/projects' },
  { icon: Activity, title: 'Activity', hint: 'Sección', link: '/activity' },
  { icon: Brain, title: 'Memoria', hint: 'Sección', link: '/knowledge?view=memory' },
  { icon: Settings, title: 'Settings', hint: 'Sección', link: '/settings' },
]
const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

export function SearchPalette({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState('')
  const [at, setAt] = useState(0)
  const term = useDebounced(text.trim(), 160)
  const { data, isFetching } = useApi<Found[]>(term.length > 1 ? query('/search', { q: term }) : null, { keep: true })
  const navigate = useNavigate()
  const dialog = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const entries = useMemo<Entry[]>(() => {
    const wanted = plain(text.trim())
    const actions = ACTIONS.filter((a) => plain(a.title).includes(wanted))
    if (wanted.length < 2) return actions
    const found = (data ?? []).map((f): Entry => {
      const [icon, hint] = KINDS[f.kind] ?? [Search, f.kind]
      return { icon, hint, title: f.title, link: f.link }
    })
    return [...found, ...actions]
  }, [text, data])

  useEffect(() => dialog.current?.showModal(), [])
  useEffect(() => setAt(0), [entries.length, text])
  useEffect(() => {
    list.current?.children[at]?.scrollIntoView({ block: 'nearest' })
  }, [at])

  const go = (entry?: Entry) => {
    if (!entry) return
    onClose()
    navigate(entry.link)
  }

  return (
    <dialog
      ref={dialog}
      className="modal palette"
      aria-label="Buscar en JARVIS"
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onMouseDown={(e) => e.target === dialog.current && onClose()}
    >
      <div className="palette-input">
        <Search />
        <input
          autoFocus
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Buscar proyectos, documentos, conversaciones…"
          role="combobox"
          aria-expanded
          aria-controls="palette-list"
          aria-activedescendant={entries[at] ? `palette-${at}` : undefined}
          onKeyDown={(e) => {
            const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
            if (step) {
              e.preventDefault()
              setAt((i) => (i + step + entries.length) % Math.max(entries.length, 1))
            } else if (e.key === 'Enter') go(entries[at])
          }}
        />
      </div>
      <div ref={list} id="palette-list" role="listbox" className="palette-list">
        {entries.map((entry, i) => (
          <button key={entry.link + entry.title} id={`palette-${i}`} type="button" role="option" aria-selected={i === at} className={cx('item', i === at && 'on')} onPointerMove={() => setAt(i)} onClick={() => go(entry)}>
            <entry.icon />
            <span className="grow clip">{entry.title}</span>
            <span className="small dim">{entry.hint}</span>
            {i === at && <CornerDownLeft size={15} />}
          </button>
        ))}
        {!entries.length && !isFetching && <p className="soft" style={{ padding: '14px 12px' }}>No hay nada con «{text}».</p>}
      </div>
    </dialog>
  )
}
