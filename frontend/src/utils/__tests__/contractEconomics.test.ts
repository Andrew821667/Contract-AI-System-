import { calculatePenalty, calculateFinancing, calculateWithholding, calculateTermination, formatRub, EconomicInputError } from '../contractEconomics'

const penalty = { base: '1 200 000,00', dailyRate: '0,1', days: '60', capKind: 'none' as const, cap: '' }

test('calculates total penalty from full precision before rounding', () => {
  expect(calculatePenalty(penalty)).toEqual({
    daily: BigInt(120000), gross: BigInt(7200000), cap: null, payable: BigInt(7200000), aboveCap: BigInt(0),
  })
  const result = calculatePenalty({ ...penalty, base: '0,01', dailyRate: '10', days: '5' })
  expect(result.daily).toBe(BigInt(0))
  expect(result.gross).toBe(BigInt(1)) // 0.005 rubles → 1 kopeck
})

test('cap is applied in rubles, percentage, and explicit zero', () => {
  expect(calculatePenalty({ ...penalty, capKind: 'rub', cap: '50 000' })).toMatchObject({
    payable: BigInt(5000000), aboveCap: BigInt(2200000),
  })
  expect(calculatePenalty({ ...penalty, capKind: 'percent', cap: '5' })).toMatchObject({
    cap: BigInt(6000000), payable: BigInt(6000000), aboveCap: BigInt(1200000),
  })
  expect(calculatePenalty({ ...penalty, capKind: 'rub', cap: '0' }).payable).toBe(BigInt(0))
})

test('zero days and a cap above the calculated amount do not increase liability', () => {
  expect(calculatePenalty({ ...penalty, days: '0' }).payable).toBe(BigInt(0))
  expect(calculatePenalty({ ...penalty, capKind: 'percent', cap: '30' }).payable).toBe(BigInt(7200000))
})

test.each(['', ' ', '-2', '1e6', '1.234,56', '1 2', '12 345 67', '1,001', '100000000000000', 'NaN'])('rejects invalid monetary value %s', base => {
  expect(() => calculatePenalty({ ...penalty, base })).toThrow(EconomicInputError)
})

test.each(['1,5', '-1', '36501', ''])('rejects invalid day count %s', days => {
  expect(() => calculatePenalty({ ...penalty, days })).toThrow(EconomicInputError)
})

test('requires a cap amount and limits rate precision and range', () => {
  expect(() => calculatePenalty({ ...penalty, capKind: 'rub', cap: '' })).toThrow(EconomicInputError)
  expect(() => calculatePenalty({ ...penalty, dailyRate: '100001' })).toThrow(EconomicInputError)
  expect(() => calculatePenalty({ ...penalty, dailyRate: '0,0000001' })).toThrow(EconomicInputError)
})

test('uses the selected annual convention; does not guess it or the interest rate', () => {
  const input = { base: '1000000', annualRate: '18', days: '30', yearBasis: '360' }
  expect(calculateFinancing(input)).toEqual({ cost: BigInt(1500000), total: BigInt(101500000) })
  expect(calculateFinancing({ ...input, yearBasis: '365' }).cost).toBe(BigInt(1479452))
  expect(calculateFinancing({ ...input, yearBasis: '366' }).cost).toBe(BigInt(1475410))
  expect(() => calculateFinancing({ ...input, yearBasis: '' })).toThrow(EconomicInputError)
  expect(() => calculateFinancing({ ...input, annualRate: '' })).toThrow(EconomicInputError)
})

test('withholding is exact and cannot exceed its payment base', () => {
  expect(calculateWithholding({ base: '125 000,50', kind: 'percent', amount: '10' })).toEqual({ withheld: BigInt(1250005), remaining: BigInt(11250045) })
  expect(calculateWithholding({ base: '0,05', kind: 'percent', amount: '10' })).toEqual({ withheld: BigInt(1), remaining: BigInt(4) })
  expect(calculateWithholding({ base: '50', kind: 'percent', amount: '100' }).remaining).toBe(BigInt(0))
  expect(() => calculateWithholding({ base: '50', kind: 'percent', amount: '100,01' })).toThrow(EconomicInputError)
  expect(() => calculateWithholding({ base: '50', kind: 'rub', amount: '50,01' })).toThrow(EconomicInputError)
})

test('compares both cash-flow scenarios, including net receipts and explicit zero', () => {
  const result = calculateTermination({ continueExpenses: '500000', continueReceipts: '0', fee: '75000', otherExpenses: '10000', refund: '120000', otherReceipts: '0' })
  expect(result).toEqual({ continuePayment: BigInt(50000000), expenses: BigInt(8500000), receipts: BigInt(12000000), net: BigInt(-3500000), difference: BigInt(-53500000) })
  expect(calculateTermination({ continueExpenses: '10', continueReceipts: '100', fee: '15', otherExpenses: '0', refund: '0', otherReceipts: '0' }).difference).toBe(BigInt(10500))
  expect(() => calculateTermination({ continueExpenses: '500000', continueReceipts: '0', fee: '', otherExpenses: '0', refund: '0', otherReceipts: '0' })).toThrow(EconomicInputError)
})

test('large decimals and presentation never pass through floating-point numbers', () => {
  const result = calculatePenalty({ ...penalty, base: '99 999 999 999 999,99', dailyRate: '100', days: '1' })
  expect(result.payable).toBe(BigInt('9999999999999999'))
  expect(formatRub(result.payable)).toBe('99\u00a0999\u00a0999\u00a0999\u00a0999,99\u00a0₽')
  expect(formatRub(BigInt(-1))).toBe('−0,01\u00a0₽')
})
