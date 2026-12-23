import { CirclePlay, History, Plus, Sparkles, Trash2, Workflow } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { ago, between, plural } from '../lib/format'
import { attempt } from '../lib/store'
import type { Automation as Flow, AutomationDetail, AutomationRun, Project, Sensitive, Tool } from '../lib/types'
import { Area, Button, confirm, cx, Empty, IconButton, Layer, Load, PageHead, Panel, Segmented, Status, Switch, useNow } from '../ui'
import { AUTOMATION_STATUS, EnableDialog, toggle } from './automation-parts'
import { BLOCKS, type Catalog, type FlowInfo, isTrigger, readable, summary } from './flow-blocks'

export function Automation() {
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'runs' ? 'runs' : 'flows'
  const flows = useApi<Flow[]>('/automations')
  const navigate = useNavigate()
  const now = useNow()
  const active = flows.data?.filter((f) => f.enabled) ?? []
  const next = active.filter((f) => f.next_run_at).sort((a, b) => a.next_run_at!.localeCompare(b.next_run_at!))[0]
  const blank = async () => {
    const graph = { nodes: [{ id: 'n1', type: 'trigger.manual', label: '', position: { x: 0, y: 0 }, config: {} }], edges: [] }
    const made = await attempt(api.post<Flow>('/automations', { name: 'Flujo sin título', graph }))
    if (made) navigate(`/automation/${made.id}`)
  }
  return (
    <div className="stage">
      <PageHead
        title="Automation"
        about={
          active.length
            ? `${plural(active.length, 'flujo activo', 'flujos activos')}.${next ? ` El próximo, «${next.name}», ${ago(next.next_run_at, now)}.` : ''}`
            : 'Cuando ocurra algo, JARVIS hace lo que tú decidas. Ningún flujo está activo ahora.'
        }
      >
        <Button icon={Plus} onClick={blank}>
          En blanco
        </Button>
        <Button variant="primary" icon={Sparkles} onClick={() => setParams({ new: '1' }, { replace: true })}>
          Describir un flujo
        </Button>
      </PageHead>
      <div style={{ marginBottom: 20 }}>
        <Segmented tabs label="Vista" value={view} onChange={(v) => setParams(v === 'runs' ? { view: v } : {}, { replace: true })} options={[{ value: 'flows', label: 'Flujos', icon: Workflow }, { value: 'runs', label: 'Historial', icon: History }]} />
      </div>
      {view === 'flows' ? <Flows flows={flows} /> : <Runs />}
      {params.get('new') && <Describe onClose={() => setParams({}, { replace: true })} />}
    </div>
  )
}

function useFlowInfo(): FlowInfo & { catalog?: Catalog } {
  const { data: catalog } = useApi<Catalog>('/automations/catalog')
  const { data: tools } = useApi<Tool[]>('/tools')
  const { data: projects } = useApi<Project[]>('/projects')
  const { data: agents } = useAgents()
  return { agents: agents ?? [], tools: tools ?? [], projects: projects ?? [], events: catalog?.events ?? [], catalog }
}

/** Cuándo empieza y qué hace, en una línea. */
function Steps({ flow, info }: { flow: { graph: Flow['graph'] }; info: FlowInfo }) {
  return (
    <span className="steps-line" aria-hidden>
      {flow.graph.nodes.slice(0, 7).map((n) => {
        const Icon = BLOCKS[n.type]?.icon ?? Workflow
        return (
          <span key={n.id} className={cx('block-icon', isTrigger(n.type) ? 'trigger' : n.type.startsWith('logic.') ? 'logic' : 'action')} title={n.label || readable(summary(n.type, n.config, info))}>
            <Icon size={16} />
          </span>
        )
      })}
      {flow.graph.nodes.length > 7 && <span className="small dim">+{flow.graph.nodes.length - 7}</span>}
    </span>
  )
}

/** Un recordatorio que ya avisó, o que llegó a su final: queda el historial, pero no estorba entre los flujos vivos. */
const fulfilled = (f: Flow, now: number) => {
  const triggers = f.graph.nodes.filter((n) => isTrigger(n.type))
  const end = (n: (typeof triggers)[number]) => (n.type === 'trigger.once' ? n.config.at : n.type === 'trigger.schedule' ? n.config.until : '')
  return !f.enabled && !!f.last_run_at && triggers.every((n) => end(n) && new Date(end(n)).getTime() <= now)
}

