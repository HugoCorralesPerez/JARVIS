import { Activity, Bell, BookOpen, Compass, FolderKanban, Hand, MessageCircle, Search, Settings, Users, Workflow } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect } from 'react'
import { isRouteErrorResponse, Link, NavLink, Outlet, useLocation, useRouteError, useSearchParams } from 'react-router'
import { useApi, useOverview } from '../lib/data'
import { roleName } from '../lib/labels'
import { openInbox, openSearch, useLive, useSurface } from '../lib/store'
import type { Agent, Models, Overview } from '../lib/types'
import { Button, ConfirmHost, cx, Dot, Empty, IconButton, Logo, PageHead, Toasts } from '../ui'
import { Inbox } from './inbox'
import { SearchPalette } from './search'

export interface Mood {
  offline: boolean
  needs: number
  working: string[]
}

/** El estado del sistema en tres palabras. De aquí salen la aurora, el titular del inicio y el título de la ventana. */
export function useMood(overview?: Overview): Mood {
  const { link, activity, model } = useLive()
  const working = Object.entries(activity).flatMap(([id, a]) => (a.state === 'thinking' || a.state === 'tool' ? [id] : []))
  if (!working.length && model?.role.startsWith('agent:')) working.push(model.role.slice(6))
  return { offline: link === 'offline', needs: overview?.approvals.length ?? 0, working }
}

const SECTIONS = [
  { to: '/', name: 'Command Center', icon: Compass },
  { to: '/chat', name: 'Chat', icon: MessageCircle },
  { to: '/agents', name: 'Agents', icon: Users },
  { to: '/projects', name: 'Projects', icon: FolderKanban },
  { to: '/automation', name: 'Automation', icon: Workflow },
  { to: '/knowledge', name: 'Knowledge', icon: BookOpen },
  { to: '/activity', name: 'Activity', icon: Activity },
  { to: '/settings', name: 'Settings', icon: Settings },
]

type Mark = { n: number; tone?: 'cold' | 'warm' | 'bad'; what: string } | null
function marks(o: Overview | undefined, working: number): Record<string, Mark> {
  if (!o) return {}
  const mark = (n: number, what: string, tone?: 'cold' | 'warm' | 'bad'): Mark => (n ? { n, what, tone } : null)
  return {
    '/agents': mark(working, 'trabajando', 'cold'),
    '/projects': mark(o.tasks.overdue, 'tareas vencidas', 'bad'),
    '/automation': mark(o.automations.running, 'en marcha', 'cold') ?? mark(o.automations.failed_day, 'fallidas hoy', 'bad'),
    '/knowledge': mark(o.memory.attention, 'recuerdos por revisar', 'warm') ?? mark(o.knowledge.processing, 'procesándose', 'cold'),
    '/activity': mark(o.runs.filter((r) => r.kind !== 'chat').length, 'misiones abiertas'),
  }
}

