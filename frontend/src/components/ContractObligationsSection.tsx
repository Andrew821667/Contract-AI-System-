'use client'

import { useState } from 'react'
import Link from 'next/link'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import Card from '@/components/ui/Card'
import Button from '@/components/ui/Button'
import api from '@/services/api'
import { useAuthStore } from '@/stores/authStore'
import type {
  ContractObligation, ObligationCandidate, ObligationConfirm, ObligationSuggestions,
  ObligationTiming, ObligationUpdate,
} from '@/services/obligations.types'

const field = 'w-full rounded-lg border border-slate-400 bg-transparent p-2 text-sm'
const labels: Record<string, string> = {
  overdue: 'Просрочено', today: 'Срок сегодня', upcoming: 'Открыто',
  waiting_event: 'Ожидается событие', unset: 'Срок не определён',
  completed: 'Исполнено', cancelled: 'Снято с контроля',
}

export function dueLabel(row: ContractObligation) {
  return labels[row.due_state] || row.due_state
}

function errorMessage(error: unknown) {
  const err = error as { response?: { data?: { detail?: unknown } } }
  const msg = err?.response?.data?.detail
  if (typeof msg === 'string') return msg
  if (Array.isArray(msg)) {
    const first = msg[0] as { msg?: string } | undefined
    if (first?.msg) return first.msg
  }
  return 'Не удалось выполнить действие. Повторите попытку.'
}

function CandidateReview({ candidate, pending, onConfirm, onCancel }: {
  candidate: ObligationCandidate
  pending: boolean
  onConfirm: (data: ObligationConfirm) => void
  onCancel: () => void
}) {
  const [party, setParty] = useState(candidate.party)
  const [action, setAction] = useState(candidate.action)
  const [kind, setKind] = useState(candidate.timing_kind)
  const [trigger, setTrigger] = useState(candidate.trigger || '')
  const [timing, setTiming] = useState(candidate.timing_text)
  const [eventDate, setEventDate] = useState('')
  const [date, setDate] = useState(candidate.due_date || '')
  const [reviewed, setReviewed] = useState(false)
  const canSave = reviewed && party.trim() && action.trim()
    && (kind === 'unknown' || kind === 'fixed' && date || kind === 'conditional'
      && trigger.trim() && (!date || !!eventDate && date >= eventDate))

  function changeKind(next: ObligationTiming) {
    setKind(next)
    setDate('')
    setEventDate('')
  }

  return (
    <form className="space-y-3 rounded-xl border border-primary-400 p-4" onSubmit={(e) => {
      e.preventDefault()
      if (!canSave || pending) return
      onConfirm({
        candidate_id: candidate.candidate_id, confirmed_applicable: true,
        party: party.trim(), action: action.trim(), timing_kind: kind,
        timing_text: timing.trim(), trigger: kind === 'conditional' ? trigger.trim() : null,
        due_date: kind !== 'unknown' && date ? date : null,
        event_date: kind === 'conditional' && eventDate ? eventDate : null,
      })
    }}>
      <p className="font-semibold">{candidate.source_title || 'Фрагмент договора'}</p>
      <blockquote className="whitespace-pre-wrap break-words border-l-4 border-slate-400 pl-3 text-sm">
        {candidate.source_quote}
      </blockquote>
      <p className="break-all text-xs text-gray-500">Источник: {candidate.source_anchor}</p>
      <label className="block text-sm">Сторона (проверьте и уточните)
        <input className={field} value={party} onChange={(e) => setParty(e.target.value)} required maxLength={255} />
      </label>
      <label className="block text-sm">Что необходимо исполнить
        <textarea className={field} rows={3} value={action} onChange={(e) => setAction(e.target.value)} required maxLength={6000} />
      </label>
      <label className="block text-sm">Тип срока
        <select className={field} value={kind} onChange={(e) => changeKind(e.target.value as ObligationTiming)}>
          <option value="fixed">Точная календарная дата</option>
          <option value="conditional">Срок зависит от события</option>
          <option value="unknown">Срок не определён</option>
        </select>
      </label>
      <label className="block text-sm">Формулировка срока (как в договоре)
        <input className={field} value={timing} onChange={(e) => setTiming(e.target.value)} maxLength={6000} />
      </label>
      {kind === 'conditional' && (
        <>
          <label className="block text-sm">Событие, от которого зависит срок
            <input className={field} value={trigger} onChange={(e) => setTrigger(e.target.value)} required maxLength={6000} />
          </label>
          <label className="block text-sm">Фактическая дата события (если уже произошло)
            <input type="date" className={field} value={eventDate} onChange={(e) => {
              setEventDate(e.target.value)
              setDate('')
            }} />
          </label>
          <p className="text-xs text-gray-500">Без подтверждённого события срок в календаре не рассчитывается. Юрист проверяет дату с учётом правил исчисления сроков.</p>
        </>
      )}
      {(kind === 'fixed' || kind === 'conditional' && eventDate) && (
        <label className="block text-sm">Проверенная дата исполнения
          <input type="date" className={field} min={kind === 'conditional' ? eventDate : undefined}
            value={date} onChange={(e) => setDate(e.target.value)} required={kind === 'fixed'} />
        </label>
      )}
      <label className="flex items-start gap-2 text-sm">
        <input className="mt-1" type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
        Подтверждаю, что проверил исходный документ, его подписание, актуальность условия и указанные данные. Это обязательство подлежит исполнению.
      </label>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={!canSave} loading={pending}>Подтвердить в реестре</Button>
        <Button size="sm" variant="outline" onClick={onCancel} disabled={pending}>Отмена</Button>
      </div>
    </form>
  )
}

