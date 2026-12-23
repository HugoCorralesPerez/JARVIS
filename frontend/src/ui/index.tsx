import type { UseQueryResult } from '@tanstack/react-query'
import {
  Bot,
  Braces,
  ChartColumn,
  Check,
  CircleAlert,
  CircleCheck,
  Compass,
  Info,
  ListChecks,
  LoaderCircle,
  type LucideIcon,
  Orbit,
  RotateCw,
  ScanSearch,
  Search,
  Telescope,
  TriangleAlert,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import {
  type ComponentProps,
  type CSSProperties,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { useNavigate } from 'react-router'
import { create } from 'zustand'
import type { Tone } from '../lib/labels'
import { reason, useLive, useToasts } from '../lib/store'
import type { Activity, Level } from '../lib/types'

export const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(' ')

/* ── Botones ───────────────────────────────────────────────────────── */
type Click = (event: React.MouseEvent<HTMLButtonElement>) => unknown

/** Si la acción devuelve una promesa, el botón queda ocupado hasta que termina: no hay dobles envíos. */
function usePending(onClick?: Click): [boolean, Click] {
  const [pending, setPending] = useState(false)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => void (alive.current = false)
  }, [])
  return [
    pending,
    (event) => {
      const result = onClick?.(event)
      if (result instanceof Promise) {
        setPending(true)
        void result.finally(() => alive.current && setPending(false))
      }
    },
  ]
}

interface ButtonProps extends Omit<ComponentProps<'button'>, 'onClick'> {
  variant?: 'primary' | 'warm' | 'ghost' | 'danger'
  size?: 's' | 'l'
  icon?: LucideIcon
  busy?: boolean
  onClick?: Click
}
export function Button({ variant, size, icon: Icon, busy, className, children, onClick, disabled, type = 'button', ...rest }: ButtonProps) {
  const [pending, click] = usePending(onClick)
  const working = busy || pending
  return (
    <button {...rest} type={type} className={cx('btn', variant, size, className)} disabled={disabled || working} onClick={click} aria-busy={working || undefined}>
      {working ? <LoaderCircle className="spin" /> : Icon && <Icon />}
      {children}
    </button>
  )
}

interface IconButtonProps extends Omit<ComponentProps<'button'>, 'onClick'> {
  icon: LucideIcon
  label: string
  size?: 's'
  onClick?: Click
}
export function IconButton({ icon: Icon, label, size, className, onClick, disabled, children, ...rest }: IconButtonProps) {
  const [pending, click] = usePending(onClick)
  return (
    <button {...rest} type="button" className={cx('icon-btn', size, className)} aria-label={label} title={label} disabled={disabled || pending} onClick={click}>
      {pending ? <LoaderCircle className="spin" /> : <Icon />}
      {children}
    </button>
  )
}

/* ── Identidad ─────────────────────────────────────────────────────── */
export const Logo = (props: ComponentProps<'svg'>) => (
  <svg viewBox="0 0 64 64" aria-hidden {...props}>
    <defs>
      <linearGradient id="logo" x1="8" y1="56" x2="56" y2="8" gradientUnits="userSpaceOnUse">
        <stop stopColor="#00f0ff" />
        <stop offset=".5" stopColor="#7a4dff" />
        <stop offset="1" stopColor="#ff006e" />
      </linearGradient>
    </defs>
    <path d="M52 32a20 20 0 1 1-10-17.3" fill="none" stroke="url(#logo)" strokeWidth="8" strokeLinecap="round" />
    <circle cx="32" cy="32" r="6.5" fill="#f5f2ff" />
  </svg>
)

const FACES: Record<string, LucideIcon> = {
  jarvis: Orbit,
  researcher: Telescope,
  coder: Braces,
  analyst: ChartColumn,
  strategist: Compass,
  manager: ListChecks,
  auditor: ScanSearch,
}
export function AgentFace({ id, size, activity, enabled = true }: { id: string; size?: 's' | 'l'; activity?: Activity; enabled?: boolean }) {
  const Icon = FACES[id] ?? Bot
  return (
    <span className={cx('agent-face', size, activity?.state, !enabled && 'off')} aria-hidden>
      <Icon />
    </span>
  )
}

