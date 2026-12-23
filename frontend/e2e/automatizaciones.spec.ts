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

test('un recordatorio pedido en el chat queda programado, y quitarlo pide permiso', async ({ page }) => {
  const ask = async (text: string) => {
    await page.goto('/chat')
    await page.getByRole('textbox', { name: 'Mensaje' }).fill(text)
    await page.keyboard.press('Enter')
  }
  await ask('Recuérdame llamar al gestor mañana a las 9')
  await expect(page.getByRole('main')).toContainText('te avisaré mañana a las 9:00')
  await page.goto('/automation')
  const line = page.locator('.flow-line').filter({ hasText: 'Llamar al gestor' })
  await expect(line).toContainText(/El .+, a las 9:00, (mañana|dentro de \d+ horas)/) // de noche faltan menos de doce horas
  await expect(line.getByRole('switch')).toBeChecked()
  await ask('Quita el recordatorio del gestor')
  const permit = page.getByRole('article', { name: /^Permiso:/ })
  await expect(permit).toContainText('Llamar al gestor: mañana')
  await permit.getByRole('button', { name: 'Denegar' }).click()
  await permit.getByRole('button', { name: 'Denegar' }).click()
  // El modelo de prueba lo da por hecho igualmente. La pantalla no.
  await expect(page.getByRole('main')).toContainText('No se ha hecho: quitar recordatorio.')
  await ask('Quita el recordatorio del gestor')
  await permit.getByRole('button', { name: 'Permitir', exact: true }).click()
  await expect(page.getByRole('main')).toContainText('El recordatorio ya no está')
  await expect(page.getByRole('main')).not.toContainText('No se ha hecho')
  expect((await data(page, '/automations')).some((a: any) => a.name === 'Llamar al gestor')).toBe(false)
})

test('la plantilla de recordatorio pide la fecha, no admite una pasada y avisa de lo que falta', async ({ page }) => {
  await page.goto('/automation')
  await page.getByRole('button', { name: 'Recordarme algo' }).click()
  await expect(page).toHaveURL(/\/automation\/.+/)
  const panel = page.getByRole('complementary', { name: 'Configuración del bloque' })
  const start = page.locator('.react-flow__node').first()
  await start.click()
  const when = panel.getByLabel('Día y hora')
  await when.fill('2020-01-01T09:00')
  await expect(panel).toContainText('Esa fecha ya ha pasado')
  const next = new Date(Date.now() + 3 * 86_400_000)
  const day = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`
  await when.fill(`${day}T18:30`)
  await expect(panel).not.toContainText('Esa fecha ya ha pasado')
  await expect(start).toContainText('a las 18:30')
  await page.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Guardado' })).toBeVisible()
  await page.getByRole('switch', { name: 'Flujo activado' }).click()
  await expect(page.getByRole('switch', { name: 'Flujo activado' })).toBeChecked()
  const saved = (await data(page, '/automations')).find((a: any) => a.name.startsWith('Recordarme'))
  expect(saved.enabled && saved.graph.nodes[0].config.at).toBe(`${day}T18:30`)
})

test('un horario puede tener varios días, principio y final', async ({ page }) => {
  await page.goto('/automation')
  const graph = {
    nodes: [
      { id: 'n1', type: 'trigger.schedule', label: '', config: { cron: '0 19 * * 2,4' }, position: { x: 0, y: 0 } },
      { id: 'n2', type: 'action.notify', label: '', config: { title: 'Ir al gimnasio' }, position: { x: 350, y: 0 } },
    ],
    edges: [{ id: 'e1', source: 'n1', target: 'n2', branch: '' }],
  }
  const headers = { origin: new URL(page.url()).origin }
  const { id } = await (await page.request.post('/api/automations', { data: { name: 'Gimnasio', graph }, headers })).json()
  await page.goto(`/automation/${id}`)
  const start = page.locator('.react-flow__node').first()
  await expect(start).toContainText('Cada martes y jueves a las 19:00')
  await start.click()
  const panel = page.getByRole('complementary', { name: 'Configuración del bloque' })
  const days = panel.getByRole('group', { name: 'Días' })
  await expect(days.locator('[aria-pressed=true]')).toHaveText(['M', 'J'])
  await days.getByRole('button', { name: 'Sábado' }).click()
  await days.getByRole('button', { name: 'Martes' }).click()
  await expect(start).toContainText('Cada jueves y sábado a las 19:00')
  await panel.getByText('Con principio o final').click()
  await panel.getByLabel('Hasta').fill('2020-01-01T10:00')
  await expect(panel).toContainText('Esa fecha ya ha pasado')
  await panel.getByLabel('Hasta').fill('2099-06-30T23:59')
  await expect(panel).not.toContainText('Esa fecha ya ha pasado')
  await expect(start).toContainText('hasta el 30 de junio de 2099')
  await page.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Guardado' })).toBeVisible()
  await page.getByRole('switch', { name: 'Flujo activado' }).click()
  await expect(page.getByRole('switch', { name: 'Flujo activado' })).toBeChecked()
  const saved = (await data(page, '/automations')).find((a: any) => a.id === id)
  expect(saved.graph.nodes[0].config).toMatchObject({ cron: '0 19 * * 4,6', until: '2099-06-30T23:59' })
  expect([4, 6]).toContain(new Date(saved.next_run_at).getDay())
})

test('los recordatorios cumplidos se apartan y se pueden borrar juntos', async ({ page }) => {
  await page.goto('/automation')
  const graph = {
    nodes: [
      { id: 'n1', type: 'trigger.once', label: '', config: { at: '2026-01-05T09:00' }, position: { x: 0, y: 0 } },
      { id: 'n2', type: 'action.notify', label: '', config: { title: 'Pagar el seguro' }, position: { x: 350, y: 0 } },
    ],
    edges: [{ id: 'e1', source: 'n1', target: 'n2', branch: '' }],
  }
  const headers = { origin: new URL(page.url()).origin }
  const { id } = await (await page.request.post('/api/automations', { data: { name: 'Pagar el seguro', graph }, headers })).json()
  const late = await page.request.post(`/api/automations/${id}/enable`, { data: {}, headers })
  expect((await late.json()).message).toContain('ya ha pasado')
  await page.request.post(`/api/automations/${id}/run`, { data: {}, headers })
  const done = page.locator('details').filter({ hasText: '1 recordatorio cumplido' })
  await expect(done).toBeVisible()
  await expect(done.getByText('Pagar el seguro')).toBeHidden()
  await done.locator('summary').click()
  await expect(done.getByText('Pagar el seguro')).toBeVisible()
  await done.getByRole('button', { name: 'Eliminar los cumplidos' }).click()
  await dialog(page).getByRole('button', { name: 'Eliminar' }).click()
  await expect(done).toHaveCount(0)
  await page.goto('/automation?view=runs')
  await expect(page.getByRole('main')).not.toContainText('Pagar el seguro')
})