function ObligationRow({ row, onChange, pending }: {
  row: ContractObligation
  onChange: (data: ObligationUpdate) => void
  pending: boolean
}) {
  const [edit, setEdit] = useState(false)
  const [event, setEvent] = useState(row.event_date || '')
  const [due, setDue] = useState(row.due_date || '')
  const urgent = row.due_state === 'overdue' || row.due_state === 'today'
  return (
    <article className="space-y-2 rounded-xl border border-slate-300 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold break-words">{row.party}</p>
        <span className={`text-sm font-semibold ${urgent ? 'text-red-600' : 'text-primary-500'}`}>{dueLabel(row)}</span>
      </div>
      <p className="whitespace-pre-wrap break-words text-sm">{row.action}</p>
      {row.timing_text && <p className="text-sm break-words">Условие срока: {row.timing_text}</p>}
      {row.trigger && <p className="text-sm break-words">Событие: {row.trigger}</p>}
      <p className="text-sm">Дата исполнения: {row.due_date || 'не установлена'}{row.event_date && `; событие: ${row.event_date}`}</p>
      <details className="text-sm">
        <summary className="cursor-pointer">Цитата и источник</summary>
        <blockquote className="mt-2 whitespace-pre-wrap break-words border-l-4 border-slate-400 pl-3">{row.source_quote}</blockquote>
        <p className="break-all text-xs text-gray-500">{row.source_anchor}</p>
      </details>
      {row.status === 'open' && edit && (
        <form className="space-y-2" onSubmit={(e) => {
          e.preventDefault()
          if (pending) return
          onChange({ due_date: due || null, event_date: event || null })
          setEdit(false)
        }}>
          {row.timing_kind === 'conditional' && <label className="block text-sm">Фактическая дата события
            <input className={field} type="date" value={event} onChange={(e) => {
              setEvent(e.target.value)
              setDue('')
            }} />
          </label>}
          {(row.timing_kind !== 'conditional' || event) && <label className="block text-sm">Проверенная дата исполнения
            <input className={field} type="date" value={due} min={event || undefined}
              required={row.timing_kind === 'fixed'} onChange={(e) => setDue(e.target.value)} />
          </label>}
          <p className="text-xs text-gray-500">Дата устанавливается вами после проверки, а не вычисляется автоматически.</p>
          <Button size="sm" type="submit" disabled={pending}>Сохранить</Button>{' '}
          <Button size="sm" variant="outline" onClick={() => setEdit(false)}>Отмена</Button>
        </form>
      )}
      <div className="flex flex-wrap gap-2">
        {row.status === 'open' ? (
          <>
            {row.timing_kind !== 'unknown' && !edit && <Button size="sm" variant="outline" onClick={() => {
              setEvent(row.event_date || '')
              setDue(row.due_date || '')
              setEdit(true)
            }}>Уточнить срок</Button>}
            <Button size="sm" variant="success" onClick={() => onChange({ status: 'completed' })} disabled={pending}>Исполнено</Button>
            <Button size="sm" variant="outline" onClick={() => onChange({ status: 'cancelled' })} disabled={pending}>Снять с контроля</Button>
          </>
        ) : <Button size="sm" variant="outline" onClick={() => onChange({ status: 'open' })} disabled={pending}>Возобновить контроль</Button>}
      </div>
    </article>
  )
}

