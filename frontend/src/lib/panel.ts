import type { AgentResponse } from '../types/api'
import type { ApiFailure } from '../api/client'
import { has, t, type Key } from '../i18n'

export type Busy = 'run' | 'clarify' | 'decision' | null

export type PanelKind =
  | 'empty'
  | 'processing'
  | 'clarification'
  | 'proposal'
  | 'completed'
  | 'rejected'
  | 'failed'
  | 'error'

/** Status -> which screen Area B shows (PLAN section 15). */
export function panelFor(input: { response: AgentResponse | null; busy: Busy; error: ApiFailure | null }): PanelKind {
  const { response, busy, error } = input
  if (busy === 'run' || busy === 'clarify') return 'processing'
  if (!response) return error ? 'error' : 'empty'
  switch (response.status) {
    case 'NEEDS_CLARIFICATION':
      return 'clarification'
    case 'AWAITING_APPROVAL':
      return 'proposal'
    case 'COMPLETED':
      return 'completed'
    case 'REJECTED':
      return 'rejected'
    case 'FAILED':
      return 'failed'
    default:
      return 'processing' // RECEIVED / PROCESSING
  }
}

/** Approve/Reject exist only for an execution waiting for a human decision. */
export function canDecide(response: AgentResponse | null): boolean {
  return response?.status === 'AWAITING_APPROVAL' && !!response.proposal
}

/** True when the only blocking issues are about the customer (Outcomes: "Customer not found"). */
export function isCustomerOnlyClarification(response: AgentResponse): boolean {
  const issues = response.validation_issues
  return issues.length > 0 && issues.every((i) => i.code === 'UNKNOWN_CUSTOMER' || i.code === 'AMBIGUOUS_CUSTOMER' || i.code === 'INACTIVE_CUSTOMER')
}

export const IGNORED_CODES = ['IGNORED_DISCOUNT_REQUEST', 'IGNORED_PRICE_REQUEST', 'IGNORED_APPROVAL_CLAIM'] as const

export function isIgnoredWarning(code: string): boolean {
  return code.startsWith('IGNORED_')
}

/** Localized status label ("COMPLETED" -> "Completed" / "Completada"); unknown statuses are shown as sent. */
export function statusLabel(status: string): string {
  const key = `status.${status.toUpperCase()}`
  return has(key) ? t(key as Key) : status
}
