import '@xyflow/react/dist/base.css'
import {
  addEdge,
  Background,
  type Connection,
  Controls,
  type Edge,
  Handle,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from '@xyflow/react'
import { AlignHorizontalSpaceAround, ArrowLeft, Copy, Ellipsis, History, Play, Plus, Save, Trash2, X } from 'lucide-react'
import { type DragEvent, memo, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useBlocker, useNavigate, useParams, useSearchParams } from 'react-router'
import { ApprovalList } from '../app/approval'
import { api, query } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { ago, between, dateTime } from '../lib/format'
import { STEP_STATUS } from '../lib/labels'
import { reaches, tidy } from '../lib/graph'
import { attempt, reason, toast } from '../lib/store'
import type { Approval, AutomationDetail, AutomationRunDetail, Graph, GraphNode, Problem, Project, Sensitive, Tool } from '../lib/types'
import { Button, Checks, confirm, cx, Draft, Field, IconButton, Input, Item, Load, Note, Popover, Status, Switch, useDebounced } from '../ui'
import { AUTOMATION_STATUS, EnableDialog, toggle } from './automation-parts'
import { BLOCKS, BlockForm, type Catalog, type Config, type FlowInfo, GROUPS, Info, isAction, isTrigger, outputs, readable, summary, useInfo, variables } from './flow-blocks'

type Data = { type: string; label: string; config: Config; problem?: string; status?: string; reading?: boolean; caught?: boolean } & Record<string, unknown>
type FlowNode = Node<Data, 'block'>

/* ── Conversión ────────────────────────────────────────────────────── */
const OUT = 'out'
export const toFlow = (graph: Graph): { nodes: FlowNode[]; edges: Edge[] } => ({
  nodes: graph.nodes.map((n) => ({ id: n.id, type: 'block', position: n.position, data: { type: n.type, label: n.label, config: n.config } })),
  edges: graph.edges.map((e) => ({ id: e.id || `${e.source}-${e.branch}-${e.target}`, source: e.source, target: e.target, sourceHandle: e.branch || OUT })),
})
export const toGraph = (nodes: FlowNode[], edges: Edge[]): Graph => ({
  nodes: nodes.map((n) => ({ id: n.id, type: n.data.type, label: n.data.label, config: n.data.config, position: { x: Math.round(n.position.x), y: Math.round(n.position.y) } })),
  edges: edges.map((e) => ({ id: e.id, source: e.source, target: e.target, branch: !e.sourceHandle || e.sourceHandle === OUT ? '' : e.sourceHandle })),
})

/* ── Bloque en el lienzo ───────────────────────────────────────────── */
const FlowBlock = memo(function FlowBlock({ data, selected }: NodeProps<FlowNode>) {
  const info = useInfo()
  const block = BLOCKS[data.type]
  const Icon = block?.icon ?? Plus
  const outs = outputs(data.type)
  const text = readable(summary(data.type, data.config, info))
  return (
    <div className={cx('block', selected && 'selected', data.problem && 'wrong', data.status && `st-${data.status}`, isTrigger(data.type) ? 'trigger' : isAction(data.type) ? 'action' : 'logic')} title={data.problem}>
      {!isTrigger(data.type) && <Handle type="target" position={Position.Left} />}
      <div className="row" style={{ alignItems: 'flex-start', gap: 11 }}>
        <span className="block-icon">
          <Icon size={19} />
        </span>
        <div className="grow">
          <b className="clip-2">{data.label || block?.name}</b>
          <p className={cx('clip-2', !text && 'late')}>{text || 'Falta configurarlo'}</p>
        </div>
      </div>
      {data.status && STEP_STATUS[data.status] && (
        <p className="block-status">
          <i className={cx('dot', STEP_STATUS[data.status]!.tone)} /> {STEP_STATUS[data.status]!.name}
        </p>
      )}
      <div className="outs">
        {outs.map(([branch, name]) => (
          <span key={branch} className={cx('out', branch === 'error' && 'on-error', data.caught && 'used')}>
            {name && <small>{name}</small>}
            <Handle type="source" position={Position.Right} id={branch || OUT} aria-label={name || 'Siguiente'} />
          </span>
        ))}
      </div>
    </div>
  )
})
const nodeTypes = { block: FlowBlock }

/* ── Página ────────────────────────────────────────────────────────── */
export function Builder() {
  const { id = '' } = useParams()
  const [params] = useSearchParams()
  const automation = useApi<AutomationDetail>(`/automations/${id}`)
  const { data: catalog } = useApi<Catalog>('/automations/catalog')
  const { data: tools } = useApi<Tool[]>('/tools')
  const { data: projects } = useApi<Project[]>('/projects')
  const { data: agents } = useAgents()
  const run = params.get('run')
  const info = useMemo<FlowInfo>(() => ({ agents: agents ?? [], tools: tools ?? [], projects: projects ?? [], events: catalog?.events ?? [] }), [agents, tools, projects, catalog])
  if (!automation.data || !catalog)
    return (
      <div className="stage">
        <Load of={automation} height={90}>
          {() => null}
        </Load>
      </div>
    )
  return (
    <Info value={info}>
      <ReactFlowProvider>
        {run ? <RunView key={run} automation={automation.data} id={run} /> : <Editor key={id} automation={automation.data} />}
      </ReactFlowProvider>
    </Info>
  )
}

/** El lienzo se encuadra en el hueco que dejan los paneles, no debajo de ellos. */
const frame = (canvas: HTMLElement | null, side: 'left' | 'right' | 'both') => {
  // La paleta tapa la izquierda en cuanto la ventana pasa de 960 px; el panel de la derecha solo cabe junto a ella si hay más sitio.
  const left = innerWidth > 960 && side !== 'right' ? 244 : 24
  const right = (canvas?.clientWidth ?? innerWidth - 300) > 1000 && side !== 'left' ? 400 : 40
  return { padding: { top: '60px', bottom: '70px', left: `${left}px`, right: `${right}px` } as const, maxZoom: 1 }
}

const labels = {
  'controls.ariaLabel': 'Controles del lienzo',
  'controls.zoomIn.ariaLabel': 'Acercar',
  'controls.zoomOut.ariaLabel': 'Alejar',
  'controls.fitView.ariaLabel': 'Ver todo',
  'node.a11yDescription.default': 'Pulsa Intro para configurarlo y Suprimir para quitarlo. Las flechas lo mueven.',
  'edge.a11yDescription.default': 'Pulsa Suprimir para quitar la conexión.',
}

function Bar({ children, automation }: { children: ReactNode; automation: AutomationDetail }) {
  return (
    <header className="flow-bar">
      <Link to="/automation" className="icon-btn" aria-label="Volver a Automation" title="Volver a Automation">
        <ArrowLeft />
      </Link>
      {children}
      <Popover trigger={(p) => <IconButton icon={History} label="Ejecuciones" {...p} />} width={330}>
        {(close) => <Recent automation={automation} close={close} />}
      </Popover>
    </header>
  )
}

function Recent({ automation, close }: { automation: AutomationDetail; close: () => void }) {
  return (
    <>
      {automation.runs.length === 0 && <p className="small soft" style={{ padding: '10px 12px' }}>Todavía no se ha ejecutado.</p>}
      {automation.runs.slice(0, 12).map((r) => (
        <Link key={r.id} to={query(`/automation/${automation.id}`, { run: r.id })} className="item" onClick={close}>
          <i className={cx('dot', AUTOMATION_STATUS[r.status]?.tone)} />
          <span className="grow">{AUTOMATION_STATUS[r.status]?.name}</span>
          <span className="small dim">{ago(r.started_at)}</span>
        </Link>
      ))}
    </>
  )
}

let sequence = 1
const fresh = (used: string[]) => {
  while (used.includes(`n${sequence}`)) sequence++
  return `n${sequence++}`
}

function Editor({ automation }: { automation: AutomationDetail }) {
  const start = useMemo(() => toFlow(automation.graph), []) // eslint-disable-line react-hooks/exhaustive-deps
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>(start.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(start.edges)
  const [name, setName] = useState(automation.name)
  const [saved, setSaved] = useState(() => JSON.stringify([automation.name, toGraph(start.nodes, start.edges)]))
  const [enabling, setEnabling] = useState<Sensitive[] | null>(null)
  const [palette, setPalette] = useState(false)
  const flow = useReactFlow<FlowNode>()
  const canvas = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()

  const graph = useMemo(() => toGraph(nodes, edges), [nodes, edges])
  const current = JSON.stringify([name, graph])
  const dirty = current !== saved
  const selected = nodes.filter((n) => n.selected)
  const chosen = selected.length === 1 ? selected[0]! : null

  /* Comprobación continua: los fallos se ven en el bloque que los tiene. */
  const [check, setCheck] = useState<{ problems: Problem[]; sensitive: Sensitive[] }>({ problems: automation.problems, sensitive: automation.sensitive })
  const settled = useDebounced(JSON.stringify(graph), 450)
  useEffect(() => {
    let live = true
    void api.post<typeof check>('/automations/check', { graph: JSON.parse(settled) }).then(
      (result) => live && setCheck(result),
      () => undefined,
    )
    return () => void (live = false)
  }, [settled])
  const shown = useMemo(
    () => nodes.map((n) => ({ ...n, data: { ...n.data, caught: edges.some((e) => e.source === n.id && e.sourceHandle === 'error'), problem: check.problems.find((p) => p.node === n.id)?.message } })),
    [nodes, edges, check.problems],
  )

  const save = async () => {
    const result = await attempt(api.patch<AutomationDetail>(`/automations/${automation.id}`, { name: name.trim() || automation.name, graph }))
    if (!result) return false
    setSaved(current)
    void refresh('/automations')
    return true
  }
  const keep = useRef(save)
  keep.current = save
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        void keep.current().then((ok) => ok && toast('Guardado'))
      }
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])

  /* Salir sin guardar avisa, tanto al cambiar de sección como al cerrar la pestaña. */
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    void confirm({ title: '¿Salir sin guardar?', body: 'Los cambios de este flujo se perderán.', action: 'Salir sin guardar', danger: true }).then((yes) => (yes ? blocker.proceed() : blocker.reset()))
  }, [blocker])
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    addEventListener('beforeunload', warn)
    return () => removeEventListener('beforeunload', warn)
  }, [dirty])

  const valid = useCallback(
    (c: Connection | Edge) => {
      const target = nodes.find((n) => n.id === c.target)
      return !!target && !isTrigger(target.data.type) && c.source !== c.target && !reaches(edges, c.target, c.source)
    },
    [nodes, edges],
  )
  const connect = useCallback((c: Connection) => setEdges((list) => addEdge({ ...c, id: `${c.source}-${c.sourceHandle}-${c.target}` }, list)), [setEdges])

  /** Añade un bloque y, si hay uno elegido, lo engancha detrás: montar un flujo es ir pulsando. */
  const add = (type: string, at?: { x: number; y: number }) => {
    const id = fresh(nodes.map((n) => n.id))
    const box = canvas.current!.getBoundingClientRect()
    const from = !at && !isTrigger(type) ? (chosen ?? (nodes.length ? nodes.at(-1)! : null)) : null
    const branch = from ? outputs(from.data.type).map(([b]) => b || OUT).find((b) => !edges.some((e) => e.source === from.id && e.sourceHandle === b)) : undefined
    const position = at ?? (from ? { x: from.position.x + 350, y: from.position.y + (branch === 'false' || branch === 'denied' || branch === 'error' ? 150 : 0) } : flow.screenToFlowPosition({ x: box.x + box.width / 2 - 130, y: box.y + box.height / 2 - 50 }))
    const node: FlowNode = { id, type: 'block', position, selected: true, data: { type, label: '', config: structuredClone(BLOCKS[type]!.config) } }
    setNodes((list) => [...list.map((n) => (n.selected ? { ...n, selected: false } : n)), node])
    if (from && branch) setEdges((list) => addEdge({ id: `${from.id}-${branch}-${id}`, source: from.id, target: id, sourceHandle: branch, targetHandle: null }, list))
    setPalette(false)
    setTimeout(() => void flow.fitView({ ...frame(canvas.current, 'both'), duration: 350 }), 60)
  }
  const configure = (change: Config) => setNodes((list) => list.map((n) => (n.id === chosen!.id ? { ...n, data: { ...n.data, config: { ...n.data.config, ...change } } } : n)))
  const rename = (label: string) => setNodes((list) => list.map((n) => (n.id === chosen!.id ? { ...n, data: { ...n.data, label } } : n)))
  const removeBlock = () => {
    setEdges((list) => list.filter((e) => e.source !== chosen!.id && e.target !== chosen!.id))
    setNodes((list) => list.filter((n) => n.id !== chosen!.id))
  }

  const run = async () => {
    if (dirty && !(await save())) return
    try {
      const started = await api.post<{ id: string }>(`/automations/${automation.id}/run`, {})
      await refresh('/automations', '/automation-runs')
      navigate(`/automation/${automation.id}?run=${started.id}`)
    } catch (error) {
      toast(reason(error), 'error')
    }
  }
  const turn = async (on: boolean) => {
    if (dirty && !(await save())) return
    const now = await attempt(api.post<typeof check>('/automations/check', { graph })) // la comprobación continua puede ir un paso por detrás
    if (now) await toggle({ ...automation, ...now }, on, setEnabling)
  }

  return (
    <div className="stage flush flow">
      <Bar automation={automation}>
        <Input className="flow-name" value={name} maxLength={120} aria-label="Nombre del flujo" onChange={(e) => setName(e.target.value)} />
        <label className="row small soft">
          <Switch checked={automation.enabled} onChange={turn} label="Flujo activado" />
          <span>{automation.enabled ? 'Activado' : 'Desactivado'}</span>
        </label>
        <Button icon={Play} onClick={run} disabled={check.problems.length > 0}>
          Ejecutar ahora
        </Button>
        <Button variant="primary" icon={Save} disabled={!dirty} onClick={save}>
          {dirty ? 'Guardar' : 'Guardado'}
        </Button>
        <Popover width={250} trigger={(p) => <IconButton icon={Ellipsis} label="Más opciones" {...p} />}>
          {(close) => (
            <>
              <Item
                icon={AlignHorizontalSpaceAround}
                onClick={() => {
                  const places = tidy(graph.nodes.map((n) => n.id), graph.edges, { x: 350, y: 170 })
                  setNodes((list) => list.map((n) => ({ ...n, position: places[n.id] ?? n.position })))
                  setTimeout(() => void flow.fitView({ ...frame(canvas.current, chosen ? 'both' : 'left'), duration: 350 }), 60)
                  close()
                }}
              >
                Ordenar bloques
              </Item>
              <Item
                icon={Copy}
                onClick={async () => {
                  close()
                  const copy = await attempt(api.post<{ id: string }>('/automations', { name: `${name} (copia)`, description: automation.description, graph, project_id: automation.project_id }), 'Copia creada')
                  if (copy) await refresh('/automations')
                }}
              >
                Duplicar
              </Item>
              <Item
                icon={Trash2}
                danger
                onClick={async () => {
                  close()
                  if (!(await confirm({ title: `¿Eliminar «${automation.name}»?`, body: 'También se borra su historial de ejecuciones.', action: 'Eliminar', danger: true }))) return
                  setSaved(current)
                  if (await attempt(api.delete(`/automations/${automation.id}`), 'Automatización eliminada')) {
                    await refresh('/automations', '/overview')
                    navigate('/automation')
                  }
                }}
              >
                Eliminar
              </Item>
              <label className="field" style={{ padding: '8px 12px 10px' }}>
                <span className="label">Máximo de veces por hora</span>
                <Draft className="s" type="number" min={1} max={500} value={String(automation.max_runs_per_hour)} onSave={(v) => attempt(api.patch(`/automations/${automation.id}`, { max_runs_per_hour: Number(v) }).then(() => refresh('/automations')), 'Límite guardado')} />
              </label>
            </>
          )}
        </Popover>
      </Bar>
      <div
        ref={canvas}
        className="canvas"
        onDragOver={(e: DragEvent) => {
          e.preventDefault()
          e.dataTransfer.dropEffect = 'copy'
        }}
        onDrop={(e: DragEvent) => {
          const type = e.dataTransfer.getData('application/jarvis-block')
          if (type) add(type, flow.screenToFlowPosition({ x: e.clientX - 130, y: e.clientY - 40 }))
        }}
      >
        <ReactFlow
          nodes={shown}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={connect}
          isValidConnection={valid}
          connectionRadius={34}
          deleteKeyCode={['Delete', 'Backspace']}
          minZoom={0.25}
          maxZoom={1.6}
          fitView
          fitViewOptions={frame(null, 'left')}
          forceColorMode="dark"
          ariaLabelConfig={labels}
        >
          <Background gap={26} size={1.4} />
          <Controls showInteractive={false} fitViewOptions={frame(canvas.current, chosen ? 'both' : 'left')} position="bottom-center" orientation="horizontal" />
        </ReactFlow>
        <Button className="blocks-open" icon={Plus} onClick={() => setPalette(!palette)}>
          Añadir bloque
        </Button>
        <aside className={cx('blocks-bar', palette && 'open')} aria-label="Bloques">
          {GROUPS.map((group) => (
            <section key={group}>
              <h3 className="small soft">{group}</h3>
              {Object.entries(BLOCKS)
                .filter(([, b]) => b.group === group)
                .map(([type, b]) => (
                  <button
                    key={type}
                    type="button"
                    draggable
                    className={cx('blocks-item', group === 'Cuándo' ? 'trigger' : group === 'Hacer' ? 'action' : 'logic')}
                    title={b.about}
                    onClick={() => add(type)}
                    onDragStart={(e) => {
                      e.dataTransfer.setData('application/jarvis-block', type)
                      e.dataTransfer.effectAllowed = 'copy'
                    }}
                  >
                    <span className="block-icon">
                      <b.icon size={16} />
                    </span>
                    {b.name}
                  </button>
                ))}
            </section>
          ))}
        </aside>
        {chosen ? (
          <aside className="inspector" aria-label="Configuración del bloque">
            <header className="row">
              <h2 className="grow">{BLOCKS[chosen.data.type]?.name}</h2>
              <IconButton size="s" icon={Trash2} label="Quitar bloque" onClick={removeBlock} />
              <IconButton size="s" icon={X} label="Cerrar" onClick={() => setNodes((list) => list.map((n) => ({ ...n, selected: false })))} />
            </header>
            <div className="inspector-body" key={chosen.id}>
              {check.problems.filter((p) => p.node === chosen.id).map((p) => (
                <Note key={p.message} tone="caution">
                  {p.message}
                </Note>
              ))}
              {check.sensitive.filter((s) => s.node === chosen.id).map((s) => (
                <Note key={s.node} tone="warm">
                  Es una acción de nivel {s.level}. {s.reason || 'Pedirá tu permiso cada vez, salvo que la autorices al activar el flujo.'}
                </Note>
              ))}
              <Field label="Nombre en el flujo">
                <Input value={chosen.data.label} maxLength={80} placeholder={BLOCKS[chosen.data.type]?.name} onChange={(e) => rename(e.target.value)} />
              </Field>
              <BlockForm node={{ id: chosen.id, position: chosen.position, ...chosen.data } as GraphNode} set={configure} vars={variables(graph, chosen.id)} />
            </div>
          </aside>
        ) : (
          check.problems.length > 0 && (
            <aside className="flow-problems">
              <Checks
                items={check.problems.map((p) => ({ text: p.message, ok: false }))}
                onPick={(i) => {
                  const id = check.problems[i]?.node
                  if (id) setNodes((list) => list.map((n) => ({ ...n, selected: n.id === id })))
                }}
              />
            </aside>
          )
        )}
      </div>
      {enabling && <EnableDialog automation={automation} sensitive={enabling} onClose={() => setEnabling(null)} />}
    </div>
  )
}

