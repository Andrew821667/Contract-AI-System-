import { render, screen } from '@testing-library/react'
import { EvidenceReport } from './AnalysisEvidenceSection'
import type { AnalysisEvidenceReport } from '@/services/analysisEvidenceTypes'

jest.mock('@/services/api', () => ({ __esModule: true, default: {} }))

const report: AnalysisEvidenceReport = {
  analysis_id: 'analysis', source_bound: true, source_changed: false,
  coverage: {
    status: 'partial', source_units: 3, extracted: 2, checked: 1,
    missing: 1, failed: 1, ambiguous: 0, unmatched_responses: 0,
    units: [{ xpath: '/clauses/clause[2]', title: 'Оплата', status: 'failed' }],
  },
  risks: [{
    risk_id: 1, title: 'Риск оплаты',
    source: { status: 'matched', xpath: '/tables/table[1]/row[2]', title: 'Таблица 1', kind: 'table_row', quote: 'Аванс\n45 дней' },
    legal_references: [
      { citation: 'ст. 330 ГК РФ', status: 'verified_local', source_title: 'ГК РФ', article: '330',
        source_url: 'https://www.consultant.ru/document/cons_doc_LAW_5142/', quote: 'Неустойкой признается сумма.',
        reason: 'Применимость не подтверждена' },
      { citation: 'ст. 931 ГК РФ', status: 'unverified', reason: 'Нет совпадения' },
    ],
  }],
}

test('shows the coverage gap, exact quote and separately verified and unverified legal references', () => {
  render(<EvidenceReport report={report} />)
  expect(screen.getByText('Есть пропуски или ошибки')).toBeInTheDocument()
  expect(screen.getByText('Оплата — Ошибка анализа')).toBeInTheDocument()
  expect(screen.getByText(/Аванс\s+45 дней/)).toBeInTheDocument()
  expect(screen.getByText('Статья найдена в локальной базе')).toBeInTheDocument()
  expect(screen.getByText('Не подтверждено')).toBeInTheDocument()
  expect(screen.getByText('Применимость не подтверждена')).toBeInTheDocument()
  expect(screen.getByText('Источник')).toHaveAttribute('href', 'https://www.consultant.ru/document/cons_doc_LAW_5142/')
})

test('legacy result displays unknown coverage rather than a percentage or zero risks assurance', () => {
  render(<EvidenceReport report={{ ...report, source_bound: false, coverage: { status: 'unknown' }, risks: [] }} />)
  expect(screen.getByText('Не установлена')).toBeInTheDocument()
  expect(screen.getByText(/Количество проверенных условий не рассчитывается/)).toBeInTheDocument()
  expect(screen.getByText(/Это не доказывает отсутствие рисков/)).toBeInTheDocument()
  expect(screen.queryByText('В исходном XML')).not.toBeInTheDocument()
})