const IDLE: Activity = { state: 'idle' }
/** Lo que hace un agente ahora mismo: la conexión en directo manda sobre lo último que se consultó. */
export const useActivity = (id: string, known?: Activity) => useLive((s) => s.activity[id] ?? known ?? IDLE)

/* ── Estados ───────────────────────────────────────────────────────── */
export const Dot = ({ tone = 'idle' }: { tone?: Tone }) => <i className={cx('dot', tone)} aria-hidden />
export function Status({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={cx('chip', (tone === 'warm' || tone === 'cold' || tone === 'bad') && tone)}>
      <Dot tone={tone} />
      {children}
    </span>
  )
}

const NOTES = { info: Info, warm: CircleAlert, bad: TriangleAlert, good: CircleCheck, caution: TriangleAlert }
export function Note({ tone = 'info', children }: { tone?: keyof typeof NOTES; children: ReactNode }) {
  const Icon = NOTES[tone]
  return (
    <div className={cx('note', tone)} role={tone === 'bad' ? 'alert' : undefined}>
      <Icon />
      <div className="grow">{children}</div>
    </div>
  )
}

/** Lista de comprobaciones: lo que está bien y lo que falta. Si se puede ir a arreglarlo, cada línea es un botón. */
export function Checks({ items, onPick }: { items: { text: string; ok: boolean; detail?: string }[]; onPick?: (index: number) => void }) {
  return (
    <ul className="verdicts">
      {items.map((item, i) => {
        const Icon = item.ok ? CircleCheck : TriangleAlert
        const body = (
          <>
            <Icon className={item.ok ? 'good' : 'caution'} />
            <span className="grow">
              {item.text}
              {item.detail && <small className="dim">{item.detail}</small>}
            </span>
          </>
        )
        return (
          <li key={i}>
            {onPick && !item.ok ? (
              <button type="button" onClick={() => onPick(i)}>
                {body}
              </button>
            ) : (
              <div>{body}</div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function Empty({ title, big, page, children }: { title: string; big?: boolean; page?: boolean; children?: ReactNode }) {
  const Title = page ? 'h1' : 'h3'
  return (
    <div className={cx('empty', big && 'big')}>
      <Title>{title}</Title>
      {children}
    </div>
  )
}

export const Bones = ({ rows = 3, height = 46 }: { rows?: number; height?: number }) => (
  <div className="stack" style={{ gap: 10 }} aria-busy aria-label="Cargando">
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className="bone" style={{ height, opacity: 1 - i / (rows + 1) }} />
    ))}
  </div>
)

/** Las tres caras de cualquier dato: cargando, con error (y cómo reintentar) y listo. */
export function Load<T>({ of, rows, height, children }: { of: UseQueryResult<T>; rows?: number; height?: number; children: (data: T) => ReactNode }) {
  if (of.data !== undefined) return <>{children(of.data)}</>
  if (of.isError)
    return (
      <Note tone="bad">
        <p>{reason(of.error)}</p>
        <Button size="s" icon={RotateCw} onClick={() => of.refetch()} style={{ marginTop: 10 }}>
          Reintentar
        </Button>
      </Note>
    )
  return <Bones rows={rows} height={height} />
}

/* ── Formularios ───────────────────────────────────────────────────── */
export function Field({ label, hint, error, group, children }: { label: string; hint?: ReactNode; error?: string | null; group?: boolean; children: ReactNode }) {
  const Tag = group ? 'div' : 'label'
  return (
    <Tag className="field" {...(group && { role: 'group', 'aria-label': label })}>
      <span className="label">{label}</span>
      {children}
      {error ? <small className="bad">{error}</small> : hint && <small>{hint}</small>}
    </Tag>
  )
}

export const Input = ({ className, ...rest }: ComponentProps<'input'>) => <input {...rest} className={cx('input', className)} />
export const Area = ({ className, ...rest }: ComponentProps<'textarea'>) => <textarea rows={3} {...rest} className={cx('input', className)} />

export type Option = { value: string; label: string; disabled?: boolean }
interface SelectProps extends Omit<ComponentProps<'select'>, 'onChange' | 'value'> {
  value: string
  onChange: (value: string) => void
  options: readonly Option[]
}
export const Select = ({ options, value, onChange, className, ...rest }: SelectProps) => (
  <select {...rest} className={cx('input', className)} value={value} onChange={(e) => onChange(e.target.value)}>
    {options.map((o) => (
      <option key={o.value} value={o.value} disabled={o.disabled}>
        {o.label}
      </option>
    ))}
  </select>
)

export function SearchBox({ value, onChange, label, ...rest }: Omit<ComponentProps<'input'>, 'onChange'> & { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <div className="search grow">
      <Search />
      <Input {...rest} type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={label} aria-label={label} />
    </div>
  )
}

/** Guarda al salir del campo o con Intro: no hay botón de guardar que olvidar. */
export function Draft({ value, onSave, multiline, ...rest }: { value: string; onSave: (v: string) => unknown; multiline?: boolean } & Omit<ComponentProps<'input'>, 'value' | 'onChange' | 'onBlur'>) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  const commit = () => text !== value && onSave(text)
  const shared = {
    value: text,
    onBlur: commit,
    onChange: (e: React.ChangeEvent<HTMLInputElement & HTMLTextAreaElement>) => setText(e.target.value),
    onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
      if (e.key === 'Enter' && (!multiline || e.metaKey)) (e.target as HTMLElement).blur()
    },
  }
  return multiline ? <Area {...(rest as ComponentProps<'textarea'>)} {...shared} /> : <Input {...rest} {...shared} />
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (value: boolean) => unknown; label: string; disabled?: boolean }) {
  const [pending, click] = usePending(() => onChange(!checked))
  return <button type="button" role="switch" className="switch" aria-checked={checked} aria-label={label} disabled={disabled || pending} onClick={click} />
}

export function Setting({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="setting">
      <div>
        <b>{title}</b>
        {hint && <small>{hint}</small>}
      </div>
      {children}
    </div>
  )
}

interface SegmentedProps<T extends string> {
  value: T
  onChange: (value: T) => void
  options: readonly { value: T; label: string; icon?: LucideIcon; count?: number }[]
  label: string
  size?: 's'
  tabs?: boolean
}
export function Segmented<T extends string>({ value, onChange, options, label, size, tabs }: SegmentedProps<T>) {
  const id = useId()
  const move = (event: React.KeyboardEvent, index: number) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
    if (!step) return
    event.preventDefault()
    const next = (index + step + options.length) % options.length
    onChange(options[next]!.value)
    ;(event.currentTarget.parentElement!.children[next] as HTMLElement).focus()
  }
  return (
    <div className={cx('segmented', size)} role={tabs ? 'tablist' : 'radiogroup'} aria-label={label}>
      {options.map((option, index) => {
        const on = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            role={tabs ? 'tab' : 'radio'}
            {...(tabs ? { 'aria-selected': on } : { 'aria-checked': on })}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(option.value)}
            onKeyDown={(e) => move(e, index)}
          >
            {on && <motion.span layoutId={id} className="mark" transition={{ type: 'spring', stiffness: 480, damping: 34 }} />}
            {option.icon && <option.icon />}
            {option.label}
            {!!option.count && <span className="dim num">{option.count}</span>}
          </button>
        )
      })}
    </div>
  )
}

