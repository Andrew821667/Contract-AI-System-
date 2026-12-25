'use client'

import { useQuery } from '@tanstack/react-query'
import api from '@/services/api'
import type { AnalysisEvidenceReport, EvidenceCitation } from '@/services/analysisEvidenceTypes'
import { useAuthStore } from '@/stores/authStore'
import Badge from '@/components/ui/Badge'
import Card from '@/components/ui/Card'

const unitLabels = {
  checked: 'Ответ сохранён',
  not_extracted: 'Не извлечено',
  not_checked: 'Нет результата анализа',
  incomplete_text: 'Извлечённый текст неполный или не совпадает с исходным',
  failed: 'Ошибка анализа',
  ambiguous: 'Неоднозначная привязка',
}

function LegalCitation({ citation }: { citation: EvidenceCitation }) {
  const matched = citation.status === 'verified_local'
  return (
    <div className="space-y-2 border border-slate-200 rounded-xl p-3">
      <div className="flex flex-wrap gap-2 items-start">
        <span className="text-sm font-medium text-slate-900 break-words">{citation.citation}</span>
        <Badge size="sm" variant={matched ? 'info' : 'warning'}>
          {matched ? 'Статья найдена в локальной базе' : 'Не подтверждено'}
        </Badge>
      </div>
      {citation.source_title && (
        <p className="text-sm text-slate-700">
          {citation.source_title}, ст. {citation.article}
          {citation.edition_date ? ` (редакция в базе ${citation.edition_date})` : ''}
          {citation.source_url && (
            <a className="ml-2 underline text-primary-700" href={citation.source_url}
              target="_blank" rel="noopener noreferrer">Источник</a>
          )}
        </p>
      )}
      {citation.quote && (
        <blockquote className="border-l-4 border-slate-300 pl-3 text-sm text-slate-700 whitespace-pre-wrap break-words">
          {citation.quote}
        </blockquote>
      )}
      {citation.quote_truncated && <p className="text-xs text-slate-500">Показано начало фрагмента.</p>}
      <p className="text-xs text-slate-600">{citation.reason}</p>
    </div>
  )
}

