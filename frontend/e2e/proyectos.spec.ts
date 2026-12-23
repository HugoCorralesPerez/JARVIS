import { data, dialog, expect, said, test } from './jarvis'

test.use({ scenario: 'proyectos' })

const open = async (page: import('@playwright/test').Page, view = '') => {
  await page.goto('/projects')
  await page.getByRole('main').getByRole('link', { name: /Tienda de cerámica/ }).last().click()
  await expect(page).toHaveURL(/\/projects\/.+/)
  if (view) await page.getByRole('tab', { name: view }).click()
  return page.url().split('/').at(-1)!.split('?')[0]!
}

test('de una frase a un proyecto con tareas, responsables y dependencias', async ({ page }) => {
  await page.goto('/projects')
  await page.getByRole('button', { name: 'Desde una idea' }).or(page.locator('.page-head .btn.primary')).first().click()
  await dialog(page).getByRole('textbox', { name: 'Idea' }).fill('Quiero abrir una tienda en línea para mi cerámica antes de marzo')
  await dialog(page).getByRole('button', { name: 'Proponer un plan' }).click()
  await dialog(page).getByLabel('Nombre').fill('Tienda nueva')
  await dialog(page).getByRole('button', { name: 'Quitar tarea' }).nth(1).click()
  await dialog(page).getByRole('button', { name: 'Crear proyecto con 3 tareas' }).click()
  await expect(page).toHaveURL(/\/projects\/.+/)
  const project = await data(page, `/projects/${page.url().split('/').at(-1)}`)
  expect(project.name).toBe('Tienda nueva')
  const main = project.tasks.filter((t: any) => !t.parent_id)
  expect(main.map((t: any) => t.title)).toEqual(['Elegir las veinte piezas del catálogo', 'Redactar las fichas de producto', 'Publicar el catálogo'])
  expect(main[1].depends_on).toEqual([main[0].id])
  expect(main[2].depends_on).toEqual([main[1].id])
  expect(project.tasks.filter((t: any) => t.parent_id === main[0].id)).toHaveLength(2)
})

test('arrastrar una tarjeta cambia su estado y se conserva', async ({ page }) => {
  const id = await open(page)
  const card = page.locator('.card', { hasText: 'Redactar las fichas de producto' })
  await card.dragTo(page.getByRole('region', { name: 'En curso' }).locator('.lane-body, .cards').first().or(page.getByRole('region', { name: 'En curso' })).first())
  await expect(page.getByRole('region', { name: 'En curso' })).toContainText('Redactar las fichas de producto')
  await page.reload()
  await expect(page.getByRole('region', { name: 'En curso' })).toContainText('Redactar las fichas de producto')
  const project = await data(page, `/projects/${id}`)
  expect(project.tasks.find((t: any) => t.title.startsWith('Redactar')).status).toBe('in_progress')
})

test('subtareas: añadir, completar y contar', async ({ page }) => {
  await open(page)
  await page.locator('.card', { hasText: 'Fotografiar las piezas' }).click()
  const drawer = dialog(page)
  await expect(drawer).toContainText('Subtareas (1 de 3)')
  await drawer.getByRole('textbox', { name: 'Añadir subtarea' }).fill('Comprar fondo blanco')
  await page.keyboard.press('Enter')
  await expect(drawer).toContainText('Subtareas (1 de 4)')
  await drawer.getByRole('checkbox', { name: 'Marcar como hecha: Comprar fondo blanco' }).click()
  await expect(drawer).toContainText('Subtareas (2 de 4)')
  await page.keyboard.press('Escape')
  await expect(page.locator('.card', { hasText: 'Fotografiar las piezas' })).toContainText('2/4')
})

test('una tarea que espera a otra no se puede encargar todavía', async ({ page }) => {
  await open(page, 'Lista')
  await page.getByRole('main').getByText('Publicar el catálogo').first().click()
  await expect(dialog(page)).toContainText(/Espera|antes/i)
  await expect(dialog(page).getByRole('button', { name: /^Que lo haga/ })).toHaveCount(0)
})

test('encargar una tarea a un agente deja el resultado en la tarea', async ({ page }) => {
  await open(page)
  await page.locator('.card', { hasText: 'Comparar plataformas de venta' }).click()
  const drawer = dialog(page)
  await drawer.getByRole('button', { name: /^Que lo haga/ }).click()
  await expect(said(page, 'ha empezado')).toBeVisible()
  await expect.poll(async () => (await data(page, '/runs'))[0].status, { timeout: 25_000 }).toBe('completed')
  await expect(drawer).toContainText(/Resultado|Último encargo|Completad/i)
})

test('calendario, cronograma y progreso muestran las mismas tareas', async ({ page }) => {
  await open(page, 'Calendario')
  await expect(page.getByRole('main')).toContainText('Fotografiar las piezas')
  await page.getByRole('button', { name: 'Mes siguiente' }).click()
  await page.getByRole('button', { name: 'Hoy' }).click()
  await page.getByRole('tab', { name: 'Cronograma' }).click()
  await expect(page.getByRole('button', { name: /^Publicar el catálogo, del/ })).toBeVisible()
  await page.getByRole('tab', { name: 'Progreso' }).click()
  await expect(page.getByRole('main')).toContainText('Vencida desde')
})

test('el informe del proyecto es un archivo de verdad', async ({ page }) => {
  const id = await open(page)
  await page.getByRole('button', { name: 'Más acciones' }).click()
  await page.getByText(/informe/i).last().click()
  await expect.poll(async () => (await data(page, `/artifacts?project_id=${id}`)).length, { timeout: 15_000 }).toBeGreaterThan(0)
  const [report] = await data(page, `/artifacts?project_id=${id}`)
  const text = await (await page.request.get(`/api/artifacts/${report.id}/file`)).text()
  expect(text).toContain('Tienda de cerámica')
})