export default function ContractObligationsSection({ contractId }: { contractId: string }) {
  const qc = useQueryClient()
  const ownerId = useAuthStore((s) => s.user?.id)
  const key = ['contract-obligations', ownerId, contractId]
  const [suggestions, setSuggestions] = useState<ObligationSuggestions | null>(null)
  const [selected, setSelected] = useState<ObligationCandidate | null>(null)
  const [error, setError] = useState('')
  const list = useQuery({ queryKey: key, queryFn: () => api.listContractObligations(contractId), enabled: !!ownerId, retry: false })
  const refresh = () => {
    qc.invalidateQueries({ queryKey: key })
    qc.invalidateQueries({ queryKey: ['due-obligations', ownerId] })
  }
  const suggest = useMutation({
    mutationFn: () => api.suggestContractObligations(contractId),
    onMutate: () => { setError(''); setSelected(null) },
    onSuccess: setSuggestions,
    onError: (err) => setError(errorMessage(err)),
  })
  const confirm = useMutation({
    mutationFn: (data: ObligationConfirm) => api.confirmContractObligation(contractId, data),
    onMutate: () => setError(''),
    onSuccess: (row) => {
      setSelected(null)
      setSuggestions((s) => s && ({ ...s, candidates: s.candidates.map((c) =>
        c.candidate_id === row.candidate_id ? { ...c, already_confirmed: true } : c) }))
      refresh()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const update = useMutation({
    mutationFn: ({ id, data }: { id: string; data: ObligationUpdate }) => api.updateContractObligation(contractId, id, data),
    onMutate: () => setError(''),
    onSuccess: refresh,
    onError: (err) => setError(errorMessage(err)),
  })

  if (!ownerId) return null
  const rows = list.data?.items || []
  return (
    <Card className="mb-6 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">Исполнение обязательств</h2>
          <p className="text-sm text-gray-500">Контроль после подтверждения условий юристом, независимо от согласования.</p>
        </div>
        <Link href="/contracts/obligations" className="text-sm font-semibold text-primary-500 underline">Все сроки</Link>
      </div>
      {list.isLoading && <p className="text-sm">Загрузка реестра…</p>}
      {list.isError && <p role="alert" className="text-sm text-red-600">{errorMessage(list.error)}</p>}
      {!list.isLoading && !list.isError && <>
        <p className="text-sm">Открыто: {rows.filter((r) => r.status === 'open').length} · Просрочено: {rows.filter((r) => r.due_state === 'overdue').length}</p>
        <Button size="sm" variant="outline" loading={suggest.isPending} onClick={() => suggest.mutate()}>Найти условия в документе</Button>
        <p className="text-xs text-gray-500">Система не подтверждает подписание и не учитывает автоматически отменённые редакции. Проверяйте актуальность условий. Нет внешней рассылки.</p>
        {suggestions && (
          <section className="space-y-3">
            <h3 className="font-semibold">Предложения для проверки</h3>
            <p className="text-sm">{suggestions.warning}</p>
            {suggestions.omitted_passages > 0 && <p role="alert" className="text-sm text-amber-600">Пропущено длинных/сверхлимитных фрагментов: {suggestions.omitted_passages}. Их необходимо проверить отдельно.</p>}
            {suggestions.candidates.length === 0 && <p className="text-sm">Кандидаты не найдены. Проверьте текст самостоятельно.</p>}
            {suggestions.candidates.map((candidate) => selected?.candidate_id === candidate.candidate_id ? (
              <CandidateReview key={candidate.candidate_id} candidate={candidate} pending={confirm.isPending}
                onConfirm={(data) => confirm.mutate(data)} onCancel={() => setSelected(null)} />
            ) : (
              <article key={candidate.candidate_id} className="space-y-2 rounded-xl border border-slate-300 p-3">
                <p className="text-sm font-semibold">{candidate.source_title || 'Фрагмент договора'}</p>
                <p className="whitespace-pre-wrap break-words text-sm">{candidate.source_quote}</p>
                {candidate.already_confirmed ? <p className="text-sm text-primary-500">Уже в реестре</p> :
                  <Button size="sm" variant="outline" onClick={() => setSelected(candidate)} disabled={confirm.isPending}>Проверить и подтвердить</Button>}
              </article>
            ))}
          </section>
        )}
        {rows.length === 0 && <p className="text-sm">Пока нет подтверждённых обязательств.</p>}
        {rows.map((row) => <ObligationRow key={row.id} row={row}
          pending={update.isPending} onChange={(data) => update.mutate({ id: row.id, data })} />)}
      </>}
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    </Card>
  )
}
