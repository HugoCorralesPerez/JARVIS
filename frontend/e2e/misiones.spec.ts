import { data, dialog, expect, said, test } from './jarvis'

test.use({ scenario: 'misiones' })

const launch = async (page: import('@playwright/test').Page, goal: string, { plan = true } = {}) => {
  await page.goto('/activity?view=runs&new=1')
  await dialog(page).getByLabel('Qué quieres conseguir').fill(goal)
  if (!plan) await dialog(page).getByRole('switch', { name: /Enseñarme el plan/ }).click()
  await dialog(page).getByRole('button', { name: 'Empezar' }).click()
  await expect(page).toHaveURL(/\/activity\/.+/)
  return page.url().split('/').at(-1)!
}

test('una misión completa: plan, cambios, permiso, archivo y auditoría', async ({ page }) => {
  const id = await launch(page, 'Prepara un informe de lanzamiento con las cifras clave')
  await page.getByRole('button', { name: 'Cambiar el plan antes de aprobarlo' }).click()
  const title = dialog(page).getByRole('textbox', { name: /Título|Paso 1|Qué/ }).first()
  await title.fill('Repasar mis documentos')
  await dialog(page).getByRole('button', { name: /Guardar/ }).click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page.getByRole('article', { name: /^Permiso:/ })).toContainText('Repasar mis documentos')
  await page.getByRole('button', { name: 'Aprobar plan' }).click()

  // Trabajan agentes distintos y el que ejecuta código se para a pedir permiso.
  const permit = page.getByRole('article', { name: /^Permiso:/ }).filter({ hasText: 'sum(range' })
  await expect(permit).toBeVisible({ timeout: 20_000 })
  await permit.getByRole('button', { name: 'Permitir', exact: true }).click()

  await expect(page.locator('main')).toContainText('Terminada', { timeout: 30_000 })
  const run = await data(page, `/runs/${id}`)
  expect(run.tasks.map((t: any) => [t.agent_id, t.status])).toEqual([['researcher', 'completed'], ['analyst', 'completed'], ['strategist', 'completed']])
  expect(run.tasks[0].title).toBe('Repasar mis documentos')
  expect(new Set(run.steps.map((s: any) => s.agent_id)).size).toBeGreaterThanOrEqual(4)

  await page.locator('.panel', { hasText: 'Archivos creados' }).getByText('informe.md').click()
  await expect(dialog(page)).toContainText('Conviene empezar por el catálogo')
  await page.keyboard.press('Escape')
  await page.getByRole('tab', { name: /Lo que se dicen los agentes/ }).click()
  await expect(page.locator('main')).toContainText('da el visto bueno')
})

test('si hay que investigar con internet apagado, lo dice antes de aprobar', async ({ page }) => {
  const id = await launch(page, 'Investiga qué plataforma conviene')
  const card = page.getByRole('article', { name: /^Permiso:/ })
  await expect(card).toContainText('Internet está apagado: la investigación solo contará con tus documentos')
  await card.getByRole('link', { name: 'actívalo' }).click()
  await page.getByRole('switch', { name: 'Permitir consultas a internet' }).click()
  await expect(said(page, 'Internet permitido')).toBeVisible()
  await page.goto(`/activity/${id}`)
  await expect(card.getByRole('button', { name: 'Aprobar plan' })).toBeVisible()
  await expect(card).not.toContainText('Internet está apagado')
  await page.request.patch('/api/settings/integrations', { data: { web: false } })
})

test('pausar detiene de verdad y reanudar sigue donde estaba', async ({ page }) => {
  const id = await launch(page, 'Resume mis documentos y calcula las cifras', { plan: false })
  const permit = page.getByRole('article', { name: /^Permiso:/ })
  await expect(permit).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: 'Pausar' }).click()
  await expect(page.locator('main')).toContainText('En pausa')
  const paused = await data(page, `/runs/${id}`)
  await page.waitForTimeout(1200)
  expect((await data(page, `/runs/${id}`)).steps.length).toBe(paused.steps.length)
  await page.getByRole('button', { name: 'Reanudar' }).click()
  await permit.getByRole('button', { name: 'Permitir', exact: true }).click()
  await expect(page.locator('main')).toContainText('Terminada', { timeout: 30_000 })
})

test.describe('con un corte de por medio', () => {
  test.use({ quiet: [/WebSocket|ERR_CONNECTION|Failed to load resource/] })
  test('si JARVIS se apaga de golpe, la misión sigue al volver', async ({ page, jarvis }) => {
    const id = await launch(page, 'Prepara un informe tras un corte de luz', { plan: false })
    await expect(page.getByRole('article', { name: /^Permiso:/ })).toBeVisible({ timeout: 20_000 })
    await jarvis.crash()
    await page.goto(`/activity/${id}`)
    const permit = page.getByRole('article', { name: /^Permiso:/ })
    await expect(permit).toBeVisible({ timeout: 20_000 })
    await permit.getByRole('button', { name: 'Permitir', exact: true }).click()
    await expect(page.locator('main')).toContainText('Terminada', { timeout: 30_000 })
    const run = await data(page, `/runs/${id}`)
    expect(JSON.stringify(run.artifacts)).toContain('informe.md')
  })
})

test('cancelar corta el trabajo y no deja permisos colgando', async ({ page }) => {
  const id = await launch(page, 'Una misión que voy a cancelar enseguida')
  await expect(page.getByRole('button', { name: 'Aprobar plan' })).toBeVisible()
  await page.getByRole('button', { name: 'Cancelar', exact: true }).click()
  await dialog(page).getByRole('button', { name: 'Cancelar el trabajo' }).click()
  await expect(said(page, 'Cancelado')).toBeVisible()
  await expect(page.getByRole('article', { name: /^Permiso:/ })).toHaveCount(0)
  expect((await data(page, `/runs/${id}`)).status).toBe('cancelled')
  expect((await data(page, '/approvals?status=pending')).filter((a: any) => a.run_id === id)).toEqual([])
})
