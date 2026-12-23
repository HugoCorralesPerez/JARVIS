import { Archive, Bot, Brain, Cable, Cpu, FolderOpen, type LucideIcon, Mic, RotateCw, ShieldCheck, SlidersHorizontal, Stethoscope } from 'lucide-react'
import { type ReactNode, useEffect, useRef } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { refresh, useApi, useSettings } from '../lib/data'
import { bytes, dateTime, duration } from '../lib/format'
import { attempt } from '../lib/store'
import type { Resources, Settings } from '../lib/types'
import { Button, Checks, copy, cx, Draft, IconButton, Load, PageHead, Panel, Segmented, Setting, Switch } from '../ui'
import { Integrations, Permissions, Voice } from './settings-access'
import { ModelsSection } from './settings-models'
import { Num, save } from './settings-parts'

const SECTIONS: { id: string; name: string; icon: LucideIcon; view: (s: Settings) => ReactNode }[] = [
  { id: 'general', name: 'General', icon: SlidersHorizontal, view: (s) => <General s={s} /> },
  { id: 'models', name: 'Modelos', icon: Cpu, view: (s) => <ModelsSection s={s} /> },
  { id: 'memory', name: 'Memoria', icon: Brain, view: (s) => <Memory s={s} /> },
  { id: 'permissions', name: 'Permisos', icon: ShieldCheck, view: (s) => <Permissions s={s} /> },
  { id: 'autonomy', name: 'Autonomía', icon: Bot, view: (s) => <Autonomy s={s} /> },
  { id: 'integrations', name: 'Integraciones', icon: Cable, view: (s) => <Integrations s={s} /> },
  { id: 'voice', name: 'Voz', icon: Mic, view: (s) => <Voice s={s} /> },
  { id: 'system', name: 'Sistema', icon: Stethoscope, view: (s) => <System s={s} /> },
]

