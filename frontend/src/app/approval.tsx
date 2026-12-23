import { Check, Clock, GlobeOff, ShieldAlert, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { refresh, useAgents, useSettings } from '../lib/data'
import { ago, bytes, plural } from '../lib/format'
import { LEVELS } from '../lib/labels'
import { attempt } from '../lib/store'
import type { Approval, Plan } from '../lib/types'
import { AgentFace, Button, cx, Input } from '../ui'

export function Diff({ text }: { text: string }) {
  return (
    <pre className="raw diff" tabIndex={0}>
      {text.split('\n').map((line, i) => (
        <span key={i} className={/^\+(?!\+\+)/.test(line) ? 'add' : /^-(?!--)/.test(line) ? 'del' : line.startsWith('@@') ? 'dim' : undefined}>
          {line || ' '}
          {'\n'}
        </span>
      ))}
    </pre>
  )
}

/** Antes de aprobar: si hay que investigar e internet está apagado, el equipo solo tiene tus documentos y lo que ya sabe el modelo. */
function Offline({ plan }: { plan: Plan }) {
  const { data: agents } = useAgents()
  const { data: settings } = useSettings()
  const searching = agents?.some((a) => a.tools.includes('web_search') && plan.tasks.some((t) => t.agent === a.id))
  if (!searching || !settings || settings.integrations.web) return null
  return (
    <p className="row small" style={{ alignItems: 'flex-start' }}>
      <GlobeOff size={16} style={{ marginTop: 2, color: 'var(--warm)' }} />
      <span>
        Internet está apagado: la investigación solo contará con tus documentos y con lo que ya sabe el modelo. Si quieres que busque fuera,{' '}
        <Link to="/settings?section=integrations" className="link">
          actívalo
        </Link>{' '}
        antes de aprobar.
      </span>
    </p>
  )
}

export function PlanView({ plan }: { plan: Plan }) {
  const { data: agents } = useAgents()
  return (
    <div className="stack">
      <p>{plan.summary}</p>
      <ol className="plan">
        {plan.tasks.map((task, i) => (
          <li key={i}>
            <AgentFace id={task.agent} size="s" />
            <div className="grow">
              <b>{task.title}</b>
              <p className="small soft">
                {agents?.find((a) => a.id === task.agent)?.name ?? task.agent} entrega: {task.deliverable}
                {task.depends_on.length > 0 && `. Después de ${task.depends_on.length > 1 ? 'las tareas' : 'la tarea'} ${task.depends_on.join(' y ')}`}
              </p>
            </div>
          </li>
        ))}
      </ol>
      <div>
        <p className="sub">Se dará por bueno si</p>
        <ul className="checks">
          {plan.success_criteria.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      </div>
    </div>
  )
}

const text = (value: unknown) => (typeof value === 'string' ? value : JSON.stringify(value, null, 2))

/** Lo que va a pasar, tal cual: el programa entero, el cambio exacto o la dirección completa. */
function Preview({ approval }: { approval: Approval }) {
  const { preview, args, title } = approval
  if (preview.plan)
    return (
      <>
        <Offline plan={preview.plan} />
        <PlanView plan={preview.plan} />
      </>
    )
  if (typeof preview.diff === 'string') return <Diff text={preview.diff} />
  const extra = Object.entries(preview).filter(([key, value]) => !['title', 'content', 'language', 'path'].includes(key) && value != null && value !== '')
  return (
    <>
      {typeof preview.content === 'string' && preview.content !== title && (
        <pre className="raw" tabIndex={0}>
          {preview.content}
        </pre>
      )}
      {typeof preview.size === 'number' ? (
        <p className="small soft">El archivo actual ocupa {bytes(preview.size)} y se sustituirá.</p>
      ) : (
        extra.map(([key, value]) => (
          <p key={key} className="small mono" style={{ wordBreak: 'break-all' }}>
            {text(value)}
          </p>
        ))
      )}
      {!preview.content && !extra.length && Object.keys(args).length > 0 && (
        <pre className="raw" tabIndex={0}>
          {text(args)}
        </pre>
      )}
    </>
  )
}

export function ApprovalCard({ approval, onDone, compact }: { approval: Approval; onDone?: () => void; compact?: boolean }) {
  const [note, setNote] = useState('')
  const [refusing, setRefusing] = useState(false)
  const { data: agents } = useAgents()
  const agent = agents?.find((a) => a.id === approval.agent_id)
  const isPlan = approval.kind === 'plan'

  const decide = async (approve: boolean, scope: 'once' | 'run' = 'once') => {
    const done = await attempt(api.post(`/approvals/${approval.id}`, { approve, scope, note: note.trim() }), approve ? 'Autorizado' : 'Denegado')
    await refresh('/approvals', '/overview', '/runs')
    if (done) onDone?.()
  }
  const link = approval.conversation_id ? `/chat/${approval.conversation_id}` : approval.run_id ? `/activity/${approval.run_id}` : null

  return (
    <article className="approval" aria-label={`Permiso: ${approval.title}`}>
      <header className="row" style={{ alignItems: 'flex-start', gap: 13 }}>
        <AgentFace id={approval.agent_id ?? 'jarvis'} activity={{ state: 'waiting' }} />
        <div className="grow">
          <h3>{approval.title}</h3>
          <p className="small soft">
            {agent?.name ?? 'Automatización'}
            {approval.run_title && !isPlan && (
              <>
                {' en '}
                {link && !compact ? (
                  <Link to={link} className="link">
                    {approval.run_title}
                  </Link>
                ) : (
                  approval.run_title
                )}
              </>
            )}
          </p>
        </div>
      </header>
      {!isPlan && approval.reason && approval.reason !== approval.title && (
        <p className="row small" style={{ alignItems: 'flex-start' }}>
          <ShieldAlert size={16} style={{ marginTop: 2, color: 'var(--warm)' }} />
          <span>
            {approval.kind === 'tool' && !approval.reason.startsWith('Nivel') && <b>Nivel {approval.level}, {LEVELS[approval.level]?.toLowerCase()}. </b>}
            {approval.reason}
          </span>
        </p>
      )}
      <Preview approval={approval} />
      {refusing && (
        <Input autoFocus value={note} onChange={(e) => setNote(e.target.value)} placeholder="Motivo o indicación para el agente (opcional)" aria-label="Motivo" onKeyDown={(e) => e.key === 'Enter' && decide(false)} />
      )}
      <footer className="row wrap">
        {refusing ? (
          <>
            <Button variant="danger" icon={X} onClick={() => decide(false)}>
              {isPlan ? 'Rechazar plan' : 'Denegar'}
            </Button>
            <Button variant="ghost" onClick={() => setRefusing(false)}>
              Volver
            </Button>
          </>
        ) : (
          <>
            <Button variant="warm" icon={Check} onClick={() => decide(true)}>
              {isPlan ? 'Aprobar plan' : 'Permitir'}
            </Button>
            {approval.scopes.includes('run') && (
              <Button onClick={() => decide(true, 'run')} title={`No volverá a preguntar por esta herramienta${approval.preview?.target ? ` para ${approval.preview.target}` : ''} hasta que termine este trabajo`}>
                {approval.run_kind === 'mission' ? 'Permitir en toda la misión' : 'Permitir hasta que termine'}
              </Button>
            )}
            <Button variant="ghost" onClick={() => setRefusing(true)}>
              {isPlan ? 'Rechazar' : 'Denegar'}
            </Button>
          </>
        )}
        <span className={cx('small dim row push')} style={{ gap: 6 }} title="Si no respondes, se deniega">
          <Clock size={14} /> caduca {ago(approval.expires_at)}
        </span>
      </footer>
    </article>
  )
}

export function ApprovalList({ items, onEmpty }: { items: Approval[]; onEmpty?: () => void }) {
  if (!items.length) return null
  return (
    <div className="stack" aria-label={plural(items.length, 'decisión pendiente', 'decisiones pendientes')}>
      {items.map((a) => (
        <ApprovalCard key={a.id} approval={a} onDone={items.length === 1 ? onEmpty : undefined} />
      ))}
    </div>
  )
}
