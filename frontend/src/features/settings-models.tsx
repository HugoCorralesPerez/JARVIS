import { Check, CircleAlert, Download, Play, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { refresh, useAgents, useApi } from '../lib/data'
import { bytes, count, decimal, duration } from '../lib/format'
import { roleName } from '../lib/labels'
import { attempt } from '../lib/store'
import type { CatalogModel, Models, Settings } from '../lib/types'
import { Button, Input, Load, Meter, Note, Panel, Select, Setting, Status, Switch } from '../ui'
import { Markdown } from '../ui/markdown'
import { Num, save } from './settings-parts'

const CONTEXTS = [4096, 8192, 16384, 32768, 65536, 131072]

export function ModelsSection({ s }: { s: Settings }) {
  const models = useApi<Models>('/models')
  return (
    <Load of={models} height={140}>
      {(m) => {
        const chat = m.installed.filter((x) => !x.capabilities.includes('embedding'))
        const engine = m.providers.find((p) => p.local)
        return (
          <>
            {engine && !engine.ok && <Note tone="bad">El motor de modelos no responde: {engine.detail}</Note>}
            {!m.embedding.ready && m.installed.length > 0 && (
              <Note tone="caution">Falta preparar la búsqueda por significado ({m.embedding.model}). Mientras tanto, la memoria y los documentos se buscan por palabras.</Note>
            )}
            <Catalog m={m} />
            <General s={s} chat={chat.map((x) => x.name)} />
            <Assignments s={s} m={m} chat={chat.map((x) => x.name)} />
            <Probe chat={chat.map((x) => x.name)} />
          </>
        )
      }}
    </Load>
  )
}

/* ── Descargar ─────────────────────────────────────────────────────── */
function Catalog({ m }: { m: Models }) {
  const others = m.installed.filter((i) => !m.catalog.some((c) => c.name === i.name))
  const [name, setName] = useState('')
  const pull = (model: string) => attempt(api.post('/models/download', { name: model }).then(() => refresh('/models')))
  return (
    <Panel title="Modelos en este Mac">
      <div className="stack" style={{ gap: 12 }}>
        {m.catalog.map((c) => (
          <ModelLine key={c.name} model={c} m={m} onPull={() => pull(c.name)} />
        ))}
        {others.map((i) => (
          <div key={i.name} className="model">
            <div className="grow">
              <b>{i.name}</b>
              <p className="small soft">{[i.parameters, i.quantization, bytes(i.size)].filter(Boolean).join(', ')}</p>
            </div>
            <Loaded name={i.name} m={m} />
            <Status tone="good">Instalado</Status>
          </div>
        ))}
        {m.downloads
          .filter((d) => !m.catalog.some((c) => c.name === d.model))
          .map((d) => (
            <div key={d.model} className="model">
              <div className="grow">
                <b>{d.model}</b>
                <Progress d={d} />
              </div>
            </div>
          ))}
        <details className="more">
          <summary>Añadir otro modelo de Ollama</summary>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault()
              void pull(name.trim()).then((ok) => ok && setName(''))
            }}
          >
            <Input className="s grow" value={name} onChange={(e) => setName(e.target.value)} placeholder="gemma3:4b" aria-label="Nombre del modelo" />
            <Button size="s" type="submit" icon={Download} disabled={!name.trim()}>
              Descargar
            </Button>
          </form>
          <p className="small dim" style={{ marginTop: 8 }}>
            Tiene que caber en memoria junto al resto de tus aplicaciones. En este Mac van bien los de hasta unos 9.000 millones de parámetros.
          </p>
        </details>
      </div>
    </Panel>
  )
}

function ModelLine({ model: c, m, onPull }: { model: CatalogModel; m: Models; onPull: () => Promise<unknown> }) {
  const download = m.downloads.find((d) => d.model === c.name)
  return (
    <div className="model">
      <div className="grow">
        <b>{c.title}</b>
        <p className="small soft">{c.note}</p>
        <p className="small dim">
          Descarga de {bytes(c.size)}, ocupa unos {bytes(c.memory)} al usarse
        </p>
        {download ? <Progress d={download} /> : c.partial && <Bar name={c.title} done={c.partial.done} total={c.partial.total} />}
        {download?.error && <p className="small late">{download.error}</p>}
      </div>
      {c.installed ? (
        <>
          <Loaded name={c.name} m={m} />
          <Status tone="good">Instalado</Status>
        </>
      ) : download?.status === 'downloading' ? (
        <Button size="s" icon={X} onClick={() => attempt(api.post('/models/download/cancel', { name: c.name }).then(() => refresh('/models')), 'Descarga detenida: lo descargado se conserva')}>
          Detener
        </Button>
      ) : c.fits ? (
        <Button size="s" variant="primary" icon={Download} onClick={onPull}>
          {download ? 'Reintentar' : c.partial ? 'Continuar' : 'Descargar'}
        </Button>
      ) : (
        <Status tone="caution">No cabe en este Mac</Status>
      )}
    </div>
  )
}

