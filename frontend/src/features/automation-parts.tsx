import { useState } from 'react'
import { api } from '../lib/api'
import { refresh } from '../lib/data'
import type { Tone } from '../lib/labels'
import { attempt, toast } from '../lib/store'
import type { Automation, AutomationDetail, Problem, Sensitive } from '../lib/types'
import { Button, Layer, Switch } from '../ui'

export const AUTOMATION_STATUS: Record<string, { name: string; tone: Tone }> = {
  running: { name: 'En marcha', tone: 'cold' },
  waiting_approval: { name: 'Espera tu respuesta', tone: 'warm' },
  completed: { name: 'Terminada', tone: 'good' },
  failed: { name: 'Falló', tone: 'bad' },
  cancelled: { name: 'Cancelada', tone: 'idle' },
}

/** Activa o desactiva. Si el flujo hace algo delicado, antes pregunta qué puede hacer sin consultarte. */
export async function toggle(automation: Pick<AutomationDetail, 'id' | 'name'> & { problems?: Problem[]; sensitive?: Sensitive[] }, on: boolean, ask: (s: Sensitive[]) => void) {
  if (!on) {
    await attempt(api.post(`/automations/${automation.id}/disable`).then(() => refresh('/automations', '/overview')), `«${automation.name}» desactivada`)
    return
  }
  const problems = automation.problems ?? []
  if (problems.length) {
    toast('Antes hay que completar el flujo', 'warning', { detail: problems.map((p) => p.message).slice(0, 3).join(' · '), link: `/automation/${automation.id}` })
    return
  }
  if (automation.sensitive?.length) return ask(automation.sensitive)
  await enable(automation, [])
}

const enable = (automation: Pick<Automation, 'id' | 'name'>, authorize: string[]) =>
  attempt(api.post(`/automations/${automation.id}/enable`, { authorize }).then(() => refresh('/automations', '/overview')), `«${automation.name}» activada`)

export function EnableDialog({ automation, sensitive, onClose }: { automation: Pick<Automation, 'id' | 'name'>; sensitive: Sensitive[]; onClose: () => void }) {
  const [allowed, setAllowed] = useState<string[]>([])
  return (
    <Layer
      title="Este flujo hace acciones delicadas"
      width={560}
      onClose={onClose}
      foot={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={async () => (await enable(automation, allowed)) && onClose()}>
            Activar
          </Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 18 }}>
        <p className="soft">Cada vez que lleguen a uno de estos pasos te pedirán permiso. Puedes autorizar ahora los que siempre hacen exactamente lo mismo; si después cambias el paso, la autorización deja de valer.</p>
        {sensitive.map((s) => (
          <div key={s.node} className="row" style={{ alignItems: 'flex-start', gap: 14 }}>
            <Switch disabled={!s.can_authorize} checked={allowed.includes(s.node)} label={`Autorizar ${s.name}`} onChange={(on) => setAllowed((list) => (on ? [...list, s.node] : list.filter((n) => n !== s.node)))} />
            <div className="grow">
              <b style={{ fontWeight: 580 }}>{s.name}</b>
              <p className="small soft">
                {s.tool}, nivel {s.level}. {s.reason || (allowed.includes(s.node) ? 'Se hará sin preguntar.' : 'Preguntará cada vez.')}
              </p>
              {Object.keys(s.args).length > 0 && <pre className="raw">{JSON.stringify(s.args, null, 2)}</pre>}
            </div>
          </div>
        ))}
      </div>
    </Layer>
  )
}
