import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { PolicyHits } from '../components/PolicyHits'
import type { PolicyHit } from '../types/api'
import { policyStatusView } from './policies'

const hit = (over: Partial<PolicyHit>): PolicyHit => ({ code: 'DEL-02', title: 'Friday delivery cut-off', snippet: 'Friday deliveries require approval before Wednesday 18:00.', distance: 0.3, status: 'on_time', ...over })

describe('policy status pills', () => {
  it('maps each status to the design pill', () => {
    expect(policyStatusView('on_time')).toEqual({ label: 'On time', pill: 'pill pill-ok' })
    expect(policyStatusView('late')).toEqual({ label: 'Late', pill: 'pill pill-err' })
    expect(policyStatusView('applies')).toEqual({ label: 'Applies', pill: 'pill pill-warn' })
    expect(policyStatusView('info')).toEqual({ label: 'Info', pill: 'pill pill-neutral' })
    expect(policyStatusView(undefined).label).toBe('Info')
  })
})

describe('PolicyHits', () => {
  it('renders nothing without hits', () => {
    expect(renderToStaticMarkup(createElement(PolicyHits, { hits: [] }))).toBe('')
    expect(renderToStaticMarkup(createElement(PolicyHits, { hits: undefined }))).toBe('')
  })
  it('renders the design block: title, informational subtitle, code · title, pill and snippet', () => {
    const html = renderToStaticMarkup(
      createElement(PolicyHits, { hits: [hit({}), hit({ code: 'SHP-01', title: 'Partial shipments', snippet: 'Shortages are recorded on the order.', status: 'applies' }), hit({ code: 'PAY-01', title: 'Payment terms', status: 'info' })] }),
    )
    expect(html).toContain('Relevant commercial policies')
    expect(html).toContain('Retrieved by semantic search · informational only, never changes price, stock or discount')
    expect(html).toContain('DEL-02 · Friday delivery cut-off')
    expect(html).toContain('pill pill-ok')
    expect(html).toContain('On time')
    expect(html).toContain('pill pill-warn')
    expect(html).toContain('Applies')
    expect(html).toContain('pill pill-neutral')
    expect(html).toContain('Shortages are recorded on the order.')
  })
  it('shows Late with the error pill', () => {
    const html = renderToStaticMarkup(createElement(PolicyHits, { hits: [hit({ status: 'late' })] }))
    expect(html).toContain('pill pill-err')
    expect(html).toContain('Late')
  })
})
