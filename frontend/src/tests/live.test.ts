import { afterEach, describe, expect, it, vi } from 'vitest'
import { client } from '../lib/data'
import { affected, connect } from '../lib/live'
import { useLive } from '../lib/store'

const overview = { agents: [{ id: 'coder', activity: { state: 'working', detail: 'Probando' } }] }
const sockets: any[] = []

function browser(reply: () => Promise<Response>) {
  const asked = vi.fn((_path: string) => reply())
  vi.stubGlobal('window', globalThis)
  vi.stubGlobal('location', { protocol: 'http:', host: '127.0.0.1:8420' })
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: () => {}, removeItem: () => {} })
  vi.stubGlobal('fetch', asked)
  vi.stubGlobal('WebSocket', class { constructor(readonly url: string) { sockets.push(this) } send() {} }) // prettier-ignore
  return asked
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  client.clear()
  sockets.length = 0
  useLive.setState({ link: 'connecting', activity: {}, model: null })
})

describe('conexión en directo', () => {
  it('si se abre antes que la pantalla, pide el resumen al momento y no lo repite', async () => {
    vi.useFakeTimers()
    const asked = browser(async () => Response.json(overview))
    connect()
    sockets[0].onopen()
    await vi.advanceTimersByTimeAsync(20)
    expect(asked.mock.calls.map(([path]) => path)).toEqual(['/api/overview'])
    expect(useLive.getState()).toMatchObject({ link: 'online', activity: { coder: { state: 'working' } } })
    expect(client.getQueryData(['/overview'])).toEqual(overview)
  })

  it('un tropiezo no es una caída; dos seguidos sí, y al volver se recupera', async () => {
    vi.useFakeTimers()
    browser(async () => Response.json(overview))
    connect()
    sockets[0].onopen()
    sockets[0].onclose()
    expect(useLive.getState().link).toBe('online')
    await vi.advanceTimersByTimeAsync(1000)
    sockets[1].onclose()
    expect(useLive.getState().link).toBe('offline')
    await vi.advanceTimersByTimeAsync(2000)
    sockets[2].onopen()
    expect(useLive.getState().link).toBe('online')
    expect(sockets).toHaveLength(3)
  })

  it('cada suceso refresca solo lo que toca', () => {
    expect(affected('memory.created')).toEqual(['/memories', '/overview'])
    expect(affected('model.call')).toEqual(['/metrics', '/models'])
    expect(affected('algo.desconocido')).toEqual([])
  })
})