function Progress({ d }: { d: Models['downloads'][number] }) {
  return d.status === 'downloading' ? <Bar name={d.model} done={d.done} total={d.total} speed={d.speed} /> : null
}
function Bar({ name, done, total, speed = 0 }: { name: string; done: number; total: number; speed?: number }) {
  const part = total ? (done / total) * 100 : 0
  const left = speed > 0 ? (total - done) / speed : 0
  return (
    <div style={{ marginTop: 9, maxWidth: 420 }}>
      <Meter value={part} label={`Descarga de ${name}`} />
      <p className="small dim" style={{ marginTop: 4 }}>
        {bytes(done)} de {bytes(total)}, {decimal(part, 0)} %{speed > 0 && `. A ${bytes(speed)}/s, quedan ${duration(left > 90 ? Math.round(left / 60) * 60 : left)}`}
      </p>
    </div>
  )
}

function Loaded({ name, m }: { name: string; m: Models }) {
  const model = m.installed.find((i) => i.name === name)
  if (!model?.loaded) return null
  return (
    <Button size="s" variant="ghost" title="Volverá a cargarse solo cuando haga falta" onClick={() => attempt(api.post('/models/unload', { name }).then(() => refresh('/models', '/resources')), 'Memoria liberada')}>
      Liberar {bytes(model.memory)}
    </Button>
  )
}

/* ── Modelo general ────────────────────────────────────────────────── */
function General({ s, chat }: { s: Settings; chat: string[] }) {
  const d = s.models.default
  const set = (change: Partial<Settings['models']['default']>) => save('models', { default: { ...d, ...change } })
  const options = [...new Set([...chat, d.model!])].map((value) => ({ value, label: chat.includes(value) ? value : `${value} (sin descargar)` }))
  return (
    <Panel title="Modelo general">
      <Setting title="Modelo" hint="Lo usan JARVIS y todos los que no tengan uno propio.">
        <Select className="s" style={{ width: 250 }} aria-label="Modelo general" value={d.model!} onChange={(model) => set({ model, provider: 'ollama' })} options={options} />
      </Setting>
      <Setting title="Contexto" hint="Cuánto texto puede tener presente a la vez. Más contexto ocupa más memoria y tarda más en empezar.">
        <Select className="s" style={{ width: 170 }} aria-label="Contexto" value={String(d.num_ctx)} onChange={(v) => set({ num_ctx: Number(v) })} options={[...new Set([...CONTEXTS, d.num_ctx!])].sort((a, b) => a - b).map((n) => ({ value: String(n), label: `${count(n)} tokens` }))} />
      </Setting>
      <Setting title="Creatividad" hint="Baja para datos y código; alta para ideas y textos.">
        <Num label="Creatividad" value={d.temperature!} min={0} max={2} step={0.1} onSave={(temperature) => set({ temperature })} />
      </Setting>
      <Setting title="Longitud máxima de una respuesta" hint="Una respuesta más larga sigue donde se quedó. Un archivo puede ocupar el doble, si la conversación deja sitio.">
        <Num label="Tokens por respuesta" unit="tokens" value={d.max_tokens!} min={128} max={16384} step={128} onSave={(max_tokens) => set({ max_tokens })} />
      </Setting>
      <Setting title="Razonar antes de responder" hint="Acierta más en problemas difíciles, pero cada respuesta puede tardar varias veces más.">
        <Switch checked={!!d.think} label="Razonar antes de responder" onChange={(think) => set({ think })} />
      </Setting>
      <Setting title="Modelo de reserva" hint="Se usa si el asignado no está instalado.">
        <Select className="s" style={{ width: 250 }} aria-label="Modelo de reserva" value={s.models.fallback_model} onChange={(fallback_model) => save('models', { fallback_model })} options={[{ value: '', label: 'Ninguno' }, ...chat.map((value) => ({ value, label: value }))]} />
      </Setting>
      <Setting title="Mantener en memoria sin usarse" hint="Con 0 se libera al terminar y la siguiente respuesta tarda más en empezar.">
        <Num label="Minutos en memoria" unit="min" value={s.models.keep_alive_minutes} min={0} max={240} onSave={(keep_alive_minutes) => save('models', { keep_alive_minutes })} />
      </Setting>
      <Setting title="Tiempo máximo por consulta">
        <Num label="Segundos por consulta" unit="s" value={s.models.request_timeout_s} min={20} max={1800} step={10} onSave={(request_timeout_s) => save('models', { request_timeout_s })} />
      </Setting>
    </Panel>
  )
}

