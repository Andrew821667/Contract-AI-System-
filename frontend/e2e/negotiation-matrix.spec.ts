import { test, expect } from '@playwright/test'
import { mockAuth, mockApiRoute } from './helpers'
import type { MatrixDraft, MatrixView } from '../src/services/negotiationMatrixTypes'

test('editable matrix opens from negotiations, saves and downloads an explicitly reviewed draft', async ({ page }) => {
  const doc = 'matrix-demo-doc'
  const sourceHash = 'a'.repeat(64)
  const initialDraft: MatrixDraft = { analysis_id: 'analysis-1', source_hash: sourceHash, revision: 0, goal: '', strategy: 'balanced', rows: [] }
  let draft = initialDraft
  const candidate = {
    risk_id: 7, severity: 'critical', title: 'Нет срока оплаты', description: 'Внутреннее замечание', consequences: '',
    xpath: '/clauses/clause[1]', reference: '4.1. Оплата', original_text: 'Оплата после реализации без срока.',
    source_status: 'located' as const, suggestions: ['Оплата в течение 10 рабочих дней.'],
  }
  const currentView = (): MatrixView => ({
    ready: true, contract_id: doc, contract_name: 'Тестовый договор.docx', analysis_id: 'analysis-1', analysis_date: '2026-12-25T00:00:00',
    source_hash: sourceHash, candidates: [candidate], draft,
  })
  const capture: { exported?: MatrixDraft } = {}
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort()
    return route.continue()
  })
  await mockApiRoute(page, '**/api/**', [])
  await mockAuth(page)
  await page.route(`**/api/v2/negotiations/matrix/${doc}`, async route => {
    if (route.request().method() === 'PUT') {
      draft = { ...route.request().postDataJSON(), revision: draft.revision + 1 }
      await route.fulfill({ json: draft })
    } else await route.fulfill({ json: currentView() })
  })
  await page.route(`**/api/v2/negotiations/matrix/${doc}/export`, async route => {
    capture.exported = route.request().postDataJSON()
    await route.fulfill({
      contentType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      body: Buffer.from('local test download'),
      headers: { 'Content-Disposition': 'attachment; filename="disagreement-draft.docx"' },
    })
  })
  await page.goto(`/negotiations?doc=${doc}`)
  await page.getByRole('button', { name: 'Матрица переговоров' }).click()
  await expect(page.getByRole('heading', { name: 'Матрица переговоров' })).toBeVisible()
  await expect(page.getByText('Нет срока оплаты')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Скачать проект протокола DOCX' })).toBeDisabled()
  await page.getByLabel('Внутренняя цель переговоров').fill('Снизить риски оплаты')
  await page.getByLabel('Подход к переговорам (внутренний)').selectOption('strict')
  await page.getByLabel('Решение юриста по риску #7').selectOption('conditional')
  await page.getByText('Варианты из анализа (1) · не согласованы').click()
  await page.getByRole('button', { name: 'Взять за основу 1' }).click()
  await expect(page.getByLabel('Предлагаемая редакция для контрагента')).toHaveValue(candidate.suggestions[0])
  await page.getByLabel('Предел допустимой уступки (обязательно)').fill('Максимум 14 дней')
  await page.getByLabel('Встречное условие / что просить взамен (обязательно)').fill('Письменное подтверждение')
  await page.getByLabel(/Я сверил/).check()
  await page.getByRole('button', { name: 'Сохранить матрицу' }).click()
  await expect(page.getByText('Черновик сохранён.')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Матрица переговоров' }).click()
  await expect(page.getByLabel('Предел допустимой уступки (обязательно)')).toHaveValue('Максимум 14 дней')
  await page.getByLabel('Предлагаемая редакция для контрагента').fill('Оплата в течение 8 рабочих дней.')
  await expect(page.getByRole('button', { name: 'Скачать проект протокола DOCX' })).toBeDisabled()
  await page.getByLabel(/Я сверил/).check()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Скачать проект протокола DOCX' }).click()
  expect((await download).suggestedFilename()).toBe('disagreement-draft.docx')
  await expect(page.getByText('Проект DOCX скачан. Контрагенту ничего не направлено.')).toBeVisible()
  expect(capture.exported?.rows[0].proposed_text).toBe('Оплата в течение 8 рабочих дней.')
  expect(capture.exported?.revision).toBe(1)
})
