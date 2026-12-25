'use client'

import { FormEvent, useState } from 'react'
import AppLayout from '@/components/AppLayout'
import Button from '@/components/ui/Button'
import Card from '@/components/ui/Card'
import { useAuthGuard } from '@/hooks/useAuthGuard'
import {
  EconomicInputError, calculatePenalty, calculateFinancing, calculateWithholding,
  calculateTermination, formatRub,
  PenaltyInput, FinancingInput, WithholdingInput, TerminationInput,
} from '@/utils/contractEconomics'

const modes = [
  { id: 'penalty', title: 'Неустойка', description: 'Пени по дневной ставке и предел ответственности' },
  { id: 'financing', title: 'Отсрочка оплаты', description: 'Стоимость финансирования на период отсрочки' },
  { id: 'withholding', title: 'Удержание', description: 'Удержанная и оставшаяся к перечислению сумма' },
  { id: 'termination', title: 'Расторжение', description: 'Сопоставление денежных потоков двух сценариев' },
] as const

type Mode = typeof modes[number]['id']
type Field = { key: string; label: string; hint?: string; choices?: readonly { value: string; label: string }[] }
type Row = { label: string; amount: bigint; emphasis?: boolean }
type Result = { rows: Row[]; explanation: string }

const baseField: Field = { key: 'base', label: 'Расчётная сумма, ₽', hint: 'Цена, задолженность или другая база по условию договора.' }
const daysField: Field = { key: 'days', label: 'Календарные дни', hint: 'Укажите количество дней, рассчитанное по условиям договора.' }
const initialValues: Record<Mode, Record<string, string>> = {
  penalty: { base: '', dailyRate: '', days: '', capKind: 'none', cap: '' },
  financing: { base: '', annualRate: '', days: '', yearBasis: '' },
  withholding: { base: '', kind: 'percent', amount: '' },
  termination: { continueExpenses: '', continueReceipts: '', fee: '', otherExpenses: '', refund: '', otherReceipts: '' },
}

function fieldsFor(mode: Mode, values: Record<string, string>): Field[] {
  switch (mode) {
    case 'penalty': return [
      baseField, { key: 'dailyRate', label: 'Ставка неустойки, % в день', hint: 'Например, 0,1. Используйте ставку из договора.' }, daysField,
      { key: 'capKind', label: 'Предел неустойки', choices: [
        { value: 'none', label: 'Без учёта предела (не задан)' },
        { value: 'rub', label: 'В рублях' },
        { value: 'percent', label: 'В процентах от расчётной суммы' },
      ] },
      ...(values.capKind === 'none' ? [] : [{ key: 'cap', label: values.capKind === 'rub' ? 'Предел, ₽' : 'Предел, %' }]),
    ]
    case 'financing': return [
      baseField, { key: 'annualRate', label: 'Годовая ставка финансирования, %', hint: 'Ваша ставка кредита или стоимость капитала. Не законодательная ставка.' }, daysField,
      { key: 'yearBasis', label: 'Расчётный базис года', choices: [
        { value: '', label: 'Выберите по условиям расчёта' },
        { value: '360', label: '360 дней' }, { value: '365', label: '365 дней' }, { value: '366', label: '366 дней' },
      ] },
    ]
    case 'withholding': return [
      { ...baseField, label: 'Платёж до удержания, ₽' },
      { key: 'kind', label: 'Способ задания удержания', choices: [{ value: 'percent', label: 'В процентах от платежа' }, { value: 'rub', label: 'В рублях' }] },
      { key: 'amount', label: values.kind === 'rub' ? 'Удерживаемая сумма, ₽' : 'Размер удержания, %' },
    ]
    case 'termination': return [
      { key: 'continueExpenses', label: 'Будущие расходы при продолжении, ₽' },
      { key: 'continueReceipts', label: 'Будущие поступления при продолжении, ₽' },
      { key: 'fee', label: 'Платёж при расторжении, ₽', hint: 'Указанный в договоре платёж, компенсация или согласованная сумма.' },
      { key: 'otherExpenses', label: 'Прочие расходы при расторжении, ₽' },
      { key: 'refund', label: 'Ожидаемый возврат аванса, ₽' },
      { key: 'otherReceipts', label: 'Прочие ожидаемые поступления, ₽' },
    ]
  }
}

