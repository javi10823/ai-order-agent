import { shortFingerprint } from '../lib/format'
import type { DecisionKind, OrderProposal } from '../types/api'
import { Spinner } from './icons'

interface Props {
  proposal: OrderProposal
  busy: boolean
  stale?: boolean
  onDecide: (d: DecisionKind) => void
}

/** Rendered only while status is AWAITING_APPROVAL (the parent decides). */
export function ApprovalBar({ proposal: p, busy, stale, onDecide }: Props) {
  const label = stale ? `Approve v${p.version}` : p.is_partial ? 'Approve partial order' : 'Approve order'
  return (
    <div className="approval">
      <div className="small">
        You are approving <span className="mono" style={{ color: 'var(--text)' }}>v{p.version}</span> · fingerprint{' '}
        <span className="mono" style={{ color: 'var(--text)' }}>{shortFingerprint(p.fingerprint)}</span>
      </div>
      <div style={{ display: 'flex', gap: 10 }}>
        <button type="button" className="btn btn-danger" disabled={busy} onClick={() => onDecide('REJECT')}>Reject order</button>
        <button type="button" className="btn btn-primary" disabled={busy} aria-busy={busy} onClick={() => onDecide('APPROVE')}>
          {busy && <Spinner className="spin" size={16} />}
          {label}
        </button>
      </div>
      <p className="sr-only" role="status" aria-live="polite">{busy ? 'Sending decision' : ''}</p>
    </div>
  )
}
