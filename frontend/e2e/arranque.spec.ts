import { data, expect, test } from './jarvis'

test.use({ scenario: 'arranque', flags: ['--vacio', '--sin-modelos'], quiet: [/WebSocket|ERR_CONNECTION|Failed to load resource/] })

test('si no hay servidor al abrir una página, lo dice en vez de quedarse cargando', async ({ page }) => {
  await page.routeWebSocket('**/api/ws', (ws) => ws.close())
  await page.route('**/api/**', (r) => r.abort())
  for (const path of ['/', '/projects', '/automation']) {
    await page.goto(path)
    await expect(page.getByRole('main')).toContainText('JARVIS no responde', { timeout: 15_000 })
  }
  await page.unroute('**/api/**')
  await page.getByRole('button', { name: 'Reintentar' }).first().click()
  await expect(page.getByRole('main')).not.toContainText('JARVIS no responde')
})

test('recién instalado, sin modelos, dice qué falta y no finge que funciona', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Falta el modelo')
  await page.goto('/chat')
  await page.getByRole('textbox', { name: 'Mensaje' }).fill('Hola')
  await page.getByRole('button', { name: 'Enviar' }).click()
  await expect(page.getByRole('button', { name: /Reintentar|Volver a intentar/ })).toBeVisible({ timeout: 20_000 })
  const id = page.url().split('/').at(-1)
  const last = (await data(page, `/conversations/${id}`)).items.at(-1)
  expect(last.status).toBe('error')
})

test('sin modelo de significado, la búsqueda por palabras sigue y lo avisa', async ({ page }) => {
  await page.goto('/knowledge')
  await page.locator('input[type=file]').first().setInputFiles({ name: 'nota.txt', mimeType: 'text/plain', buffer: Buffer.from('El tren sale a las nueve de la estación del Norte.') })
  await expect.poll(async () => (await data(page, '/documents')).items[0]?.chunk_count ?? (await data(page, '/documents')).items[0]?.chunks, { timeout: 15_000 }).toBeGreaterThan(0)
  await page.getByRole('searchbox', { name: /Buscar en lo que dicen/ }).fill('tren estación')
  await expect(page.getByRole('main')).toContainText('solo busco por palabras exactas')
  await expect(page.getByRole('main')).toContainText('sale a las nueve')
})

test('si el servidor se cae, lo dice; al volver, se recupera sola y sin perder nada', async ({ page, jarvis }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Falta el modelo')
  const made = await page.request.post('/api/projects', { data: { name: 'Sobrevive al corte' }, headers: { origin: new URL(page.url()).origin } })
  expect(made.ok()).toBe(true)
  const back = jarvis.crash()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Sin conexión')
  await back
  await expect(page.getByRole('heading', { level: 1 })).not.toHaveText('Sin conexión', { timeout: 20_000 })
  await page.getByRole('navigation', { name: 'Secciones' }).first().getByRole('link', { name: /^Projects/ }).click()
  await expect(page.getByRole('main')).toContainText('Sobrevive al corte')
})
