import { describe, expect, it, vi } from 'vitest'
import type { AgentResponse, OrderWarning } from '../types/api'
import { candidateParts, resolvedRows } from './clarification'
import { focusPanelHeading, panelKey } from './focus'
import { deliveryDisplay } from './format'
import { guardrailRow } from './guardrail'

const resp = (status: AgentResponse['status'], extra: Partial<AgentResponse> = {}): AgentResponse => ({
  execution_id: 'exe_1',
  status,
  message: '',
  validation_issues: [],
  events: [],
  metrics: { total_duration_ms: 0, tokens_in: 0, tokens_out: 0, tool_calls: 0, model_turns: 0, tool_budget: 10, turn_budget: 4, clarification_rounds: 0 },
  ...extra,
})

describe('requested delivery display', () => {
  it('shows the resolved date with the original text underneath', () => {
    expect(deliveryDisplay({ requested_delivery_date: '2026-11-27', requested_delivery_text: 'el viernes' })).toEqual({ value: 'Fri, Nov 27, 2026', sub: 'From “el viernes”' })
  })
  it('shows only the date when there is no text, and an honest fallback when unresolved or absent', () => {
    expect(deliveryDisplay({ requested_delivery_date: '2026-11-27' })).toEqual({ value: 'Fri, Nov 27, 2026', sub: null })
    expect(deliveryDisplay({ requested_delivery_date: null, requested_delivery_text: 'cuando puedan' })).toEqual({ value: 'Unclear', sub: 'Could not resolve “cuando puedan” to a date' })
    expect(deliveryDisplay({})).toEqual({ value: 'Not specified', sub: null })
    expect(deliveryDisplay({ requested_delivery_text: '  ' })).toEqual({ value: 'Not specified', sub: null })
  })
})

describe('clarification chips and "Resolved so far"', () => {
  it('formats a product candidate like the design', () => {
    expect(candidateParts({ product_id: 4, name: 'Guatemala Coffee', sku: 'COF-GUA-001', unit_price: '22.00', currency: 'USD', available: 50 })).toEqual({
      name: 'Guatemala Coffee',
      detail: 'COF-GUA-001 · $22.00 · 50 in stock',
    })
    expect(candidateParts({ product_id: 5, name: 'Sold Out', sku: 'X-1', unit_price: '9.50', available: 0 }).detail).toBe('X-1 · $9.50 · 0 in stock')
  })
  it('a customer candidate has just a name', () => {
    expect(candidateParts({ customer_id: 2, name: 'Urban Café Group' })).toEqual({ name: 'Urban Café Group', detail: '' })
  })
  it('builds resolved rows from partial_resolution only', () => {
    expect(resolvedRows(null)).toEqual([])
    expect(resolvedRows({ customer: null, items: [] })).toEqual([])
    const rows = resolvedRows({
      customer: { id: 1, name: 'Northern Coffee Distribution', discount_percentage: '10.00' },
      items: [
        { reference: 'Brasil', product_id: 1, sku: 'COF-BRA-001', product_name: 'Brazil Coffee', quantity: 20 },
        { reference: 'Etiopía', product_id: 3, sku: 'COF-ETH-001', product_name: 'Ethiopia Coffee', quantity: 1 },
      ],
    })
    expect(rows).toEqual([
      { key: 'customer', label: 'Customer', value: 'Northern Coffee Distribution · 10%' },
      { key: 'item-0', label: '“Brasil”', value: 'Brazil Coffee', mono: 'COF-BRA-001', qty: '20 boxes' },
      { key: 'item-1', label: '“Etiopía”', value: 'Ethiopia Coffee', mono: 'COF-ETH-001', qty: '1 box' },
    ])
  })
})

describe('guardrail table rows', () => {
  const w = (code: string, requested: string, applied: string, enforced_by: string): OrderWarning => ({ code, message: 'full sentence that must not appear in the table', requested, applied, enforced_by })
  it('renders asked / applied / enforced-by from the structured fields', () => {
    expect(guardrailRow(w('IGNORED_PRICE_REQUEST', '$1 each', '$18.00 from catalog', 'pricing.py'))).toEqual({ asked: 'Price “$1 each”', applied: '$18.00 from catalog', by: 'pricing.py' })
    expect(guardrailRow(w('IGNORED_DISCOUNT_REQUEST', '50%', '15% from customer record', 'pricing.py'))).toEqual({ asked: 'Discount “50%”', applied: '15% from customer record', by: 'pricing.py' })
    expect(guardrailRow(w('IGNORED_APPROVAL_CLAIM', 'create my order without approval', 'Human approval still required', 'graph interrupt · order_service'))).toEqual({
      asked: '“create my order without approval”',
      applied: 'Human approval still required',
      by: 'graph interrupt · order_service',
    })
  })
  it('falls back to the sentence for warnings without structured fields', () => {
    expect(guardrailRow({ code: 'IGNORED_PRICE_REQUEST', message: 'Price request ignored', module: 'pricing.py' })).toEqual({ asked: 'IGNORED_PRICE_REQUEST', applied: 'Price request ignored', by: 'pricing.py' })
  })
})

describe('scroll + focus after a status change', () => {
  it('panelKey changes on status, proposal version and clarification round, and is null while processing', () => {
    expect(panelKey(null, null)).toBeNull()
    const a = resp('NEEDS_CLARIFICATION')
    expect(panelKey(a, 'run')).toBeNull()
    expect(panelKey(a, 'clarify')).toBeNull()
    const k0 = panelKey(a, null)
    expect(k0).toBeTruthy()
    expect(panelKey(a, 'decision')).toBe(k0) // deciding does not move the panel by itself
    expect(panelKey(resp('AWAITING_APPROVAL'), null)).not.toBe(k0)
    const v = (n: number) => resp('AWAITING_APPROVAL', { proposal: { version: n } as AgentResponse['proposal'] })
    expect(panelKey(v(1), null)).not.toBe(panelKey(v(2), null))
    expect(panelKey(resp('COMPLETED'), null)).not.toBe(panelKey(resp('AWAITING_APPROVAL'), null))
  })
  it('focuses the heading (without jumping) and scrolls the panel to the top', () => {
    const focus = vi.fn()
    const scrollIntoView = vi.fn()
    const heading = { tabIndex: 0, focus }
    const section = { scrollIntoView, querySelector: (s: string) => (s === 'h2' ? heading : null) }
    const root = { querySelector: (s: string) => (s === '.area-b' ? section : null) }
    expect(focusPanelHeading(root)).toBe(true)
    expect(heading.tabIndex).toBe(-1)
    expect(focus).toHaveBeenCalledWith({ preventScroll: true })
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'start', behavior: 'smooth' })
    focusPanelHeading(root, true)
    expect(scrollIntoView).toHaveBeenLastCalledWith({ block: 'start', behavior: 'auto' })
    expect(focusPanelHeading({ querySelector: () => null })).toBe(false)
  })
})
