import { test, expect } from '@playwright/test'
import { mockAuth, mockApiRoute } from './helpers'
import type { EffectiveTermsResult } from '../src/services/effectiveTerms'

test('Карта условий: подтверждение применимости, пересчёт и источник', async ({ page }) => {
  // Every API request is mocked; no real user, file, model or server operation.
  await page.route('**/api/**', route => route.fulfill({ json: [] }))
  await mockAuth(page)
  await mockApiRoute(page, '**/api/v1/contracts/base', {
    contract: { id: 'base', file_name: 'Договор.docx', status: 'uploaded', contract_type: 'supply' },
    analysis: null,
  })
  await mockApiRoute(page, '**/api/v1/contracts/base/related', { contract_id: 'base', parents: [], derivatives: [], parties: [] })
  const source = { document_id: 'base', file_name: 'Договор.docx', xpath: '/contract/clauses/clause[1]/content/paragraph[1]', quote: '4.2. Оплата через 14 дней.' }
  await page.route('**/api/v1/contracts/base/effective-terms', async route => {
    expect(route.request().method()).toBe('POST')
    const request = route.request().postDataJSON()
    const confirmed = request.confirmations.base?.status === 'confirmed'
    if (confirmed) expect(request.confirmations.base.effective_from).toBe('2026-12-01')
    const state = confirmed ? 'active' : 'unconfirmed'
    const result: EffectiveTermsResult = {
      root_id: 'base', root_options: [{ id: 'base', file_name: 'Договор.docx' }], as_of: request.as_of,
      documents: [{ id: 'base', file_name: 'Договор.docx', relation: 'main', hint: 'signature_declared', status: confirmed ? 'confirmed' : 'unknown', effective_from: confirmed ? '2026-12-01' : null, has_text: true, ambiguous: false }],
      clauses: [{ number: '4.2', state, current_source: confirmed ? source : null,
        versions: [{ source, document_status: confirmed ? 'confirmed' : 'unknown', action: 'base', text: 'Оплата через 14 дней.', effective_from: confirmed ? '2026-12-01' : null, state, ambiguous: false }] }],
      unresolved: [], warnings: confirmed ? [] : ['Применимость не подтверждена'], requires_review: !confirmed, scope: 'explicit_numbered_clauses',
    }
    await route.fulfill({ json: result })
  })
  await page.goto('/contracts/base')
  const panel = page.getByRole('region', { name: 'Что действует сейчас?' })
  await expect(panel).toBeVisible()
  await panel.getByRole('button', { name: 'Построить карту' }).click()
  await expect(panel.getByText('В тексте заявлена подпись, но не проверена')).toBeVisible()
  await expect(panel.getByText('Применимость не подтверждена', { exact: true })).toBeVisible()
  await panel.getByLabel('Применимость Договор.docx').selectOption('confirmed')
  await expect(panel.getByRole('button', { name: 'Пересчитать карту' })).toBeDisabled()
  await panel.getByLabel('Дата действия Договор.docx').fill('2026-12-01')
  await expect(panel.getByText(/Параметры изменились/)).toBeVisible()
  await panel.getByRole('button', { name: 'Пересчитать карту' }).click()
  await expect(panel.getByText('Действует в выбранном сценарии').first()).toBeVisible()
  await expect(panel.getByText(source.quote, { exact: true })).toBeVisible()
  await expect(panel.getByText(source.xpath, { exact: true })).toBeVisible()
})