function Flows({ flows }: { flows: ReturnType<typeof useApi<Flow[]>> }) {
  const info = useFlowInfo()
  const [asking, setAsking] = useState<{ flow: Flow; sensitive: Sensitive[] } | null>(null)
  const navigate = useNavigate()
  const now = useNow()
  const turn = async (flow: Flow, on: boolean) => {
    const detail = on ? await attempt(api.get<AutomationDetail>(`/automations/${flow.id}`)) : { ...flow, problems: [], sensitive: [] }
    if (detail) await toggle(detail, on, (sensitive) => setAsking({ flow, sensitive }))
  }
  const run = async (flow: Flow) => {
    const started = await attempt(api.post<{ id: string }>(`/automations/${flow.id}/run`, {}))
    if (started) navigate(`/automation/${flow.id}?run=${started.id}`)
  }
  const use = async (template: string) => {
    const made = await attempt(api.post<Flow>(`/automations/library/${template}`))
    if (made) navigate(`/automation/${made.id}`)
  }
  const clean = async (done: Flow[]) => {
    const title = `¿Eliminar ${plural(done.length, 'recordatorio cumplido', 'recordatorios cumplidos')}?`
    if (!(await confirm({ title, body: 'Son avisos que ya se dieron. También se borra su historial de ejecuciones.', action: 'Eliminar', danger: true }))) return
    await attempt(Promise.all(done.map((f) => api.delete(`/automations/${f.id}`))))
    refresh('/automations')
  }
  const line = (f: Flow) => {
    const trigger = f.graph.nodes.find((n) => isTrigger(n.type))
    return (
      <div key={f.id} className="line flow-line">
        <Switch checked={f.enabled} label={`${f.name} activada`} onChange={(on) => turn(f, on)} />
        <Link to={`/automation/${f.id}`} className="grow">
          <b className="clip" style={{ display: 'block', fontWeight: 580 }}>
            {f.name}
          </b>
          <span className="small soft clip" style={{ display: 'block' }}>
            {trigger ? summary(trigger.type, trigger.config, info) || 'Falta elegir cuándo' : 'Sin disparador'}
            {f.enabled && f.next_run_at ? `, ${trigger?.type === 'trigger.once' ? '' : 'próxima '}${ago(f.next_run_at, now)}` : ''}
          </span>
        </Link>
        <Steps flow={f} info={info} />
        <span className="flow-last small">
          {f.last_run_at ? (
            <>
              <Status tone={AUTOMATION_STATUS[f.last_status ?? '']?.tone ?? 'idle'}>{AUTOMATION_STATUS[f.last_status ?? '']?.name ?? 'Ejecutada'}</Status>
              <span className="dim">{ago(f.last_run_at, now)}</span>
            </>
          ) : (
            <span className="dim">Sin ejecutar</span>
          )}
        </span>
        <IconButton icon={CirclePlay} label={`Ejecutar ${f.name} ahora`} onClick={() => run(f)} />
      </div>
    )
  }
  const done = flows.data?.filter((f) => fulfilled(f, now)) ?? []
  return (
    <div className="stack" style={{ gap: 34 }}>
      <Load of={flows}>
        {(items) =>
          items.length > done.length ? (
            <Panel className="tight">
              <div className="list">{items.filter((f) => !done.includes(f)).map(line)}</div>
            </Panel>
          ) : done.length ? null : (
            <Empty title="Deja que trabaje mientras no miras" big>
              <p>Empieza por una de estas plantillas, describe lo que quieres con tus palabras o monta el flujo bloque a bloque.</p>
            </Empty>
          )
        }
      </Load>
      {!!done.length && (
        <details className="more">
          <summary>{plural(done.length, 'recordatorio cumplido', 'recordatorios cumplidos')}</summary>
          <Panel className="tight">
            <div className="list">{done.map(line)}</div>
          </Panel>
          <Button size="s" variant="ghost" icon={Trash2} onClick={() => clean(done)}>
            Eliminar los cumplidos
          </Button>
        </details>
      )}
      {info.catalog && (
        <section>
          <h2 className="section-title">Plantillas</h2>
          <div className="template-grid">
            {info.catalog.library.map((t) => (
              <article key={t.id} className="panel lift template">
                <Steps flow={t} info={info} />
                <h3>
                  <button type="button" className="cover" onClick={() => use(t.id)}>
                    {t.name}
                  </button>
                </h3>
                <p className="soft small">{t.description}</p>
              </article>
            ))}
          </div>
        </section>
      )}
      {asking && <EnableDialog automation={asking.flow} sensitive={asking.sensitive} onClose={() => setAsking(null)} />}
    </div>
  )
}

function Runs() {
  const runs = useApi<AutomationRun[]>('/automation-runs?limit=100')
  const now = useNow()
  return (
    <Load of={runs}>
      {(items) =>
        items.length ? (
          <Panel className="tight">
            <div className="list">
              {items.map((r) => (
                <Link key={r.id} to={`/automation/${r.automation_id}?run=${r.id}`} className="line">
                  <Status tone={AUTOMATION_STATUS[r.status]!.tone}>{AUTOMATION_STATUS[r.status]!.name}</Status>
                  <div className="grow">
                    <b className="clip" style={{ display: 'block', fontWeight: 560 }}>
                      {r.automation_name}
                    </b>
                    {r.error && <span className="small late clip-2">{r.error}</span>}
                  </div>
                  <span className="small dim">{r.trigger_type === 'manual' ? 'A mano' : BLOCKS[`trigger.${r.trigger_type}`]?.name}</span>
                  <span className="small dim">{between(r.started_at, r.finished_at)}</span>
                  <span className="small dim">{ago(r.started_at, now)}</span>
                </Link>
              ))}
            </div>
          </Panel>
        ) : (
          <Empty title="Todavía no se ha ejecutado ningún flujo" big>
            <p>Cada ejecución quedará aquí con lo que hizo cada bloque, lo que tardó y, si algo falló, por qué.</p>
          </Empty>
        )
      }
    </Load>
  )
}

function Describe({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  return (
    <Layer
      title="¿Qué quieres que ocurra?"
      width={600}
      onClose={onClose}
      onSubmit={async () => {
        setBusy(true)
        const made = await attempt(api.post<Flow>('/automations/draft', { instruction: text }))
        setBusy(false)
        if (!made) return
        await refresh('/automations')
        navigate(`/automation/${made.id}`)
      }}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" type="submit" icon={Sparkles} busy={busy} disabled={text.trim().length < 8}>
            Preparar el flujo
          </Button>
        </>
      }
    >
      <div className="stack">
        <Area autoFocus rows={5} aria-label="Descripción" value={text} onChange={(e) => setText(e.target.value)} placeholder="Los lunes a las 8, que el Gestor revise mis proyectos, me pregunte si quiero el informe y, si digo que sí, me avise con el resumen." />
        <p className="small dim">Se crea desactivado para que lo revises bloque a bloque antes de encenderlo.</p>
      </div>
    </Layer>
  )
}