/* ── Quién usa cuál ────────────────────────────────────────────────── */
function Assignments({ s, m, chat }: { s: Settings; m: Models; chat: string[] }) {
  const { data: agents } = useAgents()
  const assign = (role: string, model: string) => {
    const id = role.startsWith('agent:') && role.slice(6)
    return attempt(
      id
        ? api.patch(`/agents/${id}`, { profile: { ...agents!.find((a) => a.id === id)!.profile, model: model || null } }).then(() => refresh('/agents', '/models'))
        : api.patch('/settings/models', { roles: { ...s.models.roles, [role]: { ...s.models.roles[role], model: model || null } } }).then(() => refresh('/settings', '/models')),
      'Modelo asignado',
    )
  }
  return (
    <Panel title="Quién usa cada modelo">
      <div className="scroll-x">
        <table className="table rows">
          <thead>
            <tr>
              <th>Función o agente</th>
              <th>Modelo</th>
              <th className="right">Contexto</th>
              <th className="right">Creatividad</th>
            </tr>
          </thead>
          <tbody>
            {m.assignments.map((a) => {
              const id = a.role.startsWith('agent:') ? a.role.slice(6) : null
              const own = (id ? agents?.find((x) => x.id === id)?.profile.model : s.models.roles[a.role]?.model) ?? ''
              return (
                <tr key={a.role}>
                  <td>
                    {id ? (
                      <Link to={`/agents/${id}`} className="link">
                        {roleName(a.role, agents)}
                      </Link>
                    ) : (
                      roleName(a.role)
                    )}
                  </td>
                  <td>
                    <Select className="s" style={{ width: 250 }} disabled={!!id && !agents} aria-label={`Modelo de ${roleName(a.role, agents)}`} value={own} onChange={(v) => assign(a.role, v)} options={[{ value: '', label: `General (${s.models.default.model})` }, ...[...new Set([...chat, ...(own ? [own] : [])])].map((value) => ({ value, label: value }))]} />
                  </td>
                  <td className="right">{count(a.num_ctx ?? 0)}</td>
                  <td className="right">{decimal(a.temperature ?? 0)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

/* ── Probar ────────────────────────────────────────────────────────── */
interface Answer {
  content: string
  model: string
  completion_tokens: number
  first_token_ms: number | null
  latency_ms: number
  tokens_per_second: number
}
function Probe({ chat }: { chat: string[] }) {
  const [model, setModel] = useState('')
  const [prompt, setPrompt] = useState('Explica en tres frases qué es un presupuesto base cero.')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [busy, setBusy] = useState(false)
  if (!chat.length)
    return (
      <Note tone="warm">
        <p>Descarga al menos un modelo de conversación para que JARVIS pueda responder.</p>
      </Note>
    )
  return (
    <Panel title="Probar un modelo">
      <form
        className="stack"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setAnswer(null)
          const result = await attempt(api.post<Answer>('/models/test', { prompt, profile: { model: model || null } }))
          setBusy(false)
          if (result) setAnswer(result)
        }}
      >
        <div className="row wrap">
          <Input className="s grow" style={{ minWidth: 220 }} aria-label="Pregunta" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <Select className="s" style={{ width: 230 }} aria-label="Modelo" value={model} onChange={setModel} options={[{ value: '', label: 'El general' }, ...chat.map((value) => ({ value, label: value }))]} />
          <Button size="s" type="submit" icon={Play} busy={busy} disabled={!prompt.trim()}>
            Probar
          </Button>
        </div>
        {answer && (
          <div className="stack" style={{ gap: 10 }}>
            <p className="row small soft wrap">
              {answer.tokens_per_second >= 12 ? <Check size={16} style={{ color: 'var(--good)' }} /> : <CircleAlert size={16} style={{ color: 'var(--caution)' }} />}
              {answer.model}: {Math.round(answer.tokens_per_second)} tokens por segundo, empezó a los {duration((answer.first_token_ms ?? 0) / 1000)} y terminó a los {duration(answer.latency_ms / 1000)}
            </p>
            <Markdown text={answer.content} />
          </div>
        )}
      </form>
    </Panel>
  )
}
