/** Arranque compartido por las pruebas de navegador. */
import { spawn, type ChildProcess } from 'node:child_process'
import { once } from 'node:events'
import { createInterface } from 'node:readline'
import { test as base, expect, type Locator, type Page } from '@playwright/test'

const ROOT = process.env.JARVIS_ROOT!

export interface Jarvis {
  url: string
  /** Mata el servidor en seco y espera a que vuelva con los mismos datos. */
  crash: () => Promise<void>
}
interface Options {
  /** Nombre del grupo: cada uno recibe su propio servidor. */
  scenario: string
  flags: string[]
}

export const test = base.extend<{ quiet: RegExp[]; watch: void }, Options & { jarvis: Jarvis }>({
  scenario: ['', { option: true, scope: 'worker' }],
  flags: [[], { option: true, scope: 'worker' }],
  jarvis: [
    async ({ flags }, use, info) => {
      const port = 8500 + info.parallelIndex
      const child: ChildProcess = spawn(`${ROOT}/backend/.venv/bin/python`, [`${ROOT}/tests/demo.py`, '--port', String(port), ...flags], { stdio: ['ignore', 'pipe', 'inherit'] })
      const lines = createInterface({ input: child.stdout! })
      const ready = async () => void (await Promise.race([once(lines, 'line'), once(child, 'exit').then(() => Promise.reject(new Error('JARVIS no ha arrancado')))]))
      await ready()
      await use({
        url: `http://127.0.0.1:${port}`,
        crash: async () => {
          child.kill('SIGUSR1')
          await ready()
        },
      })
      child.kill('SIGTERM')
      await once(child, 'exit')
    },
    { scope: 'worker', timeout: 60_000 },
  ],
  baseURL: async ({ jarvis }, use) => use(jarvis.url),
  /** Errores de consola que una prueba provoca a propósito. */
  quiet: [[], { option: true }],
  /** Ninguna prueba se da por buena si la página ha dado errores por debajo. */
  watch: [
    async ({ page, quiet }, use) => {
      const problems: string[] = []
      page.on('pageerror', (e) => problems.push(e.message))
      page.on('console', (m) => m.type() === 'error' && !quiet.some((q) => q.test(m.text())) && problems.push(m.text()))
      await use()
      expect(problems, 'errores en la consola del navegador').toEqual([])
    },
    { auto: true },
  ],
})
export { expect }

/** Mira en el servidor lo que la pantalla dice que ha pasado. */
export const data = async <T = any>(page: Page, path: string): Promise<T> => {
  const response = await page.request.get(`/api${path}`)
  expect(response.ok(), path).toBe(true)
  return response.json()
}
export const send = async <T = any>(page: Page, path: string, body: unknown = {}): Promise<T> => {
  const response = await page.request.post(`/api${path}`, { data: body, headers: { origin: new URL(page.url()).origin } })
  expect(response.ok(), `${path}: ${await response.text()}`).toBe(true)
  return response.status() === 204 ? (undefined as T) : response.json()
}
export const dialog = (page: Page): Locator => page.getByRole('dialog')
/** Aviso breve con este texto. */
export const said = (page: Page, text: string | RegExp): Locator => page.locator('.toast', { hasText: text }).first()
