'use client'

import { useEffect, useRef, useState } from 'react'
import { useAuthStore } from '@/stores/authStore'
import { useOrgStore } from '@/stores/orgStore'
import api from '@/services/api'
import { matrixExportProblem, newMatrixRow } from '@/services/negotiationMatrixTypes'
import type { MatrixCandidate, MatrixDraft, MatrixRowEdit, MatrixStance, MatrixStrategy, MatrixView } from '@/services/negotiationMatrixTypes'

const panel = 'bg-white dark:bg-dark-800 rounded-xl border border-gray-200 dark:border-dark-700 p-5 space-y-4'
const input = 'w-full rounded-lg border border-gray-300 dark:border-dark-600 bg-white dark:bg-dark-900 px-3 py-2 text-sm text-gray-800 dark:text-gray-100'
const caption = 'block text-xs font-medium text-gray-600 dark:text-gray-300 mb-1'
const primary = 'px-4 py-2 text-sm font-medium rounded-lg bg-primary-600 hover:bg-primary-700 text-white disabled:opacity-40'
const secondary = 'px-4 py-2 text-sm font-medium rounded-lg border border-gray-300 dark:border-dark-600 text-gray-700 dark:text-gray-200 disabled:opacity-40'
const stanceLabels: Record<MatrixStance, string> = {
  review: 'Не определено', must_change: 'Обязательно изменить', conditional: 'Уступка допустима', omit: 'Не включать в протокол',
}
const severityLabels: Record<string, string> = { critical: 'Критический', high: 'Высокий', medium: 'Средний', low: 'Низкий', info: 'Информация' }

type ReadyView = Extract<MatrixView, { ready: true }>

async function errorText(error: unknown): Promise<string> {
  const response = (error as { response?: { status?: number; data?: unknown } })?.response
  let data = response?.data
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try { data = JSON.parse(await data.text()) } catch { data = null }
  }
  const detail = (data as { detail?: unknown })?.detail
  if (typeof detail === 'string') return detail
  if (response?.status === 409) return 'Черновик или анализ изменились. Обновите матрицу.'
  return 'Не удалось выполнить операцию. Проверьте доступ и повторите попытку.'
}

function Field({ label, value, onChange, limit = 5000, rows = 2 }: {
  label: string; value: string; onChange: (value: string) => void; limit?: number; rows?: number
}) {
  return (
    <label className="block">
      <span className={caption}>{label}</span>
      <textarea className={input} value={value} onChange={e => onChange(e.target.value)} maxLength={limit} rows={rows} />
      {value.length > limit && <span className="text-xs text-red-600">Сократите до {limit} символов, выбрав точный фрагмент.</span>}
    </label>
  )
}