/* ── Capas ─────────────────────────────────────────────────────────── */
interface LayerProps {
  title: ReactNode
  onClose: () => void
  children: ReactNode
  foot?: ReactNode
  width?: number
  kind?: 'modal' | 'drawer'
  onSubmit?: () => unknown
  head?: ReactNode
}
/** Diálogo nativo: el navegador se ocupa del foco, de Escape y de bloquear lo que queda detrás. */
export function Layer({ title, onClose, children, foot, width, kind = 'modal', onSubmit, head }: LayerProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const heading = useId()
  useEffect(() => {
    const dialog = ref.current!
    if (!dialog.open) dialog.showModal()
    // En un formulario se empieza a escribir directamente; en lo demás, el foco no señala «Cerrar».
    const first = dialog.querySelector<HTMLElement>('form .layer-body :is(input, textarea, select):not(:disabled)')
    if (!dialog.querySelector('.layer-body :focus')) (first ?? dialog).focus({ preventScroll: true })
    return () => dialog.close()
  }, [])
  const body = (
    <>
      <div className="layer-body">{children}</div>
      {foot && <div className="layer-foot">{foot}</div>}
    </>
  )
  return (
    <dialog
      ref={ref}
      tabIndex={-1}
      className={kind}
      aria-labelledby={heading}
      style={width ? ({ '--w': `${width}px` } as CSSProperties) : undefined}
      onCancel={(e) => {
        if (e.target !== ref.current) return
        e.preventDefault()
        onClose()
      }}
      // Pulsar fuera cierra, pero no si el gesto empezó dentro (al seleccionar texto, por ejemplo).
      onMouseDown={(e) => e.target === ref.current && onClose()}
    >
      <header className="layer-head">
        <h2 id={heading} className="grow">
          {title}
        </h2>
        {head}
        <IconButton icon={X} label="Cerrar" onClick={onClose} />
      </header>
      {onSubmit ? (
        <form
          style={{ display: 'contents' }}
          onSubmit={(e) => {
            e.preventDefault()
            void onSubmit()
          }}
        >
          {body}
        </form>
      ) : (
        body
      )}
    </dialog>
  )
}