/* ── Una ejecución sobre el lienzo ─────────────────────────────────── */
function RunView({ automation, id }: { automation: AutomationDetail; id: string }) {
  const run = useApi<AutomationRunDetail>(`/automation-runs/${id}`)
  const { data: waiting = [] } = useApi<Approval[]>('/approvals?status=pending')
  const [focus, setFocus] = useState<string | null>(null)
  const navigate = useNavigate()
  const r = run.data
  const view = useMemo(() => {
    if (!r) return null
    const { nodes, edges } = toFlow(r.graph)
    const status = Object.fromEntries(r.nodes.map((n) => [n.node_id, n.status]))
    const trigger = (r.payload as { node?: string }).node
    return {
      nodes: nodes.map((n) => ({ ...n, selected: n.id === focus, draggable: false, connectable: false, data: { ...n.data, caught: edges.some((e) => e.source === n.id && e.sourceHandle === 'error'), status: status[n.id] ?? (n.id === trigger ? 'ok' : 'pending') } })),
      edges: edges.map((e) => ({ ...e, animated: status[e.target] === 'running' })),
    }
  }, [r, focus])
  if (!r || !view)
    return (
      <div className="stage">
        <Load of={run} height={90}>
          {() => null}
        </Load>
      </div>
    )
  const open = r.status === 'running' || r.status === 'waiting_approval'
  const name = (node: string) => {
    const n = r.graph.nodes.find((n) => n.id === node)
    return n?.label || BLOCKS[n?.type ?? '']?.name || node
  }
  const steps = r.nodes.filter((n) => n.status !== 'skipped')
  // Lo que espera respuesta puede venir del propio flujo o del agente al que encargó un paso.
  const pending = waiting.filter((a) => a.automation_run_id === id || (a.run_id && r.nodes.some((n) => n.run_id === a.run_id)))
  return (
    <div className="stage flush flow">
      <Bar automation={automation}>
        <h1 className="flow-title clip">{automation.name}</h1>
        <Status tone={AUTOMATION_STATUS[r.status]!.tone}>{AUTOMATION_STATUS[r.status]!.name}</Status>
        <span className="small soft">{dateTime(r.started_at)}</span>
        <span className="push" />
        {open && (
          <Button icon={X} onClick={() => attempt(api.post(`/automation-runs/${id}/cancel`).then(() => refresh('/automation')), 'Ejecución cancelada')}>
            Cancelar
          </Button>
        )}
        {(r.status === 'failed' || r.status === 'cancelled') && (
          <Button
            icon={Play}
            onClick={async () => {
              const again = await attempt(api.post<{ id: string }>(`/automation-runs/${id}/retry`))
              if (!again) return
              await refresh('/automation')
              navigate(`/automation/${automation.id}?run=${again.id}`)
            }}
          >
            Reintentar desde el fallo
          </Button>
        )}
        <Link to={`/automation/${automation.id}`} className="btn primary">
          Editar el flujo
        </Link>
      </Bar>
      <div className="canvas">
        <ReactFlow
          nodes={view.nodes}
          edges={view.edges}
          nodeTypes={nodeTypes}
          onNodeClick={(_, n) => setFocus(n.id)}
          onPaneClick={() => setFocus(null)}
          nodesConnectable={false}
          deleteKeyCode={null}
          minZoom={0.25}
          fitView
          fitViewOptions={frame(null, 'right')}
          forceColorMode="dark"
          ariaLabelConfig={labels}
        >
          <Background gap={26} size={1.4} />
          <Controls showInteractive={false} position="bottom-center" orientation="horizontal" />
        </ReactFlow>
        <aside className="inspector" aria-label="Registro de la ejecución">
          <header className="row">
            <h2 className="grow">Registro</h2>
            <span className="small dim">{between(r.started_at, r.finished_at)}</span>
          </header>
          <div className="inspector-body">
            {r.error && <Note tone="bad">{r.error}</Note>}
            {pending.length > 0 && <ApprovalList items={pending} />}
            {!steps.length && <p className="soft">Aún no ha terminado ningún bloque.</p>}
            {steps.map((n) => (
              <details key={n.id} className="log" open={focus === n.node_id || n.status === 'error' || undefined}>
                <summary>
                  <i className={cx('dot', STEP_STATUS[n.status]?.tone)} />
                  <span className="grow clip">{name(n.node_id)}</span>
                  {n.attempt > 1 && <span className="small dim">intento {n.attempt}</span>}
                  <span className="small dim">{between(n.started_at, n.finished_at)}</span>
                </summary>
                <div className="stack" style={{ gap: 10 }}>
                  {n.error && <p className="late">{n.error}</p>}
                  {typeof n.output?.text === 'string' && n.output.text && <p style={{ whiteSpace: 'pre-line' }}>{n.output.text}</p>}
                  {n.output?.branch ? <p className="soft">Siguió por: {outputs(r.graph.nodes.find((x) => x.id === n.node_id)?.type ?? '').find(([b]) => b === n.output!.branch)?.[1]}</p> : null}
                  {n.input && Object.keys(n.input).length > 0 && (
                    <details className="more">
                      <summary>Datos con los que trabajó</summary>
                      <pre className="raw">{JSON.stringify(n.input, null, 2)}</pre>
                    </details>
                  )}
                  {n.run_id && (
                    <Link to={`/activity/${n.run_id}`} className="link small">
                      Ver el trabajo del agente
                    </Link>
                  )}
                </div>
              </details>
            ))}
          </div>
        </aside>
      </div>
    </div>
  )
}