function MatrixCard({ candidate, row, change }: {
  candidate: MatrixCandidate; row: MatrixRowEdit; change: (patch: Partial<MatrixRowEdit>) => void
}) {
  const field = (name: keyof MatrixRowEdit, value: string) => change({ [name]: value, confirmed: false })
  const selected = row.stance === 'must_change' || row.stance === 'conditional'
  return (
    <article className={panel}>
      <div className="flex flex-wrap gap-2 justify-between items-start">
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-400">Риск #{candidate.risk_id} · {severityLabels[candidate.severity] || candidate.severity}</p>
          <h3 className="font-semibold text-gray-900 dark:text-gray-100 mt-1">{candidate.title}</h3>
        </div>
        <label className="min-w-[220px]"><span className={caption}>Решение юриста по риску #{candidate.risk_id}</span>
          <select className={input} value={row.stance} onChange={e => change({ stance: e.target.value as MatrixStance, confirmed: false })}>
            {Object.entries(stanceLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
      </div>
      <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{candidate.description}</p>
      {candidate.consequences && <p className="text-xs text-gray-500 dark:text-gray-400">Последствия по данным анализа: {candidate.consequences}</p>}
      <div className="text-xs bg-gray-50 dark:bg-dark-900 p-3 rounded-lg text-gray-600 dark:text-gray-300">
        {candidate.source_status === 'located'
          ? 'Найден фрагмент по сохранённому адресу; сверьте с исходным документом.'
          : 'Точный источник автоматически не найден. Укажите и проверьте его вручную.'}
        {candidate.xpath && <p className="break-all mt-1">Адрес из анализа: {candidate.xpath}</p>}
        {candidate.original_text && <details className="mt-2"><summary className="cursor-pointer">Найденный исходный фрагмент</summary><p className="mt-1 whitespace-pre-wrap">{candidate.original_text}</p></details>}
      </div>
      {selected && <>
        <Field label="Пункт / ссылка на документ" value={row.reference} onChange={v => field('reference', v)} limit={500} rows={1} />
        <Field label="Исходная редакция (сверенный текст)" value={row.original_text} onChange={v => field('original_text', v)} limit={16000} rows={3} />
        <Field label="Предлагаемая редакция для контрагента" value={row.proposed_text} onChange={v => field('proposed_text', v)} limit={16000} rows={3} />
        {candidate.suggestions.length > 0 && <details className="text-xs text-gray-600 dark:text-gray-300">
          <summary className="cursor-pointer font-medium">Варианты из анализа ({candidate.suggestions.length}) · не согласованы</summary>
          {candidate.suggestions.map((text, idx) => <div key={idx} className="rounded border p-3 mt-2 space-y-2">
            <p className="whitespace-pre-wrap">{text}</p>
            <button type="button" className={secondary} onClick={() => field('proposed_text', text)}>Взять за основу {idx + 1}</button>
          </div>)}
        </details>}
        <div className="grid md:grid-cols-2 gap-3">
          <Field label="Замечание для контрагента (необязательно)" value={row.external_reason} onChange={v => field('external_reason', v)} />
          <Field label="Проверенное правовое обоснование (необязательно)" value={row.legal_basis} onChange={v => field('legal_basis', v)} limit={3000} />
        </div>
        <div className="bg-amber-50 dark:bg-amber-900/20 rounded-lg p-3 space-y-3">
          <p className="text-xs font-semibold text-amber-800 dark:text-amber-200">Внутренняя стратегия. Эти поля не попадут в проект для контрагента.</p>
          <Field label={row.stance === 'conditional' ? 'Предел допустимой уступки (обязательно)' : 'Предел уступки (при необходимости)'} value={row.concession_limit} onChange={v => field('concession_limit', v)} />
          <Field label={row.stance === 'conditional' ? 'Встречное условие / что просить взамен (обязательно)' : 'Что предложить или потребовать взамен'} value={row.exchange} onChange={v => field('exchange', v)} />
        </div>
        <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-200">
          <input type="checkbox" checked={row.confirmed} onChange={e => change({ confirmed: e.target.checked })} className="mt-1" />
          Я сверил(а) источник, исходную редакцию, предложение и проверенные правовые ссылки. Это пока проект, а не согласованные условия.
        </label>
      </>}
    </article>
  )
}

export default function NegotiationMatrix({ documentId }: { documentId: string }) {
  const userId = useAuthStore(state => state.user?.id)
  const orgId = useOrgStore(state => state.selectedOrgId)
  // Deliberately discard local state when the account, tenant or document changes.
  return <MatrixEditor key={`${userId || ''}:${orgId || ''}:${documentId}`} documentId={documentId} />
}

function MatrixEditor({ documentId }: { documentId: string }) {
  const [view, setView] = useState<MatrixView | null>(null)
  const [draft, setDraft] = useState<MatrixDraft | null>(null)
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [dirty, setDirty] = useState(false)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    let cancelled = false
    setView(null); setDraft(null); setError(''); setMessage(''); setDirty(false)
    api.getNegotiationMatrix(documentId).then(data => {
      if (!cancelled) { setView(data); setDraft(data.draft) }
    }).catch(async err => { const msg = await errorText(err); if (!cancelled) setError(msg) })
    return () => { cancelled = true }
  }, [documentId, reload])

  const editDraft = (patch: Partial<MatrixDraft>) => {
    setDraft(old => old && ({ ...old, ...patch }))
    setDirty(true); setMessage('')
  }
  const editRow = (candidate: MatrixCandidate, patch: Partial<MatrixRowEdit>) => {
    setDraft(old => {
      if (!old) return old
      const previous = old.rows.find(r => r.risk_id === candidate.risk_id) || newMatrixRow(candidate)
      return { ...old, rows: [...old.rows.filter(r => r.risk_id !== candidate.risk_id), { ...previous, ...patch }] }
    })
    setDirty(true); setMessage('')
  }
  const orderedDraft = (data: ReadyView, current: MatrixDraft): MatrixDraft => {
    const rows = new Map(current.rows.map(row => [row.risk_id, row]))
    return { ...current, rows: data.candidates.flatMap(c => rows.has(c.risk_id) ? [rows.get(c.risk_id)!] : []) }
  }
  const run = async (action: 'save' | 'export') => {
    if (!view?.ready || !draft) return
    if (busy) return
    setBusy(true); setError(''); setMessage('')
    try {
      const payload = orderedDraft(view, draft)
      if (action === 'save') {
        const saved = await api.saveNegotiationMatrix(documentId, payload)
        if (mounted.current) { setDraft(saved); setDirty(false); setMessage('Черновик сохранён.') }
      } else {
        const blob = await api.exportNegotiationMatrix(documentId, payload)
        if (mounted.current) {
          const url = URL.createObjectURL(blob)
          const link = document.createElement('a')
          link.href = url; link.download = 'disagreement-draft.docx'; link.click()
          setTimeout(() => URL.revokeObjectURL(url), 1000)
          setMessage('Проект DOCX скачан. Контрагенту ничего не направлено.')
        }
      }
    } catch (err) {
      const msg = await errorText(err)
      if (mounted.current) setError(msg)
    } finally { if (mounted.current) setBusy(false) }
  }

  if (!view) return <div className={panel} role="status">{error || 'Загрузка матрицы…'}{error && <button className={secondary} onClick={() => setReload(x => x + 1)}>Повторить</button>}</div>
  if (!view.ready || !draft) return <div className={panel}><h2 className="font-semibold">Матрица пока недоступна</h2><p className="text-sm">Сначала завершите анализ договора. Матрица использует только результаты этого анализа.</p><button className={secondary} onClick={() => setReload(x => x + 1)}>Обновить</button></div>
  const rows = new Map(draft.rows.map(row => [row.risk_id, row]))
  const selectedCount = draft.rows.filter(r => r.stance === 'must_change' || r.stance === 'conditional').length
  const problem = matrixExportProblem(draft.rows)

  return (
    <div className="space-y-4">
      <section className={panel}>
        <h2 className="text-lg font-bold text-gray-900 dark:text-gray-100">Матрица переговоров</h2>
        <p className="text-sm text-gray-600 dark:text-gray-300">Рабочий документ по актуальному анализу. Определите обязательные изменения, допустимые уступки и встречные условия. Ничего не считается согласованным автоматически.</p>
        <p className="text-xs text-gray-500 dark:text-gray-400">{view.contract_name} {view.analysis_date && `· анализ ${new Date(view.analysis_date).toLocaleDateString('ru-RU')}`}</p>
        <fieldset disabled={busy} className="space-y-3 disabled:opacity-60">
          <Field label="Внутренняя цель переговоров" value={draft.goal} onChange={v => editDraft({ goal: v })} limit={2000} />
          <label><span className={caption}>Подход к переговорам (внутренний)</span>
            <select className={input} value={draft.strategy} onChange={e => editDraft({ strategy: e.target.value as MatrixStrategy })}>
              <option value="strict">Строгий: защищать ключевые условия</option>
              <option value="balanced">Сбалансированный: искать встречные условия</option>
              <option value="cooperative">Кооперативный: искать взаимную выгоду</option>
            </select>
          </label>
        </fieldset>
        <p className="text-xs text-gray-500">Редактирование не вызывает ИИ. Сохраняйте внутренние решения кнопкой «Сохранить матрицу». Новый анализ не переносит неподтверждённые решения автоматически.</p>
      </section>
      <fieldset disabled={busy} className="space-y-4 disabled:opacity-60">
        {view.candidates.map(c => <MatrixCard key={c.risk_id} candidate={c} row={rows.get(c.risk_id) || newMatrixRow(c)} change={patch => editRow(c, patch)} />)}
      </fieldset>
      {!view.candidates.length && <div className={panel}>В последнем завершённом анализе нет сохранённых рисков.</div>}
      <section className={panel}>
        <p className="text-sm text-gray-700 dark:text-gray-200">Для протокола выбрано: {selectedCount} из {view.candidates.length}</p>
        {problem && <p className="text-xs text-gray-500 dark:text-gray-400">{problem}</p>}
        {dirty && <p className="text-xs text-amber-700 dark:text-amber-300">Есть несохранённые изменения.</p>}
        {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
        {message && <p role="status" className="text-sm text-green-700 dark:text-green-400">{message}</p>}
        <div className="flex gap-2 flex-wrap">
          <button type="button" className={secondary} disabled={busy || !dirty} onClick={() => run('save')}>Сохранить матрицу</button>
          <button type="button" className={primary} disabled={busy || !!problem} onClick={() => run('export')}>Скачать проект протокола DOCX</button>
          <button type="button" className={secondary} disabled={busy} onClick={() => {
            if (!dirty || window.confirm('Несохранённые изменения будут потеряны. Обновить?')) setReload(x => x + 1)
          }}>Обновить</button>
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-400">В DOCX войдут только ссылочный пункт, исходная и предложенная редакции, явные замечания и правовые ссылки. Внутренние пределы и встречные условия не включаются.</p>
      </section>
    </div>
  )
}
