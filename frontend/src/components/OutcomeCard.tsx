import type { AgentResponse, OrderProposal } from '../types/api'
import { formatProposalId } from '../lib/format'
import { t } from '../i18n'
import { errorMessage } from '../i18n/backend'
import { RecoveryPanel } from './RecoveryPanel'

interface Props {
  kind: 'rejected' | 'failed'
  response: AgentResponse
  proposal: OrderProposal | null
  onNew: () => void
  onEdit: () => void
  onRetry: () => void
}

const NO_RETRY = new Set(['NOTHING_FULFILLABLE', 'LLM_NOT_CONFIGURED'])
const TITLE: Record<string, () => string> = {
  NOTHING_FULFILLABLE: () => t('prop.nothingFulfillable'),
  LLM_NOT_CONFIGURED: () => t('prop.llmNotConfigured'),
}

export function OutcomeCard({ kind, response, proposal, onNew, onEdit, onRetry }: Props) {
  if (kind === 'rejected') {
    return (
      <section className="card area-b" aria-labelledby="rej-h" style={{ padding: 20, gap: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <h2 id="rej-h" style={{ fontSize: 16, fontWeight: 600 }}>{t('rej.title')}</h2>
          <span className="pill pill-neutral" role="status">{t('rej.pill')}</span>
        </div>
        <p style={{ fontSize: 14, lineHeight: 1.55 }}>
          {proposal ? (
            t('rej.proposal', { id: `${formatProposalId(proposal.proposal_id)}`, v: proposal.version, name: proposal.customer_name })
          ) : (
            t('rej.generic')
          )}
        </p>
        <ul style={{ paddingLeft: 18, fontSize: 13, color: 'var(--muted)', lineHeight: 1.7 }}>
          <li>{t('rej.b1')}</li>
          <li>{t('rej.b2')}</li>
          <li>{t('rej.b3')}</li>
        </ul>
        <button type="button" className="btn btn-primary" onClick={onNew}>{t('common.newRequest')}</button>
      </section>
    )
  }
  const err = response.error
  const code = err?.code ?? 'FAILED'
  return (
    <section className="card area-b" aria-labelledby="fail-h" style={{ padding: 20, gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <h2 id="fail-h" style={{ fontSize: 16, fontWeight: 600 }}>{TITLE[code]?.() ?? t('prop.failedTitle')}</h2>
        <span className="pill pill-err" role="status">{t('prop.failedPill')}</span>
      </div>
      <div role="alert" style={{ padding: 12, borderRadius: 8, background: 'var(--errSoft)', fontSize: 13, lineHeight: 1.5 }}>{errorMessage(err?.code, err?.message ?? response.message)}</div>
      <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '6px 12px', fontSize: 12 }}>
        <dt style={{ color: 'var(--muted)' }}>{t('prop.errorCode')}</dt><dd className="mono" style={{ textAlign: 'right' }}>{code}</dd>
        <dt style={{ color: 'var(--muted)' }}>{t('req.execution')}</dt><dd className="mono" style={{ textAlign: 'right', overflowWrap: 'anywhere' }}>{response.execution_id}</dd>
        <dt style={{ color: 'var(--muted)' }}>{t('prop.sideEffects')}</dt><dd style={{ textAlign: 'right' }}>{t('prop.sideEffectsNone')}</dd>
      </dl>
      {code === 'NOTHING_FULFILLABLE' && proposal && <div style={{ margin: '0 -24px' }}><RecoveryPanel executionId={response.execution_id} /></div>}
      <div style={{ display: 'flex', gap: 8 }}>
        {!NO_RETRY.has(code) && <button type="button" className="btn btn-primary btn-flex" onClick={onRetry}>{t('common.retry')}</button>}
        <button type="button" className={NO_RETRY.has(code) ? 'btn btn-primary btn-flex' : 'btn'} style={{ padding: '0 16px', fontWeight: 500 }} onClick={onEdit}>{t('common.editRequest')}</button>
        <button type="button" className="btn" style={{ padding: '0 16px', fontWeight: 500 }} onClick={onNew}>{t('common.newRequest')}</button>
      </div>
    </section>
  )
}
