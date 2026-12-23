import { data, dialog, expect, test } from './jarvis'

test.use({ scenario: 'chat' })

const write = async (page: import('@playwright/test').Page, text: string) => {
  await page.getByRole('textbox', { name: 'Mensaje' }).fill(text)
  await page.getByRole('button', { name: 'Enviar' }).click()
  await expect(page).toHaveURL(/\/chat\/.+/)
}

test('responde con tus documentos, cita la fuente y lo recuerda al volver', async ({ page }) => {
  await page.goto('/chat')
  await write(page, 'Según mis documentos, ¿cuándo es el lanzamiento?')
  await expect(page.getByText('15 de marzo de 2027').last()).toBeVisible()
  await page.getByRole('button', { name: /^Fuente 1: plan-de-lanzamiento/ }).first().click()
  await expect(page.getByText(/1.800 para fotografía/).last()).toBeVisible()
  await page.getByRole('link', { name: 'Abrir el documento' }).click()
  await expect(page).toHaveURL(/\/knowledge\?document=.+chunk=/)
  await page.goBack()
  await page.reload()
  await expect(page.getByRole('button', { name: /^Fuente 1: plan-de-lanzamiento/ }).first()).toBeVisible()
})

test('un programa no se ejecuta hasta que lo apruebas, y ves qué va a ejecutar', async ({ page }) => {
  await page.goto('/chat')
  await write(page, 'Calcula la suma de los números del 1 al 100')
  const permit = page.getByRole('article', { name: /^Permiso:/ })
  await expect(permit).toContainText('sum(range(1, 101))')
  const before = await data(page, '/tool-calls?tool=code_run')
  expect(before.every((c: any) => c.status !== 'ok')).toBe(true)
  await permit.getByRole('button', { name: 'Permitir', exact: true }).click()
  await expect(page.getByText('5050').last()).toBeVisible()
  await expect.poll(async () => (await data(page, '/tool-calls?tool=code_run'))[0]?.status).toBe('ok')
})

test('si dices que no, no se ejecuta y queda registrado', async ({ page }) => {
  await page.goto('/chat')
  await write(page, 'Calcula la suma de los números, por favor')
  const permit = page.getByRole('article', { name: /^Permiso:/ })
  await permit.getByRole('button', { name: 'Denegar' }).click()
  await permit.getByRole('textbox', { name: 'Motivo' }).fill('No hace falta un programa')
  await permit.getByRole('button', { name: 'Denegar' }).click()
  await expect(permit).toHaveCount(0)
  await expect.poll(async () => (await data(page, '/tool-calls?tool=code_run'))[0]?.status).toBe('denied')
  await page.goto('/activity?view=tools')
  await expect(page.locator('main')).toContainText('No hace falta un programa')
})

test('se puede parar una respuesta a medias', async ({ page }) => {
  await page.goto('/chat')
  await write(page, 'Dame una tabla y código de ejemplo')
  await expect(page.getByText('Aquí tienes').last()).toBeVisible()
  await page.getByRole('button', { name: 'Detener respuesta' }).click()
  await expect(page.getByRole('button', { name: 'Detener respuesta' })).toHaveCount(0)
  const id = page.url().split('/').at(-1)
  await expect.poll(async () => (await data(page, `/conversations/${id}`)).items.at(-1).status).toBe('cancelled')
})

test('aprende una preferencia, salvo en una conversación privada', async ({ page }) => {
  const known = async (text: string) => (await data(page, '/memories')).items.filter((m: any) => m.content.includes(text)).length
  await page.goto('/chat')
  await page.getByRole('switch', { name: 'Conversación privada' }).click()
  await write(page, 'Prefiero el color granate. Tenlo en cuenta')
  await expect(page.getByText('Puedo ayudarte a organizarlo').last()).toBeVisible()
  await page.goto('/chat')
  await write(page, 'Prefiero los presupuestos en una hoja. Tenlo en cuenta')
  await expect.poll(() => known('presupuestos en una hoja'), { timeout: 15_000 }).toBe(1)
  expect(await known('granate')).toBe(0)
})

test('adjuntar un documento lo añade al conocimiento y a la pregunta', async ({ page }) => {
  await page.goto('/chat')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Adjuntar' }).click()
  await page.getByText('Subir archivos').click()
  await (await chooser).setFiles({ name: 'tarifas.md', mimeType: 'text/markdown', buffer: Buffer.from('# Tarifas\n\nEl envío urgente cuesta 12 euros y tarda un día.') })
  await write(page, '¿Qué dice este documento?')
  await expect(page.getByText('tarifas.md').or(page.getByText('tarifas')).first()).toBeVisible()
  await expect.poll(async () => (await data(page, '/documents')).items.find((d: any) => d.title === 'tarifas')?.status).toBe('ready')
})