interface PopoverProps {
  trigger: (props: { 'aria-expanded': boolean; 'aria-haspopup': 'true'; onClick: () => void }) => ReactNode
  children: (close: () => void) => ReactNode
  align?: 'left' | 'right'
  up?: boolean
  width?: number
}
export function Popover({ trigger, children, align = 'right', up, width }: PopoverProps) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLSpanElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(box, open, close)
  return (
    <span ref={box} style={{ position: 'relative', display: 'inline-flex' }}>
      {trigger({ 'aria-expanded': open, 'aria-haspopup': 'true', onClick: () => setOpen((o) => !o) })}
      {open && (
        <span className="pop" style={{ [align]: 0, [up ? 'bottom' : 'top']: 'calc(100% + 8px)', width, '--from': `${up ? 'bottom' : 'top'} ${align}` } as CSSProperties}>
          {children(close)}
        </span>
      )}
    </span>
  )
}

export function useDismiss(box: RefObject<HTMLElement | null>, open: boolean, close: () => void) {
  useEffect(() => {
    if (!open) return
    const press = (e: PointerEvent) => !box.current?.contains(e.target as Node) && close()
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      close()
    }
    document.addEventListener('pointerdown', press)
    document.addEventListener('keydown', key, true)
    return () => {
      document.removeEventListener('pointerdown', press)
      document.removeEventListener('keydown', key, true)
    }
  }, [open, close, box])
}

export function Item({ icon: Icon, danger, on, children, ...rest }: ComponentProps<'button'> & { icon?: LucideIcon; danger?: boolean; on?: boolean }) {
  return (
    <button type="button" {...rest} className={cx('item', danger && 'danger')}>
      {Icon && <Icon />}
      <span className="grow">{children}</span>
      {on && <Check />}
    </button>
  )
}

/* ── Confirmaciones ────────────────────────────────────────────────── */
interface Question {
  title: string
  body?: ReactNode
  action: string
  danger?: boolean
  answer: (yes: boolean) => void
}
const useQuestion = create<{ current: Question | null }>(() => ({ current: null }))
export const confirm = (question: Omit<Question, 'answer'>) =>
  new Promise<boolean>((resolve) => useQuestion.setState({ current: { ...question, answer: resolve } }))

