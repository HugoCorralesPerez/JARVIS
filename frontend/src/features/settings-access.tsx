import { FlaskConical, FolderPlus, Mic, Play, Square, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { refresh, useApi } from '../lib/data'
import { ago, count, duration } from '../lib/format'
import { LEVELS, MODE } from '../lib/labels'
import { attempt } from '../lib/store'
import type { Settings, Tool, VoiceStatus } from '../lib/types'
import { speak, stopSpeaking, useSpeaking } from '../lib/voice'
import { Button, confirm, Draft, IconButton, Input, Load, Note, Panel, SearchBox, Segmented, Select, Setting, Status, Switch } from '../ui'
import { Num, save } from './settings-parts'

type Mode = 'auto' | 'ask' | 'deny'
const modes = (alwaysAsk: boolean) => (alwaysAsk ? (['ask', 'deny'] as Mode[]) : (['auto', 'ask', 'deny'] as Mode[])).map((value) => ({ value, label: MODE[value] }))

/* ── Permisos ──────────────────────────────────────────────────────── */
const ABOUT = [
  'Leer archivos del proyecto, buscar en documentos y memoria, consultar tareas.',
  'Crear documentos, gráficos y tareas nuevas dentro del espacio de trabajo.',
  'Cambiar o sustituir archivos que ya existen, y borrar recuerdos. Siempre ves antes el cambio exacto.',
  'Ejecutar programas en un espacio aislado: sin internet y sin acceso al resto del disco.',
  'Consultar páginas o buscadores de internet. Siempre ves antes la dirección completa.',
]
export function Permissions({ s }: { s: Settings }) {
  const p = s.permissions
  const tools = useApi<Tool[]>('/tools')
  const [text, setText] = useState('')
  const [folder, setFolder] = useState('')
  const setTool = (name: string, mode: string) => {
    const { [name]: _, ...rest } = p.tools
    return attempt(api.patch('/settings/permissions', { tools: mode ? { ...rest, [name]: mode } : rest }).then(() => refresh('/settings', '/tools')))
  }
  return (
    <>
      <Panel title="Qué puede hacer sin preguntarte">
        {s._info.levels.map((l) => (
          <Setting key={l.level} title={`Nivel ${l.level}, ${LEVELS[l.level]?.toLowerCase()}`} hint={ABOUT[l.level]}>
            <Segmented size="s" label={`Permiso del nivel ${l.level}`} value={p.levels[String(l.level)]!} onChange={(mode) => save('permissions', { levels: { ...p.levels, [String(l.level)]: mode } })} options={modes(l.always_ask)} />
          </Setting>
        ))}
        <p className="small dim" style={{ marginTop: 14, maxWidth: '72ch' }}>
          Los niveles 2 y 4 no se pueden dejar en «Permitir». Ningún agente, documento o página web puede cambiar esta tabla: solo tú, desde aquí.
        </p>
      </Panel>
      <Panel title="Excepciones por herramienta">
        <SearchBox value={text} onChange={setText} label="Buscar una herramienta" />
        <Load of={tools}>
          {(items) => {
            const shown = items.filter((t) => (text ? `${t.title} ${t.description}`.toLowerCase().includes(text.toLowerCase()) : p.tools[t.name] || t.level > 1))
            return (
              <div className="list bleed" style={{ marginTop: 10 }}>
                {shown.map((t) => (
                  <div key={t.name} className="line">
                    <span className="grow">
                      <span style={{ display: 'block', fontWeight: 560 }}>{t.title}</span>
                      <span className="small dim clip-2">{t.description}</span>
                    </span>
                    <span className="small dim only-wide">Nivel {t.level}</span>
                    <Select
                      className="s"
                      style={{ width: 172 }}
                      aria-label={`Permiso de ${t.title}`}
                      value={p.tools[t.name] ?? ''}
                      onChange={(mode) => setTool(t.name, mode)}
                      options={[{ value: '', label: `Como su nivel` }, ...modes(t.level === 2 || t.level === 4)]}
                    />
                  </div>
                ))}
                {!shown.length && <p className="soft" style={{ padding: 12 }}>Ninguna herramienta coincide.</p>}
              </div>
            )
          }}
        </Load>
        {!text && <p className="small dim">Se muestran las que modifican, ejecutan o salen a internet. Busca para ver las demás.</p>}
      </Panel>
      <Panel title="Carpetas que puede leer">
        <p className="soft" style={{ marginBottom: 12, maxWidth: '70ch' }}>
          Los agentes trabajan solo dentro de la carpeta de JARVIS. Añade aquí otras si quieres que puedan consultarlas: nunca podrán escribir en ellas.
        </p>
        <div className="stack" style={{ gap: 8 }}>
          {p.read_folders.map((f) => (
            <div key={f} className="row">
              <span className="mono small grow" style={{ wordBreak: 'break-all' }}>
                {f}
              </span>
              <IconButton size="s" icon={X} label={`Dejar de compartir ${f}`} onClick={() => save('permissions', { read_folders: p.read_folders.filter((x) => x !== f) }, 'Ya no puede leerla')} />
            </div>
          ))}
          <form
            className="row"
            onSubmit={async (e) => {
              e.preventDefault()
              if (await save('permissions', { read_folders: [...p.read_folders, folder.trim()] }, 'Carpeta compartida solo para leer')) setFolder('')
            }}
          >
            <Input className="s grow mono" value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="~/Documents/Facturas" aria-label="Ruta de la carpeta" />
            <Button size="s" type="submit" icon={FolderPlus} disabled={!folder.trim()}>
              Compartir
            </Button>
          </form>
        </div>
      </Panel>
      <Panel title="Peticiones de permiso">
        <Setting title="Caducidad" hint="Si no respondes en este tiempo, se deniega.">
          <Num label="Horas" unit="horas" value={p.approval_hours} min={1} max={168} onSave={(approval_hours) => save('permissions', { approval_hours })} />
        </Setting>
      </Panel>
    </>
  )
}

/* ── Integraciones ─────────────────────────────────────────────────── */
const SOURCES: Record<string, [string, string]> = {
  wikipedia: ['Wikipedia', 'Enciclopedia general, en español e inglés'],
  arxiv: ['arXiv', 'Artículos científicos'],
  github: ['GitHub', 'Repositorios públicos de código'],
  stackexchange: ['Stack Overflow', 'Preguntas y respuestas de programación'],
  hackernews: ['Hacker News', 'Noticias y debates de tecnología'],
}
interface Tested {
  results: { title: string; url: string }[]
}
export function Integrations({ s }: { s: Settings }) {
  const i = s.integrations
  const [tested, setTested] = useState<{ source: string } & Tested | null>(null)
  const test = async (source: string) => {
    const result = await attempt(api.post<Tested>('/integrations/web/test', { source }))
    if (result) setTested({ source, results: result.results })
  }
  return (
    <>
      <Panel title="Internet">
        <Setting title="Permitir consultas a internet" hint="Desactivado, nada sale de este Mac. Activado, los agentes pueden pedir buscar o leer una página, y tú autorizas cada consulta viendo la dirección completa.">
          <Switch checked={i.web} label="Permitir consultas a internet" onChange={(web) => save('integrations', { web }, web ? 'Internet permitido, siempre con tu autorización' : 'Internet desactivado')} />
        </Setting>
        <div className="stack" style={{ marginTop: 14, opacity: i.web ? 1 : 0.55 }}>
          <p className="soft">Buscadores gratuitos que puede usar, sin cuenta ni clave:</p>
          {Object.entries(SOURCES).map(([id, [name, about]]) => (
            <div key={id} className="row">
              <Switch disabled={!i.web} checked={i.web_sources.includes(id)} label={name} onChange={(on) => save('integrations', { web_sources: on ? [...i.web_sources, id] : i.web_sources.filter((x) => x !== id) })} />
              <span className="grow">
                {name} <span className="small dim">{about}</span>
              </span>
              <Button size="s" variant="ghost" icon={FlaskConical} disabled={!i.web} title="Hace una consulta real de prueba" onClick={() => test(id)}>
                Probar
              </Button>
            </div>
          ))}
          <Setting title="Buscador SearXNG propio" hint="Si tienes uno en tu red, sirve para buscar en toda la web sin depender de nadie.">
            <span className="row">
              <Draft className="s" style={{ width: 250 }} disabled={!i.web} value={i.searxng_url} placeholder="http://localhost:8080" aria-label="Dirección de SearXNG" onSave={(searxng_url) => save('integrations', { searxng_url }, 'Guardado')} />
              <Button size="s" variant="ghost" icon={FlaskConical} disabled={!i.web || !i.searxng_url} onClick={() => test('searxng')}>
                Probar
              </Button>
            </span>
          </Setting>
        </div>
        {tested && (
          <Note tone="good">
            <p>{SOURCES[tested.source]?.[0] ?? 'SearXNG'} responde. Por ejemplo:</p>
            <ul className="points small soft">
              {tested.results.map((r) => (
                <li key={r.url}>{r.title}</li>
              ))}
            </ul>
          </Note>
        )}
      </Panel>
      <Panel title="Modelos externos" extra={<Status tone={i.external_models && s._info.external_configured ? 'caution' : 'idle'}>{i.external_models && s._info.external_configured ? 'Permitidos' : 'Desactivados'}</Status>}>
        <p className="soft" style={{ marginBottom: 6, maxWidth: '70ch' }}>
          JARVIS funciona entero con modelos locales y gratuitos. Si algún día quieres conectar un proveedor compatible con la API de OpenAI, escribe su dirección y su clave en el archivo <code className="mono">.env</code>; la clave nunca se guarda aquí. Puede tener coste y tus textos saldrían de este Mac.
        </p>
        {s._info.external_configured ? (
          <>
            <Setting title={`Permitir ${s._info.external_host}`} hint="Solo lo usarán los agentes a los que asignes uno de sus modelos.">
              <Switch
                checked={i.external_models}
                label="Permitir modelos externos"
                onChange={async (external_models) => {
                  if (external_models && !(await confirm({ title: '¿Permitir modelos externos?', body: `Lo que lean los agentes que los usen se enviará a ${s._info.external_host}, y el proveedor puede cobrarte por ello.`, action: 'Permitir' }))) return
                  await save('integrations', { external_models })
                }}
              />
            </Setting>
            <Setting title="Máximo al día" hint="Cuenta las últimas 24 horas. Al llegar a este límite dejan de usarse.">
              <Num label="Tokens al día" unit="tokens" value={i.external_daily_tokens} min={0} max={100_000_000} step={1000} onSave={(external_daily_tokens) => save('integrations', { external_daily_tokens })} />
            </Setting>
          </>
        ) : (
          <p className="small dim">Ahora mismo no hay ninguno configurado. Límite preparado: {count(i.external_daily_tokens)} tokens al día.</p>
        )}
      </Panel>
    </>
  )
}

/* ── Voz ───────────────────────────────────────────────────────────── */
interface Spoken {
  id: string
  kind: string
  text: string
  audio_ms: number | null
  created_at: string
}
export function Voice({ s }: { s: Settings }) {
  const v = s.voice
  const status = useApi<VoiceStatus>('/voice/status')
  const { data: voices } = useApi<{ name: string; locale: string; sample: string }[]>('/voice/voices')
  const history = useApi<Spoken[]>('/voice/history')
  const speaking = useSpeaking((x) => x.id === 'muestra')
  const language = (locale: string) => new Intl.DisplayNames('es', { type: 'language' }).of(locale.replace('_', '-')) ?? locale
  const sorted = [...(voices ?? [])].sort((a, b) => Number(b.locale.startsWith('es')) - Number(a.locale.startsWith('es')))
  return (
    <>
      <Panel title="Hablar a JARVIS">
        <Setting title="Usar el micrófono" hint="Solo graba mientras mantienes activa la grabación desde el botón del chat. Nunca escucha por su cuenta ni se activa con una palabra.">
          <Switch checked={v.microphone} label="Usar el micrófono" onChange={(microphone) => save('voice', { microphone }, microphone ? 'Micrófono permitido: aparece un botón en el chat' : 'Micrófono desactivado')} />
        </Setting>
        <Load of={status} rows={1}>
          {(x) =>
            x.transcription.ok ? (
              <p className="small soft row">
                <Mic size={16} style={{ color: 'var(--good)' }} /> La transcripción se hace en este Mac con Whisper. El audio no se guarda.
              </p>
            ) : (
              <Note tone="caution">
                {x.transcription.problems.map((p) => (
                  <p key={p}>{p}</p>
                ))}
              </Note>
            )
          }
        </Load>
        <Setting title="Idioma en el que hablas">
          <Select
            className="s"
            style={{ width: 200 }}
            aria-label="Idioma"
            value={v.language}
            onChange={(x) => save('voice', { language: x })}
            options={[
              { value: 'es', label: 'Español' },
              { value: 'en', label: 'Inglés' },
              { value: 'fr', label: 'Francés' },
              { value: 'pt', label: 'Portugués' },
              { value: 'it', label: 'Italiano' },
              { value: 'de', label: 'Alemán' },
              { value: 'ca', label: 'Catalán' },
              { value: 'auto', label: 'Detectarlo solo' },
            ]}
          />
        </Setting>
      </Panel>
      <Panel title="Escuchar a JARVIS">
        <Setting title="Voz" hint="Son las voces de macOS. Puedes descargar otras mejores en Ajustes del Sistema, Accesibilidad, Contenido leído.">
          <span className="row">
            <Select className="s" style={{ width: 280 }} aria-label="Voz" value={v.voice} onChange={(voice) => save('voice', { voice })} options={[...(sorted.some((x) => x.name === v.voice) ? [] : [{ value: v.voice, label: v.voice }]), ...sorted.map((x) => ({ value: x.name, label: `${x.name.split(' (')[0]}, ${language(x.locale)}` }))]} />
            <IconButton icon={speaking ? Square : Play} label={speaking ? 'Parar' : 'Escuchar una muestra'} onClick={() => (speaking ? stopSpeaking() : speak('muestra', 'Hola. Así sonarán mis respuestas cuando me pidas que las lea en voz alta.'))} />
          </span>
        </Setting>
        <Setting title="Velocidad" hint="Palabras por minuto.">
          <Num label="Palabras por minuto" value={v.rate} min={90} max={360} step={5} onSave={(rate) => save('voice', { rate })} />
        </Setting>
        <Setting title="Leer las respuestas en voz alta" hint="Solo cuando le has hablado con el micrófono. Puedes interrumpirla en cualquier momento.">
          <Switch checked={v.speak_replies} label="Leer las respuestas en voz alta" onChange={(speak_replies) => save('voice', { speak_replies })} />
        </Setting>
      </Panel>
      <Panel
        title="Historial de voz"
        extra={
          history.data?.length ? (
            <Button size="s" variant="ghost" icon={Trash2} onClick={() => attempt(api.clear('/voice/history').then(() => refresh('/voice/history')), 'Historial de voz borrado')}>
              Borrar
            </Button>
          ) : undefined
        }
      >
        <Load of={history}>
          {(items) =>
            items.length ? (
              <div className="list bleed">
                {items.slice(0, 30).map((h) => (
                  <div key={h.id} className="line">
                    <span className="grow clip-2">{h.text}</span>
                    <span className="small dim">{h.kind === 'stt' ? 'Tú' : 'JARVIS'}</span>
                    <span className="small dim num">{h.audio_ms ? duration(h.audio_ms / 1000) : ''}</span>
                    <span className="small dim">{ago(h.created_at)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="soft">
                Aquí queda el texto de lo que dictes y de lo que JARVIS lea, nunca el audio. Empieza desde el{' '}
                <Link to="/chat" className="link">
                  chat
                </Link>
                .
              </p>
            )
          }
        </Load>
      </Panel>
    </>
  )
}

