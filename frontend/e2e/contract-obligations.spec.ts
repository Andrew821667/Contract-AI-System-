import { test, expect } from '@playwright/test'
import { mockAuth, mockApiRoute } from './helpers'
import type { ContractObligation, ObligationCandidate } from '../src/services/obligations.types'

test('confirmation and conditional event are explicit; portfolio displays saved obligations', async ({ page }) => {
  const quote = 'Покупатель обязуется оплатить товар в течение 14 дней после получения.'
  const candidate: ObligationCandidate = {
    candidate_id: 'a'.repeat(64), source_anchor: '/contract/clauses/clause/content/paragraph',
    source_title: 'Сроки', source_quote: quote, party: 'Покупатель', action: quote,
    timing_kind: 'conditional', timing_text: 'в течение 14 дней после получения',
    trigger: 'получения', due_date: null, already_confirmed: false,
  }
  let saved: ContractObligation | null = null
  let confirmed = 0

  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    // Entire scenario is local; prevent remote assets or API traffic.
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort()
    return route.continue()
  })
  await mockApiRoute(page, '**/api/**', {})
  await mockApiRoute(page, '**/api/v2/**', [])
  await mockAuth(page)
  await mockApiRoute(page, '**/api/v1/contracts/contract-1', {
    contract: { id: 'contract-1', file_name: 'Тестовый договор.docx', status: 'uploaded', contract_type: 'supply' },
    analysis: null,
  })
  await mockApiRoute(page, '**/api/v1/contracts/contract-1/related', { parents: [], derivatives: [], parties: [] })
  await mockApiRoute(page, '**/api/v1/contracts/contract-1/obligations/extract', {
    candidates: [candidate], passages_count: 1, omitted_passages: 0,
    warning: 'Требуется подтверждение применимости.',
  })
  await page.route('**/api/v1/contracts/contract-1/obligations', async (route) => {
    if (route.request().method() === 'POST') {
      const data = route.request().postDataJSON()
      expect(data.confirmed_applicable).toBe(true)
      expect(data.due_date).toBeNull()
      expect(data.event_date).toBeNull()
      confirmed++
      saved = {
        ...candidate, id: 'record-1', contract_id: 'contract-1', status: 'open',
        due_state: 'waiting_event', event_date: null,
      }
      return route.fulfill({ status: 201, json: saved })
    }
    return route.fulfill({ json: { as_of: '2026-12-25', items: saved ? [saved] : [] } })
  })
  await page.route('**/api/v1/contracts/obligations/due*', (route) =>
    route.fulfill({ json: { as_of: '2026-12-25', items: saved ? [saved] : [], total: saved ? 1 : 0 } }))
  const pageErrors: string[] = []
  page.on('pageerror', err => pageErrors.push(err.message))
  await page.goto('/contracts/contract-1')
  await expect(page.getByRole('heading', { name: 'Исполнение обязательств' })).toBeVisible()
  await page.getByRole('button', { name: 'Найти условия в документе' }).click()
  await page.getByRole('button', { name: 'Проверить и подтвердить' }).click()
  await expect(page.getByRole('button', { name: 'Подтвердить в реестре' })).toBeDisabled()
  await expect(page.getByLabel('Проверенная дата исполнения')).toHaveCount(0)
  await expect(page.getByText('Юрист проверяет дату', { exact: false })).toBeVisible()
  await page.getByRole('checkbox', { name: 'Подтверждаю, что проверил', exact: false }).check()
  await page.getByRole('button', { name: 'Подтвердить в реестре' }).click()
  await expect(page.getByText('Ожидается событие')).toBeVisible()
  expect(confirmed).toBe(1)
  await page.getByRole('link', { name: 'Все сроки' }).click()
  await expect(page.getByRole('heading', { name: 'Обязательства по договорам' })).toBeVisible()
  await expect(page.getByText('Ожидается событие')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Открыть договор и реестр' })).toHaveAttribute('href', '/contracts/contract-1')
  expect(pageErrors).toEqual([])
})