export function EvidenceReport({ report }: { report: AnalysisEvidenceReport }) {
  const coverage = report.coverage
  const known = coverage.status === 'complete' || coverage.status === 'partial'
  const issues = coverage.units?.filter(unit => unit.status !== 'checked') || []
  return (
    <div className="space-y-5">
      <div className="rounded-xl bg-slate-50 border border-slate-200 p-4">
        <div className="flex flex-wrap justify-between items-center gap-2 mb-3">
          <h3 className="font-semibold text-slate-900">Полнота проверки распознанного текста</h3>
          <Badge variant={coverage.status === 'complete' ? 'info' : 'warning'} size="sm">
            {coverage.status === 'complete' ? 'По всем извлечённым единицам есть ответ' :
              coverage.status === 'partial' ? 'Есть пропуски или ошибки' : 'Не установлена'}
          </Badge>
        </div>
        {known ? (
          <>
            <dl className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
              {[
                ['В исходном XML', coverage.source_units], ['Извлечено', coverage.extracted],
                ['Есть ответ', coverage.checked], ['Пропусков', coverage.missing],
                ['Ошибок', coverage.failed], ['Неоднозначных', coverage.ambiguous],
              ].map(([label, count]) => (
                <div key={label} className="rounded-lg border border-slate-200 bg-white p-3">
                  <dt className="text-slate-600">{label}</dt>
                  <dd className="text-xl font-semibold text-slate-900">{count}</dd>
                </div>
              ))}
            </dl>
            {!!coverage.unmatched_responses && (
              <p className="mt-3 text-sm text-amber-800">Ответов без однозначной привязки: {coverage.unmatched_responses}.</p>
            )}
            {issues.length > 0 && (
              <details className="mt-3 text-sm">
                <summary className="cursor-pointer text-slate-800 font-medium">Что не проверено</summary>
                <ul className="mt-2 space-y-1 list-disc pl-5 text-slate-700">
                  {issues.map(unit => <li key={unit.xpath}>{unit.title} — {unitLabels[unit.status]}</li>)}
                </ul>
              </details>
            )}
            {coverage.units_truncated && <p className="mt-2 text-xs text-slate-600">Список ограничен первыми 500 единицами, счётчики учитывают весь XML.</p>}
          </>
        ) : (
          <p className="text-sm text-slate-700">
            {report.source_changed ? 'Распознанный текст изменился после анализа.' : 'Для этой редакции нет надёжной сохранённой привязки результатов к пунктам.'}{' '}
            Количество проверенных условий не рассчитывается. Запустите повторный анализ для актуальной проверки.
          </p>
        )}
        <p className="mt-3 text-xs text-slate-600">Счётчики относятся только к сохранённому распознанному тексту (пункты и строки таблиц), а не к правильности правового вывода или полноте OCR.</p>
      </div>

      {report.risks.length === 0 && <p className="text-sm text-slate-600">Сохранённых выводов о рисках нет. Это не доказывает отсутствие рисков.</p>}
      {report.risks.map(risk => (
        <details key={risk.risk_id} className="rounded-xl border border-slate-200 p-4">
          <summary className="font-semibold text-slate-900 cursor-pointer break-words">{risk.title}</summary>
          <div className="mt-3 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="font-medium text-slate-900">Цитата договора</h4>
              <Badge size="sm" variant={risk.source.status === 'matched' ? 'info' : 'warning'}>
                {risk.source.status === 'matched' ? 'Пункт совпал с версией анализа' :
                  risk.source.status === 'unbound' ? 'Пункт найден; связь с выводом не подтверждена' : 'Не подтверждено'}
              </Badge>
            </div>
            {risk.source.quote ? (
              <>
                <p className="text-xs text-slate-600 break-all">{risk.source.title} · {risk.source.xpath}</p>
                <blockquote className="bg-slate-50 rounded-lg border-l-4 border-slate-300 p-3 whitespace-pre-wrap break-words text-sm text-slate-800">
                  {risk.source.quote}
                </blockquote>
                {risk.source.quote_truncated && <p className="text-xs text-slate-500">Показано начало пункта (6000 символов).</p>}
                <p className="text-xs text-slate-600">{risk.source.kind === 'table_row' ? 'Цитата строки таблицы: ячейки разделены переносом строки.' : 'Текст сохранённого распознанного пункта.'} Совпадение не доказывает правильность вывода.</p>
              </>
            ) : <p className="text-sm text-slate-700">Нельзя однозначно связать вывод с исходным пунктом. Проверьте договор вручную.</p>}
            <h4 className="font-medium text-slate-900">Правовые ссылки</h4>
            {risk.legal_references.length > 0 ? risk.legal_references.map((citation, index) => (
              <LegalCitation key={`${citation.citation}-${index}`} citation={citation} />
            )) : <p className="text-sm text-slate-600">Подтверждённых правовых ссылок нет. Правовое основание требует проверки.</p>}
          </div>
        </details>
      ))}
    </div>
  )
}

export default function AnalysisEvidenceSection({ contractId, analysisId }: { contractId: string; analysisId: string }) {
  const userId = useAuthStore(state => state.user?.id)
  const query = useQuery({
    queryKey: ['analysis-evidence', userId, contractId, analysisId],
    queryFn: () => api.getAnalysisEvidence(contractId, analysisId),
    enabled: !!userId && !!analysisId,
    retry: false,
  })
  return (
    <Card className="mb-8">
      <h2 className="text-2xl font-bold text-slate-900 mb-4">Доказательность анализа</h2>
      {query.isLoading && <p className="text-sm text-slate-600">Загрузка ссылок и цитат…</p>}
      {query.isError && <p role="alert" className="text-sm text-amber-800">Не удалось получить доказательства анализа. Попробуйте обновить страницу.</p>}
      {query.data?.analysis_id === analysisId && <EvidenceReport report={query.data} />}
    </Card>
  )
}