function getResult(mode: Mode, values: Record<string, string>): Result {
  switch (mode) {
    case 'penalty': {
      const { daily, gross, cap, payable, aboveCap } = calculatePenalty(values as PenaltyInput)
      return { rows: [
        { label: 'Дневное начисление (справочно)', amount: daily },
        { label: 'Начисление за весь период', amount: gross },
        ...(cap === null ? [] : [{ label: 'Заданный предел', amount: cap }, { label: 'Сумма сверх предела', amount: aboveCap }]),
        { label: 'Итог по введённым условиям', amount: payable, emphasis: true },
      ], explanation: `База × дневная ставка / 100 × дни${cap !== null ? '; затем применяется введённый предел' : '; предел не учитывается'}. Дневной результат округлён только для показа; общий рассчитан без промежуточного округления.` }
    }
    case 'financing': {
      const { cost, total } = calculateFinancing(values as FinancingInput)
      return { rows: [{ label: 'Стоимость финансирования', amount: cost, emphasis: true }, { label: 'Сумма плюс эта стоимость', amount: total }],
        explanation: `База × годовая ставка / 100 × дни / ${values.yearBasis}. Простые проценты без капитализации, комиссий и изменения ставок.` }
    }
    case 'withholding': {
      const { withheld, remaining } = calculateWithholding(values as WithholdingInput)
      return { rows: [{ label: 'Удерживаемая сумма', amount: withheld }, { label: 'Сумма к перечислению после удержания', amount: remaining, emphasis: true }],
        explanation: values.kind === 'percent' ? 'Удержание = платёж × процент / 100. Остаток = платёж − удержание.' : 'Остаток = платёж − введённая сумма удержания.' }
    }
    case 'termination': {
      const { continuePayment, expenses, receipts, net, difference } = calculateTermination(values as TerminationInput)
      return { rows: [
        { label: 'Расходы при продолжении (чистые)', amount: continuePayment },
        { label: 'Расходы при расторжении', amount: expenses },
        { label: 'Поступления при расторжении', amount: receipts },
        { label: 'Чистые расходы при расторжении', amount: net },
        { label: 'Разница: расторжение минус продолжение', amount: difference, emphasis: true },
      ], explanation: 'Чистые расходы = расходы − ожидаемые поступления. Разница показывает дополнительные расходы (> 0) или денежную экономию (< 0) при расторжении. Используйте один период сравнения; не включайте одинаковые суммы дважды. Не учитываются неденежные последствия и вероятность взыскания.' }
    }
  }
}