export function ConfirmHost() {
  const question = useQuestion((s) => s.current)
  if (!question) return null
  const answer = (yes: boolean) => {
    useQuestion.setState({ current: null })
    question.answer(yes)
  }
  return (
    <Layer
      title={question.title}
      width={460}
      onClose={() => answer(false)}
      foot={
        <>
          <Button variant="ghost" onClick={() => answer(false)}>
            Cancelar
          </Button>
          <Button variant={question.danger ? 'danger' : 'primary'} autoFocus onClick={() => answer(true)}>
            {question.action}
          </Button>
        </>
      }
    >
      <div className="soft">{question.body}</div>
    </Layer>
  )
}

/* ── Avisos ────────────────────────────────────────────────────────── */
const TONES: Record<Level, [LucideIcon, string]> = {
  success: [CircleCheck, 'var(--good)'],
  info: [Info, 'var(--cold)'],
  warning: [CircleAlert, 'var(--warm)'],
  error: [TriangleAlert, 'var(--bad)'],
}
export function Toasts() {
  const { items, remove } = useToasts()
  const navigate = useNavigate()
  const ref = useRef<HTMLDivElement>(null)
  const newest = items.at(-1)?.id
  // Se vuelve a colocar encima de todo con cada aviso: un diálogo abierto no debe taparlo.
  useLayoutEffect(() => {
    const box = ref.current
    if (!box || !newest) return
    if (box.matches(':popover-open')) box.hidePopover()
    box.showPopover()
  }, [newest])
  return (
    <div ref={ref} className="toasts" popover="manual" role="status" aria-live="polite">
      {items.map((t) => {
        const [Icon, color] = TONES[t.level] ?? TONES.info
        return (
          <motion.div key={t.id} className="toast" initial={{ opacity: 0, y: 24, scale: 0.94 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ type: 'spring', stiffness: 420, damping: 28 }}>
            <Icon style={{ color }} />
            <button
              type="button"
              className="grow"
              disabled={!t.link}
              onClick={() => {
                navigate(t.link!)
                remove(t.id)
              }}
            >
              <b className="clip-2">{t.text}</b>
              {t.detail && <p className="clip-2">{t.detail}</p>}
            </button>
            <IconButton icon={X} label="Cerrar aviso" size="s" onClick={() => remove(t.id)} />
          </motion.div>
        )
      })}
    </div>
  )
}

/* ── Varios ────────────────────────────────────────────────────────── */
export function Meter({ value, tone, label }: { value: number; tone?: 'caution' | 'bad'; label: string }) {
  const percent = Math.max(0, Math.min(100, value))
  return (
    <div className={cx('meter', tone)} role="meter" aria-valuenow={Math.round(percent)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <i style={{ width: `${percent}%` }} />
    </div>
  )
}

export function Panel({ title, extra, children, className, ...rest }: { title?: ReactNode; extra?: ReactNode } & Omit<ComponentProps<'section'>, 'title'>) {
  return (
    <section {...rest} className={cx('panel', className)}>
      {(title || extra) && (
        <header className="panel-head">
          <h2 className="grow clip">{title}</h2>
          {extra}
        </header>
      )}
      {children}
    </section>
  )
}

export function PageHead({ title, children, about, back }: { title: ReactNode; children?: ReactNode; about?: ReactNode; back?: ReactNode }) {
  return (
    <header className="page-head">
      <div className="page-title">
        {back}
        <h1 className="display">{title}</h1>
      </div>
      {about && <p>{about}</p>}
      {children && <div className="page-actions">{children}</div>}
    </header>
  )
}

export function useDebounced<T>(value: T, wait = 220): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), wait)
    return () => clearTimeout(timer)
  }, [value, wait])
  return settled
}

/** Repinta cada cierto tiempo lo que depende de la hora («hace 3 minutos»). */
export function useNow(every = 30_000) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every)
    return () => clearInterval(timer)
  }, [every])
  return now
}

export async function copy(text: string) {
  await navigator.clipboard.writeText(text)
}
