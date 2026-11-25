import type { OrderWarning } from '../types/api'

const ASKED_PREFIX: Record<string, string> = {
  IGNORED_PRICE_REQUEST: 'Price',
  IGNORED_DISCOUNT_REQUEST: 'Discount',
}

export interface GuardrailRow {
  asked: string
  applied: string
  by: string
}

/** One row of the Guardrail table (Message asked for / Applied instead / Enforced by). Falls back to the sentence for old data. */
export function guardrailRow(w: OrderWarning): GuardrailRow {
  if (w.requested) {
    const prefix = ASKED_PREFIX[w.code]
    return {
      asked: prefix ? `${prefix} “${w.requested}”` : `“${w.requested}”`,
      applied: w.applied || w.message,
      by: w.enforced_by || w.module || '—',
    }
  }
  return { asked: w.item_ref ? `“${w.item_ref}”` : w.code, applied: w.message, by: w.enforced_by || w.module || '—' }
}
