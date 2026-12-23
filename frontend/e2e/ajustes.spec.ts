import { data, expect, said, test } from './jarvis'

test.use({ scenario: 'ajustes' })

test('bloquear un nivel impide usarlo, no solo cambia la pantalla', async ({ page }) => {
  await page.goto('/settings?section=permissions')
  await page.getByRole('radiogroup', { name: 'Permiso del nivel 3' }).getByRole('radio', { name: 'Bloquear' }).click()
  await expect.poll(async () => (await data(page, '/settings')).permissions.levels['3']).toBe('deny')
  await page.goto('/chat')
  await page.getByRole('radio', { name: /Analista/ }).click()
  await page.getByRole('textbox', { name: 'Mensaje' }).fill('Calcula la suma de los números')
  await page.getByRole('button', { name: 'Enviar' }).click()
  await expect.poll(async () => (await data(page, '/conversations'))[0].busy, { timeout: 20_000 }).toBe(0)
  await expect(page.getByRole('article', { name: /^Permiso:/ })).toHaveCount(0)
  expect((await data(page, '/tool-calls?tool=code_run')).filter((c: any) => c.status === 'ok')).toEqual([])
  await page.goto('/settings?section=permissions')
  await page.getByRole('radiogroup', { name: 'Permiso del nivel 3' }).getByRole('radio', { name: 'Preguntar' }).click()
  await expect.poll(async () => (await data(page, '/settings')).permissions.levels['3']).toBe('ask')
})

test('modificar y salir a internet no se pueden dejar en automático', async ({ page }) => {
  await page.goto('/settings?section=permissions')
  for (const level of [2, 4]) await expect(page.getByRole('radiogroup', { name: `Permiso del nivel ${level}` }).getByRole('radio', { name: 'Permitir' })).toHaveCount(0)
  const forced = await page.request.patch('/api/settings/permissions', { data: { levels: { 4: 'auto' } }, headers: { origin: new URL(page.url()).origin } })
  expect(forced.status()).toBeGreaterThanOrEqual(400)
})

test('cada agente puede usar un modelo distinto y se conserva', async ({ page }) => {
  await page.goto('/settings?section=models')
  const pick = page.getByRole('combobox', { name: 'Modelo de Programador' })
  await pick.selectOption('qwen3.5:9b-q4_K_M')
  await expect.poll(async () => (await data(page, '/models')).assignments.find((a: any) => a.role === 'agent:coder').model).toBe('qwen3.5:9b-q4_K_M')
  await page.reload()
  await expect(pick).toHaveValue(/9b/)
})

test('internet y modelos externos vienen apagados y lo dicen', async ({ page }) => {
  await page.goto('/settings?section=integrations')
  await expect(page.getByRole('switch', { name: 'Permitir consultas a internet' })).not.toBeChecked()
  await expect(page.getByRole('main')).toContainText('Ahora mismo no hay ninguno configurado')
  const info = await data(page, '/settings')
  expect([info.integrations.web, info.integrations.external_models]).toEqual([false, false])
})

test('la copia de seguridad existe después de pedirla', async ({ page }) => {
  await page.goto('/settings?section=system')
  const before = (await data(page, '/backups')).length
  await page.getByRole('button', { name: 'Hacer una ahora' }).click()
  await expect(said(page, 'Copia creada')).toBeVisible({ timeout: 20_000 })
  const after = await data(page, '/backups')
  expect(after.length).toBe(before + 1)
  expect(after[0].size).toBeGreaterThan(1000)
})

test('un límite fuera de rango no se acepta', async ({ page }) => {
  await page.goto('/settings?section=autonomy')
  const box = page.getByRole('spinbutton', { name: 'Agentes a la vez' })
  await box.fill('99')
  await box.blur()
  await page.waitForTimeout(400)
  expect((await data(page, '/settings')).autonomy.max_parallel).toBeLessThanOrEqual(4)
  await page.reload()
  expect(Number(await box.inputValue())).toBeLessThanOrEqual(4)
})

test('puedes dejar que el Mac se duerma aunque haya trabajo', async ({ page }) => {
  await page.goto('/settings?section=autonomy')
  const awake = page.getByRole('switch', { name: 'Mantener el Mac despierto' })
  await expect(awake).toBeChecked()
  await awake.click()
  await expect.poll(async () => (await data(page, '/settings')).autonomy.keep_awake).toBe(false)
  await page.reload()
  await expect(awake).not.toBeChecked()
})
