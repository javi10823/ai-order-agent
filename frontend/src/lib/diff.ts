import type { OrderProposal, ResolvedOrderItem } from '../types/api'
import { formatDate, formatMoney, formatMoneyNegative, formatPercent } from './format'
import { t } from '../i18n'

export interface DiffRow {
  label: string
  before: string
  after: string
  emphasis?: 'warn' | 'total'
}

export interface ProposalDiff {
  rows: DiffRow[]
  /** e.g. "Ethiopia Coffee went from 3 to 2 available" */
  stockChanges: string[]
  unchanged: string
}

const shortName = (n: string) => n.replace(/\s+Coffee$/i, '')

export function isStale(previous: OrderProposal | null, current: OrderProposal | null): boolean {
  return !!previous && !!current && previous.execution_id === current.execution_id && current.version > previous.version
}

/** v-old vs v-new. Values are the API's strings; nothing is computed. */
export function diffProposals(prev: OrderProposal, next: OrderProposal): ProposalDiff {
  const rows: DiffRow[] = []
  const stockChanges: string[] = []
  const unchangedItems: string[] = []
  const cur = new Map<number, ResolvedOrderItem>(next.items.map((i) => [i.product_id, i]))

  for (const old of prev.items) {
    const now = cur.get(old.product_id)
    if (!now) {
      rows.push({ label: t('diff.line', { name: shortName(old.product_name) }), before: `${old.fulfillable_quantity}`, after: t('diff.removed') })
      continue
    }
    if (old.available_quantity !== now.available_quantity) {
      rows.push({ label: t('diff.available', { name: shortName(old.product_name) }), before: `${old.available_quantity}`, after: `${now.available_quantity}`, emphasis: 'warn' })
      stockChanges.push(t('diff.stockWent', { name: old.product_name, from: old.available_quantity, to: now.available_quantity }))
    }
    if (old.unit_price !== now.unit_price) {
      rows.push({ label: t('diff.unitPrice', { name: shortName(old.product_name) }), before: formatMoney(old.unit_price, old.currency), after: formatMoney(now.unit_price, now.currency), emphasis: 'warn' })
    }
    if (old.fulfillable_quantity !== now.fulfillable_quantity || old.shortage_quantity !== now.shortage_quantity) {
      rows.push({
        label: t('diff.fulfillShort', { name: shortName(old.product_name) }),
        before: `${old.fulfillable_quantity} / ${old.shortage_quantity}`,
        after: `${now.fulfillable_quantity} / ${now.shortage_quantity}`,
      })
    } else {
      unchangedItems.push(`${shortName(old.product_name)} ${old.fulfillable_quantity} × ${formatMoney(old.unit_price, old.currency)}`)
    }
  }
  const cur2 = next.currency
  if (prev.fulfillable_subtotal !== next.fulfillable_subtotal)
    rows.push({ label: t('diff.subtotal'), before: formatMoney(prev.fulfillable_subtotal, prev.currency), after: formatMoney(next.fulfillable_subtotal, cur2) })
  if (prev.discount_amount !== next.discount_amount || prev.discount_percentage !== next.discount_percentage)
    rows.push({
      label: t('diff.discount', { pct: formatPercent(next.discount_percentage) }),
      before: formatMoneyNegative(prev.discount_amount, prev.currency),
      after: formatMoneyNegative(next.discount_amount, cur2),
    })
  rows.push({
    label: t('diff.payable'),
    before: formatMoney(prev.final_payable_amount, prev.currency),
    after: formatMoney(next.final_payable_amount, cur2),
    emphasis: 'total',
  })

  const unchanged: string[] = []
  if (prev.customer_id === next.customer_id) unchanged.push(t('diff.u.customer'))
  if (prev.discount_percentage === next.discount_percentage) unchanged.push(t('diff.u.discount'))
  unchanged.push(...unchangedItems)
  if (prev.requested_total === next.requested_total) unchanged.push(t('diff.u.requestedTotal', { amount: formatMoney(next.requested_total, cur2) }))
  const d = formatDate(next.requested_delivery_date)
  if (d && prev.requested_delivery_date === next.requested_delivery_date) unchanged.push(t('diff.u.delivery', { date: d.replace(/,? \d{4}$/, '') }))

  return { rows, stockChanges, unchanged: unchanged.length ? t('diff.unchanged', { list: unchanged.join(', ') }) : '' }
}
