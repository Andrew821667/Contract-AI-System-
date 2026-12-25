import { test, expect } from '@playwright/test'
import { mockAuth, mockApiRoute } from './helpers'

test('unauthenticated calculator redirects to login', async ({ page }) => {
  await page.goto('/contracts/economics')
  await expect(page).toHaveURL(/\/#login$/)
  await expect(page.getByRole('heading', { name: 'Вход в систему' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Экономика договора' })).toHaveCount(0)
})

test('economics calculations are local and handle invalid and changed inputs', async ({ page }) => {
  await mockAuth(page)
  await mockApiRoute(page, '**/api/v2/**', [])
  const calculationRequests: string[] = []
  let track = false
  page.on('request', request => {
    if (track && request.url().includes('/api/')) calculationRequests.push(request.url())
  })
  await page.goto('/contracts/economics')
  await expect(page.getByRole('heading', { name: 'Экономика договора' })).toBeVisible()
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.locator('form').getByRole('alert')).toHaveText('Укажите значение (0, если его нет).')
  track = true
  await page.getByLabel('Расчётная сумма, ₽').fill('1000000')
  await page.getByLabel('Ставка неустойки, % в день').fill('0,1')
  await page.getByLabel('Календарные дни').fill('90')
  await page.getByLabel('Предел неустойки').selectOption('percent')
  await page.getByLabel('Предел, %').fill('5')
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.getByText('Итог по введённым условиям')).toBeVisible()
  await expect(page.locator('dd').last()).toHaveText('50\u00a0000,00\u00a0₽')
  await page.getByLabel('Календарные дни').fill('10')
  await expect(page.getByText('Итог по введённым условиям')).not.toBeVisible()

  await page.getByRole('button', { name: /Отсрочка оплаты/ }).click()
  await page.getByLabel('Расчётная сумма, ₽').fill('1000000')
  await page.getByLabel('Годовая ставка финансирования, %').fill('18')
  await page.getByLabel('Календарные дни').fill('30')
  await page.getByLabel('Расчётный базис года').selectOption('360')
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.locator('dd').first()).toHaveText('15\u00a0000,00\u00a0₽')

  await page.getByRole('button', { name: /Удержание Удержанная/ }).click()
  await page.getByLabel('Платёж до удержания, ₽').fill('1000')
  await page.getByLabel('Размер удержания, %').fill('100,01')
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.locator('form').getByRole('alert')).toContainText('Процент должен быть не больше 100.')
  await page.getByLabel('Размер удержания, %').fill('15')
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.locator('dd').last()).toHaveText('850,00\u00a0₽')

  await page.getByRole('button', { name: /Расторжение Сопоставление/ }).click()
  await page.getByLabel('Будущие расходы при продолжении, ₽').fill('1000')
  await page.getByLabel('Будущие поступления при продолжении, ₽').fill('0')
  await page.getByLabel('Платёж при расторжении, ₽').fill('100')
  await page.getByLabel('Прочие расходы при расторжении, ₽').fill('0')
  await page.getByLabel('Ожидаемый возврат аванса, ₽').fill('200')
  await page.getByLabel('Прочие ожидаемые поступления, ₽').fill('0')
  await page.getByRole('button', { name: 'Рассчитать' }).click()
  await expect(page.locator('dd').last()).toHaveText('−1\u00a0100,00\u00a0₽')
  await page.getByRole('button', { name: 'Очистить' }).click()
  await expect(page.getByLabel('Будущие расходы при продолжении, ₽')).toHaveValue('')
  await expect(page.getByText('Разница: расторжение минус продолжение')).not.toBeVisible()
  expect(calculationRequests).toEqual([])
})
