import { Link } from 'react-router'
import type { Mood } from '../app/shell'
import { ACTIVITY } from '../lib/labels'
import { useLive } from '../lib/store'
import type { Overview } from '../lib/types'
import { AgentFace, cx } from '../ui'

/** El equipo en directo: cada línea se enciende solo mientras ese agente trabaja de verdad o espera tu permiso. */
export function Core({ overview, mood }: { overview: Overview; mood: Mood }) {
  const live = useLive((s) => s.activity)
  const team = overview.agents.filter((a) => a.id !== 'jarvis')
  const state = (id: string) => live[id] ?? overview.agents.find((a) => a.id === id)?.activity ?? { state: 'idle' as const }
  const own = state('jarvis')
  const place = (i: number) => {
    const angle = (i / team.length) * 2 * Math.PI - Math.PI / 2 + (team.length % 2 ? 0 : Math.PI / team.length)
    return { x: 50 + 38 * Math.cos(angle), y: 47 + 36 * Math.sin(angle) }
  }
  return (
    <div className={cx('core', mood.offline && 'off')}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
        {team.map((agent, i) => {
          const { x, y } = place(i)
          const bend = { x: 50 + (x - 50) * 0.5 - (y - 47) * 0.16, y: 47 + (y - 47) * 0.5 + (x - 50) * 0.16 }
          const { state: s } = state(agent.id)
          return <path key={agent.id} className={cx('beam', s)} d={`M50,47 Q${bend.x},${bend.y} ${x},${y}`} vectorEffect="non-scaling-stroke" />
        })}
      </svg>
      <Link to="/chat" className={cx('orb', own.state)} aria-label={`JARVIS: ${ACTIVITY[own.state]}. Abrir el chat`}>
        <i />
      </Link>
      {team.map((agent, i) => {
        const { x, y } = place(i)
        const activity = state(agent.id)
        const busy = activity.state !== 'idle'
        return (
          <Link key={agent.id} to={`/agents/${agent.id}`} className="node" style={{ left: `${x}%`, top: `${y}%` }} title={agent.role}>
            <AgentFace id={agent.id} size="l" activity={activity} enabled={agent.enabled} />
            <b>{agent.name}</b>
            {(busy || !agent.enabled) && <span className="clip">{agent.enabled ? activity.detail || ACTIVITY[activity.state] : 'Desactivado'}</span>}
          </Link>
        )
      })}
    </div>
  )
}