export default function ContractEconomicsPage() {
  const { isReady } = useAuthGuard()
  const [mode, setMode] = useState<Mode>('penalty')
  const [forms, setForms] = useState(initialValues)
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState<EconomicInputError | null>(null)
  const values = forms[mode]
  const fields = fieldsFor(mode, values)

  function update(key: string, value: string) {
    setForms(prev => ({ ...prev, [mode]: { ...prev[mode], [key]: value, ...(key === 'kind' ? { amount: '' } : key === 'capKind' ? { cap: '' } : {}) } }))
    setResult(null)
    setError(null)
  }

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    try {
      setResult(getResult(mode, values))
      setError(null)
    } catch (err) {
      if (!(err instanceof EconomicInputError)) throw err
      setResult(null)
      setError(err)
      document.getElementById(`economic-${err.field}`)?.focus()
    }
  }

  function clear() {
    setForms(prev => ({ ...prev, [mode]: { ...initialValues[mode] } }))
    setError(null)
    setResult(null)
  }

  if (!isReady) return <p className="p-8 text-slate-500" role="status">Проверка сессии…</p>

  const inputStyle = 'w-full rounded-xl border border-slate-400 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-primary-500 focus:outline-none dark:bg-slate-900 dark:text-slate-100 dark:border-slate-600'
  return (
    <AppLayout title="Экономика договора">
      <div className="mx-auto max-w-6xl space-y-5">
        <p className="text-slate-700 dark:text-slate-300">Оцените финансовые последствия условий договора на своих исходных данных.</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3" role="group" aria-label="Вид расчёта">
          {modes.map(item => (
            <button type="button" key={item.id} aria-pressed={mode === item.id}
              onClick={() => { setMode(item.id); setResult(null); setError(null) }}
              className={`rounded-2xl border-2 p-4 text-left transition focus-visible:ring-2 focus-visible:ring-primary-500 ${mode === item.id ? 'border-primary-600 bg-primary-50 dark:bg-slate-800' : 'border-slate-300 bg-white hover:border-primary-400 dark:bg-slate-950 dark:border-slate-600'}`}>
              <span className="block font-bold text-slate-900 dark:text-white">{item.title}</span>
              <span className="mt-1 block text-sm text-slate-600 dark:text-slate-300">{item.description}</span>
            </button>
          ))}
        </div>
        <div className="grid gap-5 lg:grid-cols-2 items-start">
          <Card className="bg-white dark:bg-slate-950 dark:border-slate-700">
            <h2 className="text-xl font-semibold text-slate-900 dark:text-white mb-4">Исходные данные</h2>
            <form noValidate onSubmit={submit} className="space-y-4">
              {fields.map(field => {
                const id = `economic-${field.key}`
                const invalid = error?.field === field.key
                return <div key={field.key}>
                  <label htmlFor={id} className="block font-medium text-sm text-slate-800 dark:text-slate-100 mb-1">{field.label}</label>
                  {field.choices ? (
                    <select id={id} className={inputStyle} value={values[field.key] || ''} onChange={e => update(field.key, e.target.value)} aria-invalid={invalid} aria-describedby={invalid ? `${id}-error` : undefined}>
                      {field.choices.map(choice => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
                    </select>
                  ) : (
                    <input id={id} type="text" inputMode={field.key === 'days' ? 'numeric' : 'decimal'} autoComplete="off" maxLength={32}
                      placeholder="Введите значение" className={inputStyle} value={values[field.key] || ''} onChange={e => update(field.key, e.target.value)} aria-invalid={invalid}
                      aria-describedby={[field.hint ? `${id}-hint` : '', invalid ? `${id}-error` : ''].filter(Boolean).join(' ') || undefined} />
                  )}
                  {field.hint && <p id={`${id}-hint`} className="text-sm text-slate-500 dark:text-slate-400 mt-1">{field.hint}</p>}
                  {invalid && <p id={`${id}-error`} role="alert" className="text-red-700 dark:text-red-300 text-sm mt-1">{error.message}</p>}
                </div>
              })}
              <p className="text-xs text-slate-600 dark:text-slate-400">Денежные суммы в рублях. Если показатель отсутствует, укажите 0.</p>
              <div className="flex flex-wrap gap-2">
                <Button type="submit">Рассчитать</Button>
                <Button variant="outline" onClick={clear}>Очистить</Button>
              </div>
            </form>
          </Card>
          <Card className="bg-white dark:bg-slate-950 dark:border-slate-700">
            <h2 className="text-xl font-semibold text-slate-900 dark:text-white mb-4">Результат расчёта</h2>
            <div aria-live="polite" aria-atomic="true">
              {!result ? <p className="text-slate-600 dark:text-slate-300">Введите исходные данные и нажмите «Рассчитать». Итог не обновляется без подтверждения.</p> : <>
                <dl className="divide-y divide-slate-200 dark:divide-slate-700">
                  {result.rows.map(row => <div key={row.label} className={`py-3 flex flex-wrap justify-between gap-2 ${row.emphasis ? 'text-primary-700 dark:text-primary-300 font-bold' : 'text-slate-800 dark:text-slate-100'}`}>
                    <dt>{row.label}</dt><dd className="tabular-nums text-right break-all">{formatRub(row.amount)}</dd>
                  </div>)}
                </dl>
                <p className="mt-4 text-sm text-slate-600 dark:text-slate-400">{result.explanation}</p>
              </>}
            </div>
          </Card>
        </div>
        <aside className="rounded-xl bg-amber-50 border border-amber-300 p-4 text-sm text-amber-950 dark:bg-amber-950/30 dark:text-amber-100 dark:border-amber-800">
          Расчёт носит сценарный характер и не подтверждает право на взыскание, действительность условия или размер законной ответственности. Проверьте применимые условия, базу, периоды, ставки и ограничения. Копейки округляются по математическому правилу (0,5 вверх). Данные не отправляются на сервер, не сохраняются после ухода со страницы и не передаются ИИ.
        </aside>
      </div>
    </AppLayout>
  )
}
