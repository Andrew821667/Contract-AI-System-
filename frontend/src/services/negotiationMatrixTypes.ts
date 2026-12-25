export type MatrixStance = 'review' | 'must_change' | 'conditional' | 'omit'
export type MatrixStrategy = 'strict' | 'balanced' | 'cooperative'

export interface MatrixCandidate {
  risk_id: number
  severity: string
  title: string
  description: string
  consequences: string
  xpath: string
  reference: string
  original_text: string
  source_status: 'located' | 'unresolved'
  suggestions: string[]
}

export interface MatrixRowEdit {
  risk_id: number
  stance: MatrixStance
  reference: string
  original_text: string
  proposed_text: string
  external_reason: string
  legal_basis: string
  concession_limit: string
  exchange: string
  confirmed: boolean
}

export interface MatrixDraft {
  analysis_id: string
  source_hash: string
  revision: number
  goal: string
  strategy: MatrixStrategy
  rows: MatrixRowEdit[]
}

export type MatrixView = {
  ready: false
  contract_id: string
  candidates: []
  draft: null
} | {
  ready: true
  contract_id: string
  contract_name: string
  analysis_id: string
  analysis_date: string | null
  source_hash: string
  candidates: MatrixCandidate[]
  draft: MatrixDraft
}

export function newMatrixRow(candidate: MatrixCandidate): MatrixRowEdit {
  return {
    risk_id: candidate.risk_id,
    stance: 'review',
    reference: candidate.reference,
    original_text: candidate.original_text,
    proposed_text: '',
    external_reason: '',
    legal_basis: '',
    concession_limit: '',
    exchange: '',
    confirmed: false,
  }
}

export function matrixExportProblem(rows: MatrixRowEdit[]): string | null {
  const selected = rows.filter(r => r.stance === 'must_change' || r.stance === 'conditional')
  if (!selected.length) return 'Выберите хотя бы одно изменение.'
  if (selected.some(r => !r.confirmed || !r.reference.trim() || !r.original_text.trim() || !r.proposed_text.trim())) {
    return 'У выбранных пунктов заполните обе редакции, ссылку и подтвердите сверку.'
  }
  if (selected.some(r => r.stance === 'conditional' && (!r.concession_limit.trim() || !r.exchange.trim()))) {
    return 'Для допустимых уступок определите предел уступки и встречное условие.'
  }
  return null
}
