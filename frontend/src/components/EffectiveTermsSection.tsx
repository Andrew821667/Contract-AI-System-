'use client'

import { useState } from 'react'
import Link from 'next/link'
import api from '@/services/api'
import type { EffectiveConfirmation, EffectiveDocumentStatus, EffectiveSource, EffectiveTermsResult } from '@/services/effectiveTerms'
import Button from '@/components/ui/Button'

const labels: Record<string, string> = {
  active: 'Действует в выбранном сценарии', superseded: 'Заменено', cancelled: 'Исключено',
  conflict: 'Противоречие — нужен выбор юриста', unconfirmed: 'Не подтверждено',
  unknown: 'Не подтверждено', confirmed: 'Подтверждено вами', draft: 'Проект (исключён)',
  draft_suspected: 'Признаки проекта; не подтверждено', excluded: 'Не применяется', future: 'Ещё не действует',
}
const relationLabels: Record<string, string> = {
  main: 'Основной договор', supplementary_agreement: 'Доп. соглашение', specification: 'Спецификация',
  annex: 'Приложение', termination: 'Расторжение', act: 'Акт', addendum: 'Дополнение', custom: 'Связанный документ',
}

function today() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function Source({ source }: { source: EffectiveSource }) {
  return <div className="text-xs text-stone-600 mt-1">
    <Link className="text-primary-700 underline break-words" href={`/contracts/${source.document_id}`}>{source.file_name}</Link>
    <code className="block break-all mt-1">{source.xpath}</code>
    <blockquote className="whitespace-pre-wrap break-words border-l-2 border-stone-300 pl-2 my-2">{source.quote}</blockquote>
  </div>
}

