import { CheckCheck } from 'lucide-react'
import { useNavigate } from 'react-router'
import { api } from '../lib/api'
import { refresh, useApi } from '../lib/data'
import { ago } from '../lib/format'
import { attempt } from '../lib/store'
import type { Approval, Notification } from '../lib/types'
import { Button, Dot, Empty, Layer, Load, useNow } from '../ui'
import { ApprovalList } from './approval'

const TONE = { success: 'good', info: 'cold', warning: 'warm', error: 'bad' } as const

export function Inbox({ onClose }: { onClose: () => void }) {
  const approvals = useApi<Approval[]>('/approvals?status=pending')
  const notes = useApi<Notification[]>('/notifications')
  const navigate = useNavigate()
  const now = useNow()
  const read = (ids: string[] | null) => attempt(api.post('/notifications/read', { ids }).then(() => refresh('/notifications', '/overview')))
  const unread = notes.data?.some((n) => !n.read)

  return (
    <Layer kind="drawer" title="Bandeja" onClose={onClose} width={580}>
      <div className="stack" style={{ gap: 26 }}>
        <Load of={approvals}>
          {(items) =>
            items.length ? (
              <section className="stack">
                <h3 className="sub">Esperan tu decisión</h3>
                <ApprovalList items={items} />
              </section>
            ) : (
              <Empty title="Nada espera tu decisión">
                <p>Cuando un agente necesite permiso, lo verás aquí con el detalle exacto de lo que va a hacer.</p>
              </Empty>
            )
          }
        </Load>
        <section className="stack" style={{ gap: 6 }}>
          <header className="row">
            <h3 className="sub grow">Avisos</h3>
            {unread && (
              <Button size="s" variant="ghost" icon={CheckCheck} onClick={() => read(null)}>
                Marcar como leídos
              </Button>
            )}
          </header>
          <Load of={notes} height={60}>
            {(items) =>
              items.length ? (
                <div className="list" style={{ marginInline: -12 }}>
                  {items.map((n) => (
                    <button
                      key={n.id}
                      type="button"
                      className="line"
                      style={{ alignItems: 'flex-start', opacity: n.read ? 0.66 : 1 }}
                      onClick={() => {
                        if (!n.read) void read([n.id])
                        if (n.link) {
                          onClose()
                          navigate(n.link)
                        }
                      }}
                    >
                      <span style={{ paddingTop: 7 }}>
                        <Dot tone={n.read ? 'idle' : TONE[n.level]} />
                      </span>
                      <span className="grow">
                        <b style={{ fontWeight: 600 }}>{n.title}</b>
                        {n.body && <span className="small soft clip-2">{n.body}</span>}
                      </span>
                      <span className="small dim">{ago(n.created_at, now)}</span>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="dim small">Todavía no hay avisos.</p>
              )
            }
          </Load>
        </section>
      </div>
    </Layer>
  )
}
