import type { AgentResponse, OrderProposal } from '../types/api'
import { formatProposalId } from '../lib/format'

interface Props {
  kind: 'rejected' | 'failed'
  response: AgentResponse
  proposal: OrderProposal | null
  onNew: () => void
  onEdit: () => void
  onRetry: () => void
}

const NO_RETRY = new Set(['NOTHING_FULFILLABLE', 'LLM_NOT_CONFIGURED'])
const TITLE: Record<string, string> = {
  NOTHING_FULFILLABLE: 'Nothing can be fulfilled',
  LLM_NOT_CONFIGURED: 'Language model not configured',
}

export function OutcomeCard({ kind, response, proposal, onNew, onEdit, onRetry }: Props) {
  if (kind === 'rejected') {
    return (
      <section className="card area-b" aria-labelledby="rej-h" style={{ padding: 20, gap: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <h2 id="rej-h" style={{ fontSize: 16, fontWeight: 600 }}>Order rejected</h2>
          <span className="pill pill-neutral" role="status">Rejected</span>
        </div>
        <p style={{ fontSize: 14, lineHeight: 1.55 }}>
          {proposal ? (
            <>Proposal <span className="mono">{formatProposalId(proposal.proposal_id)} · v{proposal.version}</span> for {proposal.customer_name} was rejected.</>
          ) : (
            'The proposal was rejected.'
          )}
        </p>
        <ul style={{ paddingLeft: 18, fontSize: 13, color: 'var(--muted)', lineHeight: 1.7 }}>
          <li>No order was created.</li>
          <li>Inventory was not modified.</li>
          <li>The execution is closed; a new request starts a new execution.</li>
        </ul>
        <button type="button" className="btn btn-primary" onClick={onNew}>New request</button>
      </section>
    )
  }
  const err = response.error
  const code = err?.code ?? 'FAILED'
  return (
    <section className="card area-b" aria-labelledby="fail-h" style={{ padding: 20, gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <h2 id="fail-h" style={{ fontSize: 16, fontWeight: 600 }}>{TITLE[code] ?? 'Could not process the request'}</h2>
        <span className="pill pill-err" role="status">Failed</span>
      </div>
      <div role="alert" style={{ padding: 12, borderRadius: 8, background: 'var(--errSoft)', fontSize: 13, lineHeight: 1.5 }}>{err?.message ?? response.message}</div>
      <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '6px 12px', fontSize: 12 }}>
        <dt style={{ color: 'var(--muted)' }}>Error code</dt><dd className="mono" style={{ textAlign: 'right' }}>{code}</dd>
        <dt style={{ color: 'var(--muted)' }}>Execution</dt><dd className="mono" style={{ textAlign: 'right', overflowWrap: 'anywhere' }}>{response.execution_id}</dd>
        <dt style={{ color: 'var(--muted)' }}>Side effects</dt><dd style={{ textAlign: 'right' }}>None · nothing was written</dd>
      </dl>
      <div style={{ display: 'flex', gap: 8 }}>
        {!NO_RETRY.has(code) && <button type="button" className="btn btn-primary btn-flex" onClick={onRetry}>Retry</button>}
        <button type="button" className={NO_RETRY.has(code) ? 'btn btn-primary btn-flex' : 'btn'} style={{ padding: '0 16px', fontWeight: 500 }} onClick={onEdit}>Edit request</button>
        <button type="button" className="btn" style={{ padding: '0 16px', fontWeight: 500 }} onClick={onNew}>New request</button>
      </div>
    </section>
  )
}
