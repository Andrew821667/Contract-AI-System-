export type EffectiveDocumentStatus = 'unknown' | 'confirmed' | 'draft' | 'excluded'
export type EffectiveConfirmation = { status: EffectiveDocumentStatus; effective_from?: string | null }
export type EffectiveTermsRequest = {
  root_id?: string | null
  as_of: string
  confirmations: Record<string, EffectiveConfirmation>
}
export type EffectiveSource = { document_id: string; file_name: string; xpath: string; quote: string }
export type EffectiveVersion = {
  source: EffectiveSource
  document_status: string
  action: 'base' | 'replace' | 'remove'
  text: string | null
  effective_from: string | null
  state: string
  ambiguous: boolean
}
export type EffectiveTermsResult = {
  root_id: string | null
  root_options: { id: string; file_name: string }[]
  as_of: string
  requires_review: boolean
  scope: string
  documents: { id: string; file_name: string; relation: string; hint: string; status: string;
    effective_from: string | null; has_text: boolean; ambiguous: boolean }[]
  clauses: { number: string; state: string; current_source: EffectiveSource | null; versions: EffectiveVersion[] }[]
  unresolved: EffectiveVersion[]
  warnings: string[]
}
