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
  /** El motor de Safari da por interrumpida una visita si empieza milisegundos después de la anterior. Nadie navega así: se repite. */
  page: async ({ page, browserName }, use) => {
    const visit = page.goto.bind(page)
    if (browserName === 'webkit') page.goto = (url, options) => visit(url, options).catch((e) => (/interrupted/.test(String(e)) ? visit(url, options) : Promise.reject(e)))
    await use(page)
  },
  /** Errores de consola que una prueba provoca a propósito. */
  quiet: [[], { option: true }],
  /** Ninguna prueba se da por buena si la página ha dado errores por debajo. */
  watch: [
    async ({ page, quiet }, use) => {
      const problems: string[] = []
      page.on('pageerror', (e) => problems.push(e.message))
      // Las pruebas no suenan. Chrome se abre ya sin sonido; el motor de Safari no tiene esa opción.
      await page.addInitScript(() => {
        const play = HTMLMediaElement.prototype.play
        HTMLMediaElement.prototype.play = function () {
          this.muted = true
          return play.call(this)
        }
      })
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
export const dialog = (page: Page): Locator => page.getByRole('dialog')
/** Aviso breve con este texto. */
export const said = (page: Page, text: string | RegExp): Locator => page.locator('.toast', { hasText: text }).first()
