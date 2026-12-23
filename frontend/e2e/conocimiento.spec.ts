import { data, dialog, expect, said, test } from './jarvis'

test.use({ scenario: 'conocimiento' })

const text = (name: string, body: string) => ({ name, mimeType: 'text/plain', buffer: Buffer.from(body) })

test('subir, buscar dentro, abrir y borrar un documento', async ({ page }) => {
  await page.goto('/knowledge')
  await page.locator('input[type=file]').first().setInputFiles(text('garantia.txt', 'La garantía del horno cerámico cubre tres años.\n\nLas resistencias quedan fuera de la garantía.'))
  await expect(page.getByRole('main')).toContainText('garantia')
  await expect.poll(async () => (await data(page, '/documents')).items.find((d: any) => d.title === 'garantia')?.status).toBe('ready')
  await page.getByRole('searchbox', { name: /Buscar en lo que dicen/ }).fill('resistencias del horno')
  const hit = page.getByRole('main').getByText(/Las resistencias quedan fuera|garantía del horno/).first()
  await expect(hit).toBeVisible()
  await expect(page.locator('mark').first()).toBeVisible()
  await page.getByRole('searchbox', { name: /Buscar en lo que dicen/ }).fill('')
  await page.getByRole('main').getByText('garantia', { exact: true }).first().click()
  await expect(dialog(page)).toContainText('tres años')
  await dialog(page).getByRole('button', { name: 'Más opciones' }).click()
  await page.getByText(/^(Eliminar|Borrar)/).last().click()
  await dialog(page).last().getByRole('button', { name: /^(Eliminar|Borrar)/ }).last().click()
  await expect.poll(async () => (await data(page, '/documents')).items.some((d: any) => d.title === 'garantia')).toBe(false)
  expect((await data(page, '/knowledge/search?q=resistencias')).items.filter((h: any) => h.title === 'garantia')).toEqual([])
})

test.describe('entradas que se rechazan', () => {
  // El navegador anota en su consola toda respuesta 4xx, y aquí es la esperada.
  test.use({ quiet: [/422/] })

  test('un archivo que no sabe leer se rechaza con un motivo', async ({ page }) => {
    await page.goto('/knowledge')
    await page.locator('input[type=file]').first().setInputFiles({ name: 'programa.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('MZ\0\0') })
    await expect(page.locator('.toast').first()).toContainText('programa.exe: No sé leer archivos «.exe»')
    expect((await data(page, '/documents')).items.some((d: any) => /programa/.test(d.title))).toBe(false)
  })

  test('una contraseña no se guarda aunque se lo pidas', async ({ page }) => {
    await page.goto('/knowledge?view=memory')
    await page.locator('.page-head').getByRole('button').last().click()
    await dialog(page).getByLabel('Qué debe recordar').fill('Mi contraseña del banco es Horno-2026-seguro')
    await dialog(page).getByRole('button', { name: 'Recordar' }).click()
    await expect(said(page, /contraseña|credencial|secreto/i)).toBeVisible()
    expect(JSON.stringify(await data(page, '/memories'))).not.toContain('Horno-2026')
  })
})

test('guardar, corregir y olvidar un recuerdo', async ({ page }) => {
  await page.goto('/knowledge?view=memory')
  await page.locator('.page-head').getByRole('button').last().click()
  await dialog(page).getByLabel('Qué debe recordar').fill('El proveedor de arcilla se llama Barros del Turia')
  await dialog(page).getByRole('button', { name: 'Recordar' }).click()
  await expect(page.getByRole('main')).toContainText('Barros del Turia')
  await page.getByRole('main').getByText('El proveedor de arcilla se llama Barros del Turia').click()
  const box = dialog(page).getByLabel('Lo que recuerda')
  await box.fill('El proveedor de arcilla se llama Barros de Alzira')
  await box.blur()
  await expect(page.getByRole('main')).toContainText('Barros de Alzira')
  await dialog(page).getByRole('button', { name: 'Olvidar' }).click()
  const sure = page.getByRole('button', { name: /^Olvidar/ }).last()
  if (await sure.isVisible().catch(() => false)) await sure.click()
  await expect(page.getByRole('main')).not.toContainText('Barros de Alzira')
  expect((await data(page, '/memories/search?q=arcilla')).filter((m: any) => /Alzira/.test(m.content ?? ''))).toEqual([])
})

test('si algo contradice lo que sabía, pregunta en vez de elegir', async ({ page }) => {
  await page.goto('/chat')
  const origin = new URL(page.url()).origin
  const saved = await page.request.post('/api/memories', { data: { content: 'Prefiere las reuniones con proveedores por la mañana', type: 'preference', subject: 'reuniones con proveedores', importance: 7 }, headers: { origin } })
  expect(saved.ok()).toBe(true)
  await page.getByRole('textbox', { name: 'Mensaje' }).fill('Prefiero las reuniones con proveedores por la tarde. Tenlo en cuenta')
  await page.getByRole('button', { name: 'Enviar' }).click()
  const known = async () => (await data(page, '/memories')).items.filter((m: any) => /reuniones con proveedores/.test(m.content))
  await expect.poll(async () => (await known()).map((m: any) => m.status).sort(), { timeout: 15_000 }).toEqual(['active', 'conflict'])

  await page.goto('/knowledge?view=memory')
  const ask = page.getByRole('region', { name: 'Recuerdos que necesitan tu respuesta' })
  await expect(ask).toContainText('por la mañana')
  await expect(ask).toContainText('por la tarde')
  await ask.locator('.btn.warm').click()
  await expect.poll(async () => (await known()).filter((m: any) => m.status === 'active').map((m: any) => m.content)).toEqual(['Prefiere las reuniones con proveedores por la tarde'])
})

test('un recuerdo que se dio por viejo se puede recuperar', async ({ page }) => {
  await page.goto('/knowledge?view=memory')
  const headers = { origin: new URL(page.url()).origin }
  for (const content of ['Prefiere entregar los pedidos por la mañana', 'Prefiere entregar los pedidos por la tarde']) {
    const saved = await page.request.post('/api/memories', { data: { content, type: 'preference', subject: 'entrega de pedidos', importance: 7 }, headers })
    expect(saved.ok()).toBe(true)
  }
  const known = async () => (await data(page, '/memories')).items.filter((m: any) => /entregar los pedidos/.test(m.content))
  expect((await known()).map((m: any) => m.status).sort()).toEqual(['active', 'superseded'])

  await page.reload()
  await page.getByText('Prefiere entregar los pedidos por la tarde').click()
  await expect(dialog(page)).toContainText('Lo que sustituyó')
  await dialog(page).getByRole('button', { name: 'Sigue siendo cierto' }).click()
  await expect.poll(async () => (await known()).map((m: any) => m.status)).toEqual(['active', 'active'])
  await expect(dialog(page)).not.toContainText('Lo que sustituyó')
})

test('olvidarlo todo exige escribirlo', async ({ page }) => {
  await page.goto('/knowledge?view=memory')
  await page.getByRole('button', { name: 'Más opciones' }).click()
  await page.getByText(/Olvidar/).last().click()
  const erase = dialog(page).locator('.btn.danger')
  await expect(erase).toBeDisabled()
  await dialog(page).getByLabel(/Escribe OLVIDAR/).fill('OLVIDAR')
  await erase.click()
  await expect.poll(async () => (await data(page, '/memories')).items.length).toBe(0)
})