export function Shell() {
  const { data: overview } = useOverview()
  const mood = useMood(overview)
  const surface = useSurface()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const labels = marks(overview, mood.working.length)

  useEffect(() => {
    document.documentElement.dataset.mood = mood.offline ? 'offline' : cx(mood.working.length > 0 && 'working', mood.needs > 0 && 'needs') || 'calm'
    document.title = mood.needs ? `(${mood.needs}) JARVIS` : 'JARVIS'
  }, [mood.offline, mood.needs, mood.working.length])

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        useSurface.setState((s) => ({ search: !s.search }))
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])

  // Los avisos enlazan con «?approvals=1» para abrir la bandeja desde cualquier sitio.
  useEffect(() => {
    if (!params.has('approvals')) return
    openInbox()
    params.delete('approvals')
    setParams(params, { replace: true })
  }, [params, setParams])

  return (
    <>
      <div className="sky" aria-hidden>
        <i className="violet" />
        <i className="cyan" />
        <i className="rose" />
      </div>
      <div className="shell">
        <nav className="rail" aria-label="Secciones">
          <Link to="/" className="brand display" aria-label="JARVIS, inicio">
            <Logo />
            <span>JARVIS</span>
          </Link>
          <div className="nav">
            {SECTIONS.map(({ to, name, icon: Icon }) => {
              const mark = labels[to]
              return (
                <NavLink key={to} to={to} end={to === '/'} title={name}>
                  {({ isActive }) => (
                    <>
                      {isActive && <motion.span layoutId="nav" className="nav-mark" transition={{ type: 'spring', stiffness: 420, damping: 34 }} />}
                      <Icon />
                      <span>{name}</span>
                      {mark && (
                        <span className={cx('badge num', mark.tone)} title={`${mark.n} ${mark.what}`}>
                          {mark.n}
                          <span className="sr">{mark.what}</span>
                        </span>
                      )}
                    </>
                  )}
                </NavLink>
              )
            })}
          </div>
          <Engine />
        </nav>
        <main>
          <div className="topline">
            {mood.needs > 0 && (
              <button type="button" className="decide" onClick={openInbox}>
                <Hand size={18} />
                <b className="num">{mood.needs}</b>
                <span style={{ marginLeft: -4 }}>{mood.needs === 1 ? 'decisión' : 'decisiones'}</span>
              </button>
            )}
            <IconButton icon={Search} label="Buscar (⌘K)" className="glass" onClick={openSearch} />
            <IconButton icon={Bell} label={overview?.unread ? `Avisos: ${overview.unread} sin leer` : 'Avisos'} className="glass bell" onClick={openInbox}>
              {!!overview?.unread && <Dot tone="cold" />}
            </IconButton>
          </div>
          <motion.div
            key={location.pathname.split('/')[1]}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ type: 'spring', stiffness: 260, damping: 30 }}
          >
            <Outlet />
          </motion.div>
        </main>
      </div>
      {surface.inbox && <Inbox onClose={() => useSurface.setState({ inbox: false })} />}
      {surface.search && <SearchPalette onClose={() => useSurface.setState({ search: false })} />}
      <ConfirmHost />
      <Toasts />
    </>
  )
}

/** Qué modelo hay y qué hace: lo primero que se mira cuando algo va lento. */
function Engine() {
  const { data: models } = useApi<Models>('/models')
  const { data: agents } = useApi<Agent[]>('/agents')
  const { link, model } = useLive()
  if (!models) return null
  const local = models.providers.find((p) => p.local)
  const missing = !models.installed.some((m) => m.name === models.assignments[0]?.model)
  const download = models.downloads.find((d) => d.status === 'downloading')
  const name = (id: string) => models.catalog.find((m) => m.name === id)?.title ?? id
  const [tone, title, detail] =
    link === 'offline'
      ? (['bad', 'Sin conexión', 'Reintentando…'] as const)
      : download
        ? (['cold', 'Descargando modelo', `${name(download.model)}, ${Math.floor((download.done / Math.max(1, download.total)) * 100)} %`] as const)
        : !local?.ok
          ? (['bad', 'Motor de modelos parado', 'Ver cómo arreglarlo'] as const)
          : missing
            ? (['caution', 'Falta el modelo', 'Ver cómo descargarlo'] as const)
            : model
              ? (['cold', name(model.model), roleName(model.role, agents)] as const)
              : (['good', name(models.assignments[0]!.model!), 'Listo'] as const)
  return (
    <div className="rail-foot">
      <Link to="/settings?section=models" className="engine">
        <span className="row" style={{ gap: 8 }}>
          <Dot tone={tone} />
          <b className="clip">{title}</b>
        </span>
        <span className="dim clip">{detail}</span>
      </Link>
    </div>
  )
}

export function NotFound() {
  return (
    <div className="stage">
      <Empty title="Aquí no hay nada" big page>
        <p>La página que buscas no existe o se ha eliminado.</p>
        <Link to="/" className="btn">
          Volver al inicio
        </Link>
      </Empty>
    </div>
  )
}

/** Si una pantalla falla, el resto de JARVIS sigue funcionando y se puede volver. */
export function Broken() {
  const error = useRouteError()
  const text = isRouteErrorResponse(error) ? `${error.status} ${error.statusText}` : error instanceof Error ? error.message : String(error)
  return (
    <div className="stage">
      <PageHead title="Esta pantalla ha fallado" about="Tus datos están a salvo: el fallo es solo de la interfaz." />
      <pre className="raw">{text}</pre>
      <div className="row" style={{ marginTop: 18 }}>
        <Button variant="primary" onClick={() => location.reload()}>
          Recargar
        </Button>
        <a className="btn ghost" href="/">
          Ir al inicio
        </a>
      </div>
    </div>
  )
}
