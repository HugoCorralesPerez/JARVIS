import { data, dialog, expect, said, test } from './jarvis'

test.use({ scenario: 'inicio' })

const SECTIONS = ['Command Center', 'Chat', 'Agents', 'Projects', 'Automation', 'Knowledge', 'Activity', 'Settings']

test('las ocho secciones abren con datos reales y sin errores', async ({ page }) => {
  await page.goto('/')
  const rail = page.getByRole('navigation', { name: 'Secciones' }).first()
  for (const name of SECTIONS) {
    await rail.getByRole('link', { name: new RegExp(`^${name}`) }).click()
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.locator('.bones')).toHaveCount(0)
    await expect(page.locator('main')).not.toContainText(/undefined|NaN|\[object/)
  }
})

test('el titular y las cifras salen del servidor', async ({ page }) => {
  await page.goto('/')
  const overview = await data(page, '/overview')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Necesito que decidas algo')
  const readings = page.getByRole('navigation', { name: 'Resumen' })
  await expect(readings.getByRole('link', { name: `${overview.knowledge.documents} documentos` })).toBeVisible()
  await expect(readings.getByRole('link', { name: '3 recuerdos' })).toBeVisible()
})

test('los paneles se ordenan y se ocultan, y así se quedan', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Personalizar paneles' }).click()
  const editing = page.getByRole('button', { name: 'Ocultar' })
  const before = await editing.count()
  await editing.first().click()
  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(said(page, 'Paneles guardados')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Personalizar paneles' }).click()
  await expect(editing).toHaveCount(before - 1)
})

test('⌘K encuentra un documento y lo abre solo con el teclado', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.keyboard.press('ControlOrMeta+k')
  await page.keyboard.type('ventas')
  await expect(dialog(page).getByText('ventas-2026')).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/knowledge\?document=/)
  await page.keyboard.press('Escape')
  await expect(page).not.toHaveURL(/document=/)
})

test.describe('JARVIS se actualiza con una pestaña abierta', () => {
  test.use({ quiet: [/Failed to load resource|module script|dynamically imported/] })
  test('la pestaña carga la versión nueva y llega adonde iba', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    let missing = 0
    await page.route(/\/assets\/agents-[^/]+\.js$/, (route) => (missing++ ? route.continue() : route.fulfill({ status: 404 })))
    await page.getByRole('navigation', { name: 'Secciones' }).first().getByRole('link', { name: /^Agents/ }).click()
    await expect(page).toHaveURL(/\/agents/)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Agents')
    expect(missing).toBeGreaterThan(1)
  })
})

test('una dirección que no existe lo dice y ofrece volver', async ({ page }) => {
  await page.goto('/no-existe')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.getByRole('main').getByRole('link').first().click()
  await expect(page).toHaveURL('/')
})

for (const [device, width, height] of [
  ['el móvil', 390, 844],
  ['la tableta', 820, 1180],
  ['un portátil pequeño', 1280, 720],
] as const)
  test(`en ${device} nada se sale de la pantalla`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const [project] = await (await page.goto('/')) && (await data(page, '/projects'))
    const [flow] = await data(page, '/automations')
    const [agentRun] = await data(page, '/runs')
    const [chat] = await data(page, '/conversations')
    for (const path of ['/', '/chat', `/chat/${chat.id}`, '/agents', '/agents/analyst', '/projects', `/projects/${project.id}`, '/automation', `/automation/${flow.id}`, '/knowledge', '/knowledge?view=memory', '/activity', '/activity?view=metrics', `/activity/${agentRun.id}`, '/settings', '/settings?section=models']) {
      await page.goto(path)
      await expect(page.locator('main')).toBeVisible()
      await expect(page.locator('.bones')).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0)
    }
  })

test('todos los controles tienen un nombre que se puede leer en voz alta', async ({ page }) => {
  const nameless: string[] = []
  await page.goto('/')
  const [project] = await data(page, '/projects')
  const [flow] = await data(page, '/automations')
  for (const path of ['/', '/chat', '/agents', '/agents/coder', `/projects/${project.id}`, `/automation/${flow.id}`, '/knowledge', '/activity?view=tools', '/settings?section=permissions', '/settings?section=voice']) {
    await page.goto(path)
    await expect(page.locator('.bones')).toHaveCount(0)
    nameless.push(
      ...(await page.evaluate(
        (where) =>
          [...document.querySelectorAll<HTMLElement>('main :is(button, a[href], input, select, textarea), nav a')]
            .filter((e) => e.checkVisibility() && !(e.textContent?.trim() || e.ariaLabel || e.title || e.getAttribute('aria-labelledby') || (e as HTMLInputElement).labels?.length || e.querySelector('[aria-label]')))
            .map((e) => `${where} ${e.outerHTML.slice(0, 120)}`),
        path,
      )),
    )
  }
  expect(nameless).toEqual([])
})
