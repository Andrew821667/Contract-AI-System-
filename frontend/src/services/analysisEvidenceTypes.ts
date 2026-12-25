export interface EvidenceCoverage {
  status: 'complete' | 'partial' | 'unknown'
  source_units?: number
  extracted?: number
  checked?: number
  missing?: number
  failed?: number
  ambiguous?: number
  unmatched_responses?: number
  units?: Array<{
    xpath: string
    title: string
    status: 'checked' | 'not_extracted' | 'not_checked' | 'incomplete_text' | 'failed' | 'ambiguous'
  }>
  units_truncated?: boolean
}

export interface EvidenceCitation {
  citation: string
  status: 'verified_local' | 'unverified'
  reason: string
  source_title?: string
  source_url?: string | null
  article?: string
  edition_date?: string | null
  quote?: string
  quote_truncated?: boolean
}

export interface AnalysisEvidenceReport {
  analysis_id: string
  coverage: EvidenceCoverage
  source_bound: boolean
  source_changed: boolean
  risks: Array<{
    risk_id: number
    title: string
    source: {
      status: 'matched' | 'unbound' | 'source_changed' | 'unresolved'
      xpath?: string | null
      title?: string
      kind?: 'clause' | 'table_row'
      quote?: string
      quote_truncated?: boolean
    }
    legal_references: EvidenceCitation[]
  }>
}
