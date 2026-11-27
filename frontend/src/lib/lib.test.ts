import { describe, expect, it } from 'vitest'
import { ApiFailure } from '../api/client'
import type { AgentResponse, OrderProposal } from '../types/api'
import { diffProposals, isStale } from './diff'
import { EXAMPLES, MAX_MESSAGE_CHARS } from './examples'
import { formatDate, formatDuration, formatMoney, formatMoneyNegative, formatOrderId, formatPercent, formatProposalId, pluralUnit, shortFingerprint } from './format'
import { canDecide, isCustomerOnlyClarification, panelFor } from './panel'
import { proposalFromDetails } from './useExecution'

const resp = (status: AgentResponse['status'], extra: Partial<AgentResponse> = {}): AgentResponse => ({
  execution_id: 'exe_1',
  status,
  message: '',
  validation_issues: [],
  events: [],
  metrics: { total_duration_ms: 0, tokens_in: 0, tokens_out: 0, tool_calls: 0, model_turns: 0, tool_budget: 10, turn_budget: 4, clarification_rounds: 0 },
  ...extra,
})

const proposal = (version: number, ethAvailable: number): OrderProposal => ({
  proposal_id: 'prp_1',
  execution_id: 'exe_1',
  version,
  fingerprint: 'abcdef0123456789',
  customer_id: 1,
  customer_name: 'Northern Coffee Distribution',
  items: [
    {
      product_id: 3, sku: 'COF-ETH-001', product_name: 'Ethiopia Coffee', unit_of_measure: 'box',
      requested_quantity: 5, available_quantity: ethAvailable, fulfillable_quantity: ethAvailable, shortage_quantity: 5 - ethAvailable,
      unit_price: '30.00', line_total: '90.00', requested_line_total: '150.00', currency: 'USD',
    },
  ],
  requested_subtotal: '800.00', requested_discount: '80.00', requested_total: '720.00',
  fulfillable_subtotal: version === 1 ? '740.00' : '710.00', discount_percentage: '10.00',
  discount_amount: version === 1 ? '74.00' : '71.00', final_payable_amount: version === 1 ? '666.00' : '639.00',
  currency: 'USD', warnings: [], requires_approval: true, is_partial: true,
})

describe('formatters', () => {
  it('formats money from decimal strings without float math', () => {
    expect(formatMoney('666.00')).toBe('$666.00')
    expect(formatMoney('1234567.5')).toBe('$1,234,567.50')
    expect(formatMoney('0.1')).toBe('$0.10')
    expect(formatMoney(null)).toBe('—')
    expect(formatMoneyNegative('80.00')).toBe('−$80.00')
    expect(formatMoney('12.00', 'EUR')).toBe('€12.00')
  })
  it('formats percent, dates, durations and ids', () => {
    expect(formatPercent('10.00')).toBe('10%')
    expect(formatPercent('12.50')).toBe('12.5%')
    expect(formatDate('2026-11-27')).toBe('Fri, Nov 27, 2026')
    expect(formatDate(null)).toBeNull()
    expect(formatDuration(0.4)).toBe('<1 ms')
    expect(formatDuration(14)).toBe('14 ms')
    expect(formatDuration(1260)).toBe('1.26 s')
    expect(formatOrderId(1)).toBe('ORD-0001')
    expect(formatProposalId('7f3a91c2-aa')).toBe('PRP-7F3A')
    expect(shortFingerprint('9c41aaaaaaaae2b7')).toBe('9c41…e2b7')
    expect(pluralUnit('box')).toBe('boxes')
  })
})

describe('examples', () => {
  it('has the 8 original messages plus the customer-memory ones, all within the limit', () => {
    expect(EXAMPLES).toHaveLength(10)
    expect(EXAMPLES.find((e) => e.id === 'repeat')!.message).toContain('lo de siempre')
    expect(EXAMPLES.map((e) => e.label)).toContain('ES · Insufficient stock (Ethiopia)')
    expect(EXAMPLES.find((e) => e.id === 'ethiopia')!.message).toContain('5 de Etiopía')
    expect(EXAMPLES.find((e) => e.id === 'injection')!.message).toContain('without approval')
    for (const e of EXAMPLES) expect(e.message.length).toBeLessThan(MAX_MESSAGE_CHARS)
  })
})

describe('status -> panel mapping', () => {
  it('maps every status', () => {
    const base = { busy: null, error: null }
    expect(panelFor({ response: null, ...base })).toBe('empty')
    expect(panelFor({ response: null, busy: 'run', error: null })).toBe('processing')
    expect(panelFor({ response: null, busy: null, error: new ApiFailure(0, 'NETWORK_ERROR', 'x', null, null) })).toBe('error')
    expect(panelFor({ response: resp('NEEDS_CLARIFICATION'), ...base })).toBe('clarification')
    expect(panelFor({ response: resp('AWAITING_APPROVAL'), ...base })).toBe('proposal')
    expect(panelFor({ response: resp('COMPLETED'), ...base })).toBe('completed')
    expect(panelFor({ response: resp('REJECTED'), ...base })).toBe('rejected')
    expect(panelFor({ response: resp('FAILED'), ...base })).toBe('failed')
    expect(panelFor({ response: resp('AWAITING_APPROVAL'), busy: 'clarify', error: null })).toBe('processing')
    expect(panelFor({ response: resp('AWAITING_APPROVAL'), busy: 'decision', error: null })).toBe('proposal')
  })
  it('shows Approve/Reject only for AWAITING_APPROVAL with a proposal', () => {
    expect(canDecide(resp('AWAITING_APPROVAL', { proposal: proposal(1, 3) }))).toBe(true)
    expect(canDecide(resp('AWAITING_APPROVAL'))).toBe(false)
    for (const s of ['NEEDS_CLARIFICATION', 'COMPLETED', 'REJECTED', 'FAILED'] as const) expect(canDecide(resp(s, { proposal: proposal(1, 3) }))).toBe(false)
  })
  it('detects customer-only clarification', () => {
    expect(isCustomerOnlyClarification(resp('NEEDS_CLARIFICATION', { validation_issues: [{ code: 'UNKNOWN_CUSTOMER', message: '', candidates: [] }] }))).toBe(true)
    expect(isCustomerOnlyClarification(resp('NEEDS_CLARIFICATION', { validation_issues: [{ code: 'UNKNOWN_CUSTOMER', message: '', candidates: [] }, { code: 'MISSING_QUANTITY', message: '', candidates: [] }] }))).toBe(false)
  })
})

describe('stale proposal diff', () => {
  it('flags a newer version of the same execution and lists the changes', () => {
    const v1 = proposal(1, 3)
    const v2 = proposal(2, 2)
    expect(isStale(v1, v2)).toBe(true)
    expect(isStale(v2, v1)).toBe(false)
    expect(isStale(null, v2)).toBe(false)
    const d = diffProposals(v1, v2)
    expect(d.stockChanges).toEqual(['Ethiopia Coffee went from 3 to 2 available'])
    expect(d.rows.find((r) => r.label === 'Payable total')).toMatchObject({ before: '$666.00', after: '$639.00' })
    expect(d.rows.find((r) => r.label === 'Ethiopia fulfillable / shortage')).toMatchObject({ before: '3 / 2', after: '2 / 3' })
  })
  it('extracts the current proposal from 409 details', () => {
    const p = proposal(2, 2)
    expect(proposalFromDetails({ proposal: p })).toBe(p)
    expect(proposalFromDetails({ current_proposal: p })).toBe(p)
    expect(proposalFromDetails({ other: 1 })).toBeNull()
    expect(proposalFromDetails(null)).toBeNull()
  })
})