export default function EffectiveTermsSection({ contractId }: { contractId: string }) {
  const [result, setResult] = useState<EffectiveTermsResult | null>(null)
  const [date, setDate] = useState(today)
  const [rootId, setRootId] = useState<string | null>(null)
  const [rootOptions, setRootOptions] = useState<EffectiveTermsResult['root_options']>([])
  const [confirmations, setConfirmations] = useState<Record<string, EffectiveConfirmation>>({})
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const missingDates = Object.values(confirmations).some(c => c.status === 'confirmed' && !c.effective_from)

  const run = async () => {
    setBusy(true); setError('')
    try {
      const next = await api.getEffectiveTerms(contractId, { root_id: rootId, as_of: date, confirmations })
      setResult(next)
      setRootId(next.root_id)
      setRootOptions(next.root_options)
      setDirty(false)
    } catch (e: any) {
      setError(typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : 'Не удалось построить карту условий')
      setDirty(true)
    } finally { setBusy(false) }
  }
  const updateConfirmation = (id: string, patch: Partial<EffectiveConfirmation>) => {
    setConfirmations(prev => ({ ...prev, [id]: { ...(prev[id] || { status: 'unknown' }), ...patch } }))
    setDirty(true)
  }
  return <section className="border-t border-stone-200 mt-6 pt-5" aria-label="Что действует сейчас?">
    <h3 className="text-lg font-bold text-stone-900 mb-2">Что действует сейчас?</h3>
    <p className="text-sm text-stone-600 mb-3">Карта явно пронумерованных условий договора и однозначных изменений в доп. соглашениях без обращения к ИИ. Подлинность подписей не проверяется. Подтвердите применимость и дату каждого документа самостоятельно; это расчётный сценарий, а не правовое заключение. Спецификации, условные изменения, расторжение и непронумерованные условия требуют отдельной проверки.</p>
    <div className="flex flex-wrap gap-3 items-end mb-4">
      <label className="text-sm text-stone-700">На дату
        <input aria-label="Дата сценария" className="block border rounded-lg p-2 mt-1" type="date" value={date} disabled={busy}
          onChange={e => { setDate(e.target.value); setDirty(true) }} />
      </label>
      {!!rootOptions.length && <label className="text-sm text-stone-700">Основной договор
        <select aria-label="Основной договор карты" value={rootId || ''} disabled={busy} className="block max-w-full border rounded-lg p-2 mt-1"
          onChange={e => { setRootId(e.target.value || null); setConfirmations({}); setResult(null); setDirty(true) }}>
          <option value="">Выберите договор</option>
          {rootOptions.map(r => <option key={r.id} value={r.id}>{r.file_name}</option>)}
        </select>
      </label>}
      <Button size="sm" variant="outline" loading={busy} disabled={!date || missingDates} onClick={run}>
        {result ? 'Пересчитать карту' : 'Построить карту'}
      </Button>
    </div>
    {error && <p role="alert" className="text-red-700 text-sm mb-3">{error}</p>}
    {result && !!result.documents.length && <div className="space-y-2 mb-4">
      {result.documents.map(doc => {
        const selected = confirmations[doc.id] || { status: 'unknown' }
        return <div key={doc.id} className="border rounded-lg p-3 flex flex-wrap gap-3 items-end">
          <div className="min-w-0 flex-1">
            <div className="font-medium text-sm break-words">{doc.file_name}</div>
            <div className="text-xs text-stone-600">{relationLabels[doc.relation] || doc.relation} · {labels[doc.status] || doc.status}</div>
            <div className="text-xs text-stone-600">{doc.hint === 'signature_declared' ? 'В тексте заявлена подпись, но не проверена' : doc.hint === 'draft_indicated' ? 'Обнаружены признаки проекта' : 'Достоверных сведений о подписи нет'}{!doc.has_text && ' · Исходный текст не распознан'}{doc.ambiguous && ' · Неоднозначная связь'}</div>
          </div>
          <label className="text-xs text-stone-700">Применимость (подтверждает юрист)
            <select className="block border rounded-lg p-2 mt-1 text-sm" disabled={busy} value={selected.status}
              aria-label={`Применимость ${doc.file_name}`}
              onChange={e => updateConfirmation(doc.id, { status: e.target.value as EffectiveDocumentStatus, effective_from: null })}>
              <option value="unknown">Не знаю</option>
              <option value="confirmed">Подтверждаю действие</option>
              <option value="draft">Подтверждаю: проект</option>
              <option value="excluded">Не применяется</option>
            </select>
          </label>
          {selected.status === 'confirmed' && <label className="text-xs text-stone-700">Дата начала действия
            <input aria-label={`Дата действия ${doc.file_name}`} type="date" className="block border rounded-lg p-2 mt-1 text-sm" value={selected.effective_from || ''}
              disabled={busy} onChange={e => updateConfirmation(doc.id, { effective_from: e.target.value || null })} />
          </label>}
        </div>
      })}
      <p className="text-xs text-stone-500">Выбор не изменяет документы и не записывается в базу. {missingDates && 'Укажите дату начала действия для всех подтвержденных документов.'}</p>
    </div>}
    {dirty && result && <p className="text-sm text-amber-800 mb-3" role="status">Параметры изменились. Пересчитайте карту, чтобы увидеть новые выводы.</p>}
    {result && !dirty && <div className="space-y-4" aria-live="polite">
      {result.requires_review && <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-sm text-amber-900">
        <p className="font-semibold">Требуется ручная проверка — выводы условны и не подтверждают полноту договора.</p>
        <ul className="list-disc pl-5 mt-1">{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
      </div>}
      {result.clauses.map(clause => <div key={clause.number} className="rounded-lg border p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-sm"><span>Пункт {clause.number}</span><span className={clause.state === 'conflict' ? 'text-red-700' : 'text-stone-700'}>{labels[clause.state] || clause.state}</span></div>
        {clause.versions.map((v, i) => <div key={i} className="mt-3 border-t pt-2">
          <p className="text-xs font-medium text-stone-700">{labels[v.state] || v.state} {v.effective_from ? `· с ${v.effective_from}` : ''}</p>
          {v.text && <p className="text-sm text-stone-900 whitespace-pre-wrap break-words">{v.text}</p>}
          <Source source={v.source} />
        </div>)}
      </div>)}
      {result.unresolved.length > 0 && <details className="border rounded-lg p-3">
        <summary className="font-semibold text-sm cursor-pointer">Условия для ручной проверки ({result.unresolved.length}) — ручная проверка</summary>
        {result.unresolved.map((v, i) => <Source source={v.source} key={i} />)}
      </details>}
    </div>}
  </section>
}
