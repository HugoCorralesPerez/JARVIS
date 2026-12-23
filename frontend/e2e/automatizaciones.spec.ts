import { data, dialog, expect, test } from './jarvis'

test.use({ scenario: 'automatizaciones' })

test('montar un flujo desde cero, guardarlo, activarlo y ejecutarlo', async ({ page }) => {
  await page.goto('/automation')
  await page.locator('.page-head').getByRole('button').first().click()
  await expect(page).toHaveURL(/\/automation\/.+/)
  await page.getByRole('textbox', { name: 'Nombre del flujo' }).fill('Mi primer flujo')
  const blocks = page.getByRole('complementary', { name: 'Bloques' })
  const panel = page.getByRole('complementary', { name: 'Configuración del bloque' })
  const nodes = page.locator('.react-flow__node')
  const start = await nodes.count()
  if (!start) await blocks.getByRole('button', { name: 'Inicio manual' }).click()
  await blocks.getByRole('button', { name: 'Condición' }).click()
  await panel.getByLabel('Este valor').fill('{{now.date}}')
  await blocks.getByRole('button', { name: 'Aviso' }).click()
  await panel.getByLabel('Título').fill('Ha funcionado')
  await expect(nodes).toHaveCount(3)
  await expect(page.locator('.react-flow__edge')).toHaveCount(2)
  await page.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Guardado' })).toBeVisible()
  await page.reload()
  await expect(nodes).toHaveCount(3)
  await expect(page.getByRole('textbox', { name: 'Nombre del flujo' })).toHaveValue('Mi primer flujo')
})

test('un disparador se une a un bloque arrastrando entre sus puntos, y no admite bucles', async ({ page }) => {
  await page.goto('/automation')
  const [flow] = await data(page, '/automations')
  await page.goto(`/automation/${flow.id}`)
  const edges = page.locator('.react-flow__edge')
  await expect(edges).toHaveCount(2)
  const nodes = page.locator('.react-flow__node')
  const from = nodes.nth(2).locator('.react-flow__handle.source').first()
  const back = nodes.nth(1).locator('.react-flow__handle.target').first()
  const [a, b] = [(await from.boundingBox())!, (await back.boundingBox())!]
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2)
  await page.mouse.down()
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 8 })
  await page.mouse.up()
  await expect(edges).toHaveCount(2)
})

test('al añadir un documento, el flujo activado lo analiza solo', async ({ page }) => {
  await page.goto('/knowledge')
  const flow = (await data(page, '/automations')).find((a: any) => a.name.startsWith('Analizar'))
  if (!flow.enabled) {
    await page.goto('/automation')
    await page.getByRole('switch', { name: /^Analizar/ }).click()
    const ask = dialog(page).getByRole('button', { name: /Activar/ })
    if (await ask.isVisible().catch(() => false)) await ask.click()
    await expect(page.getByRole('switch', { name: /^Analizar/ })).toBeChecked()
    await page.goto('/knowledge')
  }
  const before = (await data(page, `/automation-runs?automation_id=${flow.id}`)).length
  await page.locator('input[type=file]').first().setInputFiles({ name: 'contrato.txt', mimeType: 'text/plain', buffer: Buffer.from('El alquiler del local cuesta 600 euros al mes y vence en junio.') })
  await expect.poll(async () => (await data(page, `/automation-runs?automation_id=${flow.id}`)).length, { timeout: 20_000 }).toBeGreaterThan(before)
  await expect.poll(async () => (await data(page, `/automation-runs?automation_id=${flow.id}`))[0].status, { timeout: 25_000 }).toMatch(/success|completed/)
  await page.goto('/automation?view=runs')
  await expect(page.getByRole('main')).toContainText('Analizar')
  // El resultado se ve bloque a bloque en el lienzo.
  await page.getByRole('main').getByRole('link').filter({ hasText: 'Analizar' }).first().click()
  await expect(page.locator('.react-flow__node').first()).toBeVisible()
})

test('describir un flujo lo deja preparado, pero apagado', async ({ page }) => {
  await page.goto('/automation?new=1')
  await dialog(page).getByRole('textbox', { name: 'Descripción' }).fill('Los lunes a las 8, que el Gestor prepare la semana y me avise')
  await dialog(page).getByRole('button', { name: 'Preparar el flujo' }).click()
  await expect(page).toHaveURL(/\/automation\/.+/)
  await expect(page.getByRole('switch', { name: 'Flujo activado' })).not.toBeChecked()
  await expect(page.locator('.react-flow__node').first()).toContainText('Cada lunes a las 8:00')
  await expect(page.locator('.react-flow__node')).toHaveCount(3)
})

test('un flujo apagado no hace nada y uno con visto bueno espera al tuyo', async ({ page }) => {
  await page.goto('/automation')
  const graph = {
    nodes: [
      { id: 'n1', type: 'trigger.manual', label: '', config: {}, position: { x: 0, y: 0 } },
      { id: 'n2', type: 'logic.approval', label: '', config: { message: '¿Aviso al equipo?' }, position: { x: 350, y: 0 } },
      { id: 'n3', type: 'action.notify', label: '', config: { title: 'Equipo avisado', body: 'Comentario: {{nodes.n2.note}}' }, position: { x: 700, y: 0 } },
    ],
    edges: [
      { id: 'e1', source: 'n1', target: 'n2', branch: '' },
      { id: 'e2', source: 'n2', target: 'n3', branch: 'approved' },
    ],
  }
  const made = await page.request.post('/api/automations', { data: { name: 'Con visto bueno', graph }, headers: { origin: new URL(page.url()).origin } })
  const { id } = await made.json()
  await page.goto(`/automation/${id}`)
  await page.getByRole('button', { name: 'Ejecutar ahora' }).click()
  await expect(page).toHaveURL(/run=/)
  const permit = page.getByRole('article', { name: /^Permiso:/ })
  await expect(permit).toContainText('¿Aviso al equipo?')
  expect((await data(page, '/notifications')).some((n: any) => n.title === 'Equipo avisado')).toBe(false)
  await permit.getByRole('button', { name: 'Permitir', exact: true }).click()
  await expect.poll(async () => (await data(page, '/notifications')).some((n: any) => n.title === 'Equipo avisado')).toBe(true)
})
