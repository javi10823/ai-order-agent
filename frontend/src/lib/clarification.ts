import type { IssueCandidate, PartialResolution } from '../types/api'
import { formatMoney, formatPercent } from './format'

/** Chip text for a catalog candidate: name plus "COF-GUA-001 · $22.00 · 50 in stock" (parts that exist). */
export function candidateParts(c: IssueCandidate): { name: string; detail: string } {
  const detail = [
    c.sku || null,
    c.unit_price != null ? formatMoney(c.unit_price, c.currency ?? 'USD') : null,
    c.available != null ? `${c.available} in stock` : null,
  ]
    .filter((x): x is string => !!x)
    .join(' · ')
  return { name: c.name, detail }
}

export interface ResolvedRow {
  key: string
  label: string
  value: string
  /** secondary monospace part of the value (SKU) */
  mono?: string
  qty?: string
}

/** "Resolved so far" rows built only from the backend's partial_resolution (no heuristics over trace titles). */
export function resolvedRows(pr: PartialResolution | null | undefined): ResolvedRow[] {
  if (!pr) return []
  const rows: ResolvedRow[] = []
  if (pr.customer) {
    rows.push({ key: 'customer', label: 'Customer', value: `${pr.customer.name} · ${formatPercent(pr.customer.discount_percentage)}` })
  }
  pr.items.forEach((i, k) =>
    rows.push({
      key: `item-${k}`,
      label: `“${i.reference}”`,
      value: i.product_name,
      mono: i.sku,
      qty: `${i.quantity} ${i.quantity === 1 ? 'box' : 'boxes'}`,
    }),
  )
  return rows
}
