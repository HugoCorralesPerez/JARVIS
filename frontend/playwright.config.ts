import { defineConfig } from '@playwright/test'

/** Con JARVIS_BROWSER=webkit se prueba con el motor de Safari en lugar de con Chrome. */
const safari = process.env.JARVIS_BROWSER === 'webkit'

/** Cada archivo de e2e/ arranca su propio JARVIS (servidor real, datos temporales, modelo simulado). Se lanza con scripts/ui.sh e2e. */
export default defineConfig({
  testDir: './e2e',
  outputDir: `${process.env.JARVIS_ROOT}/.runtime/e2e`,
  workers: 6,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  use: {
    // El Chrome ya instalado: así no hay que descargar otro navegador. El motor de Safari, en cambio, se instala aparte.
    ...(safari ? { browserName: 'webkit' as const } : { channel: 'chrome' }),
    locale: 'es-ES',
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    launchOptions: safari ? {} : { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--mute-audio'] },
  },
})