export function SettingsPage() {
  const settings = useSettings()
  const [params, setParams] = useSearchParams()
  const section = SECTIONS.find((x) => x.id === params.get('section')) ?? SECTIONS[0]!
  const nav = useRef<HTMLElement>(null)
  useEffect(() => nav.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' }), [section.id])
  return (
    <div className="stage">
      <PageHead title="Settings" />
      <div className="settings">
        <nav ref={nav} aria-label="Secciones">
          {SECTIONS.map((x) => (
            <button key={x.id} type="button" aria-current={x === section ? 'page' : undefined} onClick={() => setParams({ section: x.id }, { replace: true })}>
              <x.icon size={18} /> {x.name}
            </button>
          ))}
        </nav>
        <div className="stack" style={{ gap: 'var(--gap)', minWidth: 0 }}>
          <Load of={settings}>{(s) => section.view(s)}</Load>
        </div>
      </div>
    </div>
  )
}

/* ── General ───────────────────────────────────────────────────────── */
function General({ s }: { s: Settings }) {
  const g = s.general
  return (
    <Panel title="General">
      <Setting title="Cómo te llama" hint="JARVIS usará este nombre al hablar contigo.">
        <Draft className="s" style={{ width: 220 }} value={g.user_name} maxLength={60} aria-label="Tu nombre" placeholder="Tu nombre" onSave={(user_name) => save('general', { user_name }, 'Guardado')} />
      </Setting>
      <Setting title="Extensión de las respuestas">
        <Segmented
          size="s"
          label="Extensión de las respuestas"
          value={g.reply_style}
          onChange={(reply_style) => save('general', { reply_style })}
          options={[
            { value: 'conciso', label: 'Breves' },
            { value: 'equilibrado', label: 'Equilibradas' },
            { value: 'detallado', label: 'Detalladas' },
          ]}
        />
      </Setting>
      <Setting title="Avisos de macOS" hint="Además de los avisos de esta ventana, muestra una notificación del sistema cuando algo termina, falla o necesita tu permiso.">
        <Switch checked={g.notify_desktop} label="Avisos de macOS" onChange={(notify_desktop) => save('general', { notify_desktop })} />
      </Setting>
    </Panel>
  )
}

/* ── Memoria ───────────────────────────────────────────────────────── */
function Memory({ s }: { s: Settings }) {
  const m = s.memory
  return (
    <Panel
      title="Memoria"
      extra={
        <Link to="/knowledge?view=memory" className="link small">
          Ver lo que recuerda
        </Link>
      }
    >
      <Setting title="Usar la memoria" hint="Si la desactivas, JARVIS no consulta ni guarda recuerdos. Los que hay se conservan.">
        <Switch checked={m.enabled} label="Usar la memoria" onChange={(enabled) => save('memory', { enabled })} />
      </Setting>
      <Setting title="Aprender de las conversaciones" hint="Solo aprende de lo que escribes tú, nunca de los documentos ni de sus propias respuestas. De las conversaciones privadas no aprende nada.">
        <Switch checked={m.auto_extract} disabled={!m.enabled} label="Aprender de las conversaciones" onChange={(auto_extract) => save('memory', { auto_extract })} />
      </Setting>
      <Setting title="Preguntar antes de guardar datos personales" hint="Salud, dinero, familia, creencias y otros datos delicados esperan a que los confirmes.">
        <Switch checked={m.confirm_personal} disabled={!m.enabled} label="Preguntar antes de guardar datos personales" onChange={(confirm_personal) => save('memory', { confirm_personal })} />
      </Setting>
      <Setting title="Importancia mínima para recordar algo" hint="De 1 a 10. Más alta, menos recuerdos y más relevantes.">
        <Num label="Importancia mínima" value={m.min_importance} min={1} max={10} onSave={(min_importance) => save('memory', { min_importance })} />
      </Setting>
      <Setting title="Recuerdos por respuesta" hint="Cuántos puede consultar como mucho en cada mensaje.">
        <Num label="Recuerdos por respuesta" value={m.max_injected} min={0} max={30} onSave={(max_injected) => save('memory', { max_injected })} />
      </Setting>
    </Panel>
  )
}

/* ── Autonomía ─────────────────────────────────────────────────────── */
function Autonomy({ s }: { s: Settings }) {
  const a = s.autonomy
  const set = (change: Partial<Settings['autonomy']>) => save('autonomy', change)
  return (
    <>
      <Panel title="Cómo trabaja por su cuenta">
        <Setting title="Enseñar el plan antes de empezar" hint="Las misiones esperan tu visto bueno y puedes cambiar los pasos.">
          <Switch checked={a.review_plan} label="Enseñar el plan antes de empezar" onChange={(review_plan) => set({ review_plan })} />
        </Setting>
        <Setting title="Revisar cada resultado" hint="El Auditor comprueba lo que entrega cada agente y devuelve lo que no cumple.">
          <Switch checked={a.audit_tasks} label="Revisar cada resultado" onChange={(audit_tasks) => set({ audit_tasks })} />
        </Setting>
        <Setting title="Intentos por paso" hint="Cuántas veces puede hacer un paso, contando la primera, antes de buscar otra salida.">
          <Num label="Intentos por paso" value={a.max_attempts} min={1} max={4} onSave={(max_attempts) => set({ max_attempts })} />
        </Setting>
        <Setting title="Agentes a la vez" hint="En un Mac con 16 GB lo más rápido es 1: los modelos se turnan la misma memoria.">
          <Num label="Agentes a la vez" value={a.max_parallel} min={1} max={4} onSave={(max_parallel) => set({ max_parallel })} />
        </Setting>
        <Setting title="Retomar al abrir JARVIS" hint="Si se cerró a medias, sigue donde estaba. Desactivado, lo deja en pausa hasta que tú decidas.">
          <Switch checked={a.resume_on_start} label="Retomar al abrir JARVIS" onChange={(resume_on_start) => set({ resume_on_start })} />
        </Setting>
        <Setting title="Mantener el Mac despierto" hint="Solo mientras hay un trabajo en marcha. Con menos de un 20 % de batería y sin enchufar, o si cierras la tapa, se duerme y el trabajo sigue al despertar.">
          <Switch checked={a.keep_awake} label="Mantener el Mac despierto" onChange={(keep_awake) => set({ keep_awake })} />
        </Setting>
      </Panel>
      <Panel title="Límites de cada trabajo">
        <p className="soft" style={{ marginBottom: 6, maxWidth: '68ch' }}>
          Al llegar a cualquiera de ellos, el trabajo se detiene y entrega lo que tenga. Puedes ajustarlos en cada misión.
        </p>
        <Setting title="Tiempo de trabajo">
          <Num label="Minutos" unit="min" value={a.max_minutes} min={1} max={480} onSave={(max_minutes) => set({ max_minutes })} />
        </Setting>
        <Setting title="Consultas al modelo">
          <Num label="Consultas" value={a.max_llm_calls} min={4} max={1000} onSave={(max_llm_calls) => set({ max_llm_calls })} />
        </Setting>
        <Setting title="Usos de herramientas">
          <Num label="Usos de herramientas" value={a.max_tool_calls} min={4} max={2000} onSave={(max_tool_calls) => set({ max_tool_calls })} />
        </Setting>
        <Setting title="Tokens">
          <Num label="Tokens" value={a.max_tokens} min={5000} max={10_000_000} step={5000} onSave={(max_tokens) => set({ max_tokens })} />
        </Setting>
      </Panel>
    </>
  )
}

/* ── Sistema ───────────────────────────────────────────────────────── */
function System({ s }: { s: Settings }) {
  const doctor = useApi<{ name: string; ok: boolean; detail: string }[]>('/doctor')
  const backups = useApi<{ name: string; size: number; created_at: number }[]>('/backups')
  const { data: resources } = useApi<Resources>('/resources', { every: 10_000 })
  const { data: health } = useApi<{ version: string }>('/health')
  return (
    <>
      <Panel title="Diagnóstico" extra={<IconButton icon={RotateCw} size="s" label="Comprobar otra vez" onClick={() => refresh('/doctor')} />}>
        <Load of={doctor}>{(items) => <Checks items={items.map((d) => ({ text: d.name, detail: d.detail, ok: d.ok }))} />}</Load>
      </Panel>
      <Panel
        title="Copias de seguridad"
        extra={
          <Button size="s" icon={Archive} onClick={() => attempt(api.post('/backups').then(() => refresh('/backups')), 'Copia creada')}>
            Hacer una ahora
          </Button>
        }
      >
        <p className="soft" style={{ marginBottom: 10, maxWidth: '68ch' }}>
          Se guarda una al día con conversaciones, memoria, proyectos y ajustes. Para volver a una copia, cierra JARVIS y ejecuta en Terminal <code className="mono">./jarvis restore</code> seguido de su nombre.
        </p>
        <Load of={backups}>
          {(items) =>
            items.length ? (
              <div className="list bleed">
                {items.slice(0, 10).map((b) => (
                  <div key={b.name} className="line">
                    <span className="grow">
                      <span style={{ display: 'block' }}>{dateTime(b.created_at)}</span>
                      <span className="small dim mono clip" style={{ display: 'block' }}>
                        {b.name}
                      </span>
                    </span>
                    <span className="small soft">{bytes(b.size)}</span>
                    <Button size="s" variant="ghost" onClick={() => attempt(copy(`./jarvis restore ${b.name}`), 'Orden copiada')}>
                      Copiar orden
                    </Button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="soft">Todavía no hay ninguna.</p>
            )
          }
        </Load>
      </Panel>
      <Panel title="Esta instalación">
        <dl className="facts">
          <dt>Versión</dt>
          <dd>{health?.version}</dd>
          <dt>Dirección</dt>
          <dd className="mono">http://127.0.0.1:{s._info.port}</dd>
          <dt>Datos</dt>
          <dd className="mono">{s._info.data_dir}</dd>
          {resources && (
            <>
              <dt>En marcha</dt>
              <dd>{duration(resources.process.uptime_s)}</dd>
              <dt>Memoria que ocupa</dt>
              <dd>{bytes(resources.process.memory)}, sin contar los modelos</dd>
            </>
          )}
        </dl>
        <p className={cx('small dim')} style={{ marginTop: 12, maxWidth: '68ch' }}>
          <FolderOpen size={14} style={{ verticalAlign: -2 }} /> Solo escucha en este Mac: ningún otro equipo de la red puede conectarse.
        </p>
      </Panel>
    </>
  )
}
