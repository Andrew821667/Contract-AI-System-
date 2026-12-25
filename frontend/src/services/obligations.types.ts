export type ObligationTiming = 'fixed' | 'conditional' | 'unknown'
export type ObligationStatus = 'open' | 'completed' | 'cancelled'
export type ObligationDueState = 'overdue' | 'today' | 'upcoming' | 'waiting_event' | 'unset' | 'completed' | 'cancelled'

export interface ObligationCandidate {
  candidate_id: string
  source_anchor: string
  source_title: string
  source_quote: string
  party: string
  action: string
  timing_kind: ObligationTiming
  timing_text: string
  trigger: string | null
  due_date: string | null
  already_confirmed: boolean
}

export interface ObligationSuggestions {
  candidates: ObligationCandidate[]
  passages_count: number
  omitted_passages: number
  warning: string
}

export interface ContractObligation {
  id: string
  contract_id: string
  candidate_id: string
  source_anchor: string
  source_quote: string
  party: string
  action: string
  timing_kind: ObligationTiming
  timing_text: string
  trigger: string | null
  event_date: string | null
  due_date: string | null
  status: ObligationStatus
  due_state: ObligationDueState
}

export interface ObligationConfirm {
  candidate_id: string
  confirmed_applicable: true
  party: string
  action: string
  timing_kind: ObligationTiming
  timing_text: string
  trigger: string | null
  event_date: string | null
  due_date: string | null
}

export type ObligationUpdate = Partial<Pick<ContractObligation, 'status' | 'event_date' | 'due_date'>>

export interface ObligationList {
  items: ContractObligation[]
  as_of: string
}
export interface DueObligationList extends ObligationList {
  total: number
}
