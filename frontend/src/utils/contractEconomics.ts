/** Exact decimal inputs and ruble results, represented as integer kopecks. */
const ZERO = BigInt(0)
const HUNDRED = BigInt(100)
const ONE = BigInt(1)

export class EconomicInputError extends Error {
  constructor(public readonly field: string, message: string) {
    super(message)
    this.name = 'EconomicInputError'
  }
}

/** Accept Russian decimal separators and spaces between digit groups, never exponents. */
function decimal(raw: string, scale: number, field: string, maxDigits = 14): bigint {
  const value = raw.trim().replace(/[\u00a0\u202f]/g, ' ')
  if (!value) throw new EconomicInputError(field, 'Укажите значение (0, если его нет).')
  // Spaces are allowed only as valid thousands grouping, not inside a digit sequence.
  const match = /^(\d+|\d{1,3}(?: \d{3})+)(?:[.,](\d+))?$/.exec(value)
  if (!match) throw new EconomicInputError(field, 'Введите неотрицательное число без обозначения валюты или процента.')
  const whole = match[1].replace(/ /g, '').replace(/^0+(?=\d)/, '')
  const fraction = match[2] || ''
  if (whole.length > maxDigits || fraction.length > scale) {
    throw new EconomicInputError(field, `До ${maxDigits} цифр перед разделителем${scale ? ` и до ${scale} после` : ', только целое число'}.`)
  }
  return BigInt(whole + fraction.padEnd(scale, '0'))
}

const money = (value: string, field: string) => decimal(value, 2, field)
const rate = (value: string, field: string, max = 100000) => {
  const result = decimal(value, 6, field, 6)
  if (result > BigInt(max) * BigInt(1000000)) {
    throw new EconomicInputError(field, `Процент должен быть не больше ${max}.`)
  }
  return result
}
const days = (value: string, field: string) => {
  const result = decimal(value, 0, field, 5)
  if (result > BigInt(36500)) throw new EconomicInputError(field, 'Максимум 36 500 календарных дней.')
  return result
}
const PERCENT_SCALE = HUNDRED * BigInt(1000000)

/** HALF_UP, once per final value. Positive operands only. */
function divideRounded(num: bigint, den: bigint): bigint {
  const rem = num % den
  return num / den + (rem * BigInt(2) >= den ? ONE : ZERO)
}

function percent(base: bigint, pct: bigint) {
  return divideRounded(base * pct, PERCENT_SCALE)
}

export function formatRub(kopecks: bigint): string {
  const abs = kopecks < ZERO ? -kopecks : kopecks
  const rub = (abs / HUNDRED).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0')
  return `${kopecks < ZERO ? '−' : ''}${rub},${(abs % HUNDRED).toString().padStart(2, '0')}\u00a0₽`
}

export type PenaltyInput = {
  base: string
  dailyRate: string
  days: string
  capKind: 'none' | 'rub' | 'percent'
  cap: string
}

export function calculatePenalty(input: PenaltyInput) {
  const base = money(input.base, 'base')
  const pct = rate(input.dailyRate, 'dailyRate')
  const duration = days(input.days, 'days')
  const daily = percent(base, pct)
  const gross = divideRounded(base * pct * duration, PERCENT_SCALE)
  let cap: bigint | null = null
  if (input.capKind === 'rub') cap = money(input.cap, 'cap')
  if (input.capKind === 'percent') cap = percent(base, rate(input.cap, 'cap'))
  const payable = cap !== null && gross > cap ? cap : gross
  return { daily, gross, cap, payable, aboveCap: gross - payable }
}

export type FinancingInput = { base: string; annualRate: string; days: string; yearBasis: string }

export function calculateFinancing(input: FinancingInput) {
  const base = money(input.base, 'base')
  const pct = rate(input.annualRate, 'annualRate')
  const duration = days(input.days, 'days')
  if (!['360', '365', '366'].includes(input.yearBasis)) {
    throw new EconomicInputError('yearBasis', 'Выберите расчётный базис года.')
  }
  const cost = divideRounded(base * pct * duration, PERCENT_SCALE * BigInt(input.yearBasis))
  return { cost, total: base + cost }
}

export type WithholdingInput = { base: string; kind: 'rub' | 'percent'; amount: string }

export function calculateWithholding(input: WithholdingInput) {
  const base = money(input.base, 'base')
  const amount = input.kind === 'rub'
    ? money(input.amount, 'amount')
    : percent(base, rate(input.amount, 'amount', 100))
  if (amount > base) throw new EconomicInputError('amount', 'Удержание превышает сумму платежа.')
  return { withheld: amount, remaining: base - amount }
}

export type TerminationInput = {
  continueExpenses: string
  continueReceipts: string
  fee: string
  otherExpenses: string
  refund: string
  otherReceipts: string
}

export function calculateTermination(input: TerminationInput) {
  const continuePayment = money(input.continueExpenses, 'continueExpenses') - money(input.continueReceipts, 'continueReceipts')
  const expenses = money(input.fee, 'fee') + money(input.otherExpenses, 'otherExpenses')
  const receipts = money(input.refund, 'refund') + money(input.otherReceipts, 'otherReceipts')
  const net = expenses - receipts
  return { continuePayment, expenses, receipts, net, difference: net - continuePayment }
}
