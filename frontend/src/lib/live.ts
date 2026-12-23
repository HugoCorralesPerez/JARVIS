/** Conexión en directo: traduce cada suceso del servidor en estado y en datos que hay que volver a pedir. */
import { client, refresh } from './data'
import { toast, useLive } from './store'
import type { ConversationDetail, JarvisEvent, Overview } from './types'

const AFFECTS: [prefix: string, paths: string[]][] = [
  ['chat.', ['/conversations']],
  ['run.', ['/runs', '/overview', '/agents', '/tool-calls']],
  ['tool.', ['/tool-calls', '/metrics']],
  ['approval.', ['/approvals', '/overview', '/runs']],
  ['artifact.', ['/artifacts', '/runs', '/projects']],
  ['task.', ['/projects', '/tasks', '/overview', '/agents/']],
  ['project.', ['/projects', '/overview']],
  ['automation.', ['/automations', '/automation-runs', '/overview']],
  ['document.', ['/documents', '/overview', '/knowledge']],
  ['knowledge.', ['/documents', '/overview']],
  ['memory.', ['/memories', '/overview']],
  ['agent.updated', ['/agents', '/overview', '/tools']],
  ['agent.created', ['/agents', '/overview', '/tools']],
  ['agent.deleted', ['/agents', '/overview', '/tools']],
  ['model.download', ['/models']],
  ['model.progress', ['/models']],
  ['model.call', ['/metrics', '/models']],
  ['settings.', ['/settings', '/tools', '/models', '/voice']],
  ['notification.', ['/notifications', '/overview']],
  ['backup.', ['/backups']],
]
/** Llegan a ráfagas y no cambian ninguna lista. */
const SILENT = new Set(['chat.delta', 'chat.reset', 'agent.activity', 'model.busy', 'model.idle', 'run.usage'])

export const affected = (type: string) => AFFECTS.filter(([prefix]) => type.startsWith(prefix)).flatMap(([, paths]) => paths)

const pending = new Set<string>()
let flushing = 0
function invalidate(paths: string[]) {
  for (const path of paths) pending.add(path)
  flushing ||= window.setTimeout(() => {
    flushing = 0
    const batch = [...pending]
    pending.clear()
    void refresh(...batch)
    // «Actividad» lee de todo, así que se refresca con el mismo ritmo.
    void refresh('/events')
  }, 220)
}

let deltas: Record<string, string> = {}
let painting = 0
function paint() {
  painting = 0
  const batch = deltas
  deltas = {}
  useLive.setState((s) => {
    const drafts = { ...s.drafts }
    for (const [id, text] of Object.entries(batch)) drafts[id] = (drafts[id] ?? '') + text
    return { drafts }
  })
}

export function handle(event: JarvisEvent) {
  const { type, data } = event
  switch (type) {
    case 'chat.delta':
      deltas[data.message_id] = (deltas[data.message_id] ?? '') + data.text
      painting ||= requestAnimationFrame(paint)
      return
    case 'chat.reset':
      delete deltas[data.message_id]
      useLive.setState((s) => ({ drafts: { ...s.drafts, [data.message_id]: '' } }))
      return
    case 'chat.message': {
      // El mensaje viaja entero en el suceso: se coloca directamente, sin otra petición.
      const { message } = data
      client.setQueryData<ConversationDetail>([`/conversations/${message.conversation_id}`], (old) => {
        if (!old) return old
        const known = old.items.some((m) => m.id === message.id)
        return { ...old, items: known ? old.items.map((m) => (m.id === message.id ? message : m)) : [...old.items, message] }
      })
      if (message.status !== 'streaming') {
        delete deltas[message.id]
        useLive.setState((s) => {
          const { [message.id]: _, ...drafts } = s.drafts
          return { drafts }
        })
      }
      break
    }
    case 'agent.activity':
      useLive.setState((s) => ({ activity: { ...s.activity, [data.agent_id]: { state: data.state, detail: data.detail, run_id: event.run_id } } }))
      return
    case 'model.busy':
      useLive.setState({ model: { model: data.model, role: data.role } })
      return
    case 'model.idle':
      useLive.setState({ model: null })
      return
    case 'notification.new':
      toast(data.title, data.level, { detail: data.body, link: data.link })
      break
    case 'system.resync':
      void client.invalidateQueries()
      return
  }
  if (!SILENT.has(type)) invalidate(affected(type))
}

async function synchronize() {
  void client.invalidateQueries()
  const overview = await client.fetchQuery<Overview>({ queryKey: ['/overview'], staleTime: 0 }).catch(() => null)
  if (overview) useLive.setState({ activity: Object.fromEntries(overview.agents.map((a) => [a.id, a.activity])), model: null })
}

export function connect() {
  let retries = 0
  let beat = 0
  const open = () => {
    const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`)
    socket.onopen = () => {
      const recovered = useLive.getState().link === 'offline'
      retries = 0
      useLive.setState({ link: 'online' })
      beat = window.setInterval(() => socket.send('{}'), 25_000)
      if (recovered) toast('Conexión recuperada')
      void synchronize()
    }
    socket.onmessage = ({ data }) => handle(JSON.parse(data))
    socket.onclose = () => {
      clearInterval(beat)
      if (++retries > 1) useLive.setState({ link: 'offline', model: null })
      window.setTimeout(open, Math.min(500 * 2 ** retries, 8000))
    }
  }
  open()
}