test('se habla directamente con un agente, se renombra y se borra', async ({ page }) => {
  await page.goto('/chat')
  await page.getByRole('radio', { name: /Analista/ }).click()
  await write(page, 'Hola, ¿en qué me puedes ayudar?')
  await expect(page.getByText('Puedo ayudarte a organizarlo').last()).toBeVisible()
  const id = page.url().split('/').at(-1)
  expect((await data(page, `/conversations/${id}`)).agent_id).toBe('analyst')
  await page.getByRole('button', { name: 'Más opciones' }).click()
  await page.getByText('Eliminar', { exact: true }).click()
  await dialog(page).getByRole('button', { name: /Eliminar/ }).click()
  await expect(page).toHaveURL(/\/chat$/)
  expect((await page.request.get(`/api/conversations/${id}`)).status()).toBe(404)
})

test('leer en voz alta usa la voz del Mac', async ({ page }) => {
  const [chat] = (await page.goto('/chat')) && (await data(page, '/conversations'))
  await page.goto(`/chat/${chat.id}`)
  const wav = page.waitForResponse((r) => r.url().endsWith('/api/voice/speak'))
  await page.getByRole('button', { name: 'Leer en voz alta' }).last().click()
  const response = await wav
  expect(response.status()).toBe(200)
  expect(response.headers()['content-type']).toContain('audio/wav')
  await page.getByRole('button', { name: 'Parar de leer' }).click()
  await expect(page.getByRole('button', { name: 'Parar de leer' })).toHaveCount(0)
})

test('lo que dictas se contesta en voz alta; lo que escribes, no', async ({ page }) => {
  // La norma de Safari, que los navegadores de prueba no aplican: solo suena un reproductor que ya haya sonado con una pulsación.
  await page.addInitScript(() => {
    const allowed = new WeakSet<HTMLMediaElement>()
    const play = HTMLMediaElement.prototype.play
    let pressed = false
    const press = () => {
      pressed = true
      setTimeout(() => (pressed = false))
    }
    addEventListener('click', press, true)
    addEventListener('keydown', press, true)
    HTMLMediaElement.prototype.play = function () {
      if (pressed) allowed.add(this)
      return allowed.has(this) ? play.call(this) : Promise.reject(new DOMException('Hace falta una pulsación', 'NotAllowedError'))
    }
    MediaDevices.prototype.getUserMedia = async () => new AudioContext().createMediaStreamDestination().stream
  })
  const read: string[] = []
  page.on('request', (r) => void (r.url().endsWith('/api/voice/speak') && read.push(r.postDataJSON().text)))
  await page.route('**/api/voice/transcribe*', (r) => r.fulfill({ json: { text: '¿Qué proyectos tengo en marcha?' } }))
  await page.goto('/chat')
  await page.request.patch('/api/settings/voice', { data: { microphone: true, speak_replies: true }, headers: { origin: new URL(page.url()).origin } })
  await page.reload()
  await page.getByRole('button', { name: 'Dictar' }).click()
  await expect(page.getByText('Grabando')).toBeVisible()
  await page.getByRole('button', { name: 'Terminar y transcribir' }).click()
  await expect(page.getByRole('textbox', { name: 'Mensaje' })).toHaveValue('¿Qué proyectos tengo en marcha?')
  await page.getByRole('button', { name: 'Enviar' }).click()
  await page.getByRole('button', { name: 'Parar de leer' }).click({ timeout: 20_000 })
  expect(read).toHaveLength(1)
  await page.getByRole('textbox', { name: 'Mensaje' }).fill('Gracias')
  await page.getByRole('button', { name: 'Enviar' }).click()
  const id = page.url().split('/').at(-1)
  await expect.poll(async () => (await data(page, `/conversations/${id}`)).items.map((m: any) => m.status).join(), { timeout: 20_000 }).toBe('complete,complete,complete,complete')
  await page.waitForTimeout(600)
  expect(read).toHaveLength(1)
  // Si aun así el navegador no la deja sonar, se dice.
  await page.evaluate(() => (HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('No', 'NotAllowedError'))))
  await page.getByRole('button', { name: 'Leer en voz alta' }).last().click()
  await expect(page.locator('.toast', { hasText: 'El navegador no ha dejado sonar la voz' })).toBeVisible()
  await page.request.patch('/api/settings/voice', { data: { microphone: false, speak_replies: false }, headers: { origin: new URL(page.url()).origin } })
})

test('el micrófono no se abre sin tu consentimiento', async ({ page }) => {
  await page.goto('/chat')
  await page.evaluate(() => {
    ;(window as any).asked = 0
    MediaDevices.prototype.getUserMedia = () => ((window as any).asked++, Promise.reject(new Error('No debería pedirse')))
  })
  await page.getByRole('button', { name: 'Dictar' }).click()
  await expect(dialog(page)).toBeVisible()
  expect(await page.evaluate(() => (window as any).asked)).toBe(0)
  await dialog(page).getByRole('button', { name: /Ahora no|Cancelar|No/ }).first().click()
  expect(await page.evaluate(() => (window as any).asked)).toBe(0)
  expect((await data(page, '/settings')).voice.microphone).toBe(false)
  // Y el servidor tampoco acepta audio mientras siga apagado, venga de donde venga.
  const refused = await page.request.post('/api/voice/transcribe', { headers: { origin: new URL(page.url()).origin }, multipart: { audio: { name: 'a.webm', mimeType: 'audio/webm', buffer: Buffer.from('x') } } })
  expect(refused.status()).toBe(403)
})
