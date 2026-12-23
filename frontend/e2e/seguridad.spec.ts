import { createServer } from 'node:http'
import { once } from 'node:events'
import type { AddressInfo } from 'node:net'
import { expect, test } from './jarvis'

test.use({ scenario: 'seguridad', quiet: [/CORS|ERR_FAILED|403|421|WebSocket|frame|Content Security Policy|Refused|access control checks/i] })

test('otra página web abierta en el mismo navegador no puede leer ni mandar nada', async ({ page, jarvis }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  const foreign = createServer((_, res) => res.setHeader('content-type', 'text/html').end('<h1>Otra web</h1>')).listen(0, '127.0.0.1')
  await once(foreign, 'listening')
  try {
    await page.goto(`http://127.0.0.1:${(foreign.address() as AddressInfo).port}/`)
    const seen = await page.evaluate(async (url) => {
      const attempt = (path: string, init: RequestInit = {}) => fetch(url + path, { credentials: 'include', ...init }).then((r) => `leído ${r.status}`, () => 'bloqueado')
      const socket = new Promise((done) => {
        const ws = new WebSocket(`${url.replace('http', 'ws')}/api/ws`)
        ws.onmessage = () => done('leído')
        ws.onclose = () => done('bloqueado')
      })
      return Promise.all([attempt('/api/overview'), attempt('/api/memories'), attempt('/api/projects', { method: 'POST', body: '{"name":"intruso"}', headers: { 'content-type': 'text/plain' }, mode: 'cors' }), socket])
    }, jarvis.url)
    expect(seen).toEqual(['bloqueado', 'bloqueado', 'bloqueado', 'bloqueado'])
  } finally {
    foreign.close()
  }
  await page.goto('/projects')
  await expect(page.getByRole('main')).not.toContainText('intruso')
})

test('no se deja incrustar en otra página ni responde a otro nombre de equipo', async ({ page, jarvis }) => {
  const home = await page.request.get('/')
  expect(home.headers()['content-security-policy']).toContain("frame-ancestors 'self'")
  expect(home.headers()['content-security-policy']).toContain("script-src 'self'")
  const renamed = await page.request.get(`${jarvis.url.replace('127.0.0.1', 'localhost')}/api/health`)
  expect([200, 421]).toContain(renamed.status())
  const rebound = await page.request.get('/api/overview', { headers: { host: 'atacante.example' } }).catch(() => null)
  if (rebound) expect(rebound.status()).not.toBe(200)
})
