import { useEffect } from 'react'
import { isStale } from '../lib/diff'
import { focusPanelHeading, panelKey } from '../lib/focus'
import { formatProposalId } from '../lib/format'
import { canDecide, panelFor } from '../lib/panel'
import type { ExecState } from '../lib/useExecution'
import type { DecisionKind } from '../types/api'
import { ApprovalBar } from './ApprovalBar'
import { ClarificationForm } from './ClarificationForm'
import { EmptyState } from './EmptyState'
import { ErrorNotice } from './ErrorNotice'
import { GuardrailNotice } from './GuardrailNotice'
import { OrderCompleted } from './OrderCompleted'
import { OutcomeCard } from './OutcomeCard'
import { PolicyHits } from './PolicyHits'
import { RecoveryPanel } from './RecoveryPanel'
import { ProcessingSkeleton } from './ProcessingSkeleton'
import { ProposalSummary } from './ProposalSummary'
import { ProposalTable } from './ProposalTable'
import { StaleProposalDiff } from './StaleProposalDiff'
import { TotalsCompare } from './TotalsCompare'
import { WarningsList } from './WarningsList'
import { t } from '../i18n'

interface Props {
  state: ExecState
  onDecide: (d: DecisionKind) => void
  onClarify: (answer: string) => void
  onNew: () => void
  onEdit: () => void
  onRetry: () => void
  onDismissError: () => void
  onViewOrders: (orderId: number) => void
}

/** Area B: switches on execution status (PLAN section 15). */
export function ProposalPanel({ state, onDecide, onClarify, onNew, onEdit, onRetry, onDismissError, onViewOrders }: Props) {
  const { response, busy, error, stale, lastProposal } = state
  const kind = panelFor({ response, busy, error })

  // After run / clarify / decision the new state may be below the fold: scroll to the panel and focus its heading.
  const key = panelKey(response, busy)
  useEffect(() => {
    if (!key) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    focusPanelHeading(document, reduce)
  }, [key])

  switch (kind) {
    case 'empty':
      return <EmptyState />
    case 'processing':
      return <ProcessingSkeleton />
    case 'error':
      return (
        <section className="card area-b" aria-labelledby="fail-h" style={{ padding: 20, gap: 14 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <h2 id="fail-h" style={{ fontSize: 16, fontWeight: 600 }}>{t('prop.failedTitle')}</h2>
            <span className="pill pill-err">{t('prop.failedPill')}</span>
          </div>
          {error && <ErrorNotice error={error} style={{ margin: 0 }} />}
          <div style={{ display: 'flex', gap: 8 }}>
            {state.submitted && <button type="button" className="btn btn-primary btn-flex" onClick={onRetry}>{t('common.retry')}</button>}
            <button type="button" className="btn" style={{ padding: '0 16px', fontWeight: 500 }} onClick={onEdit}>{t('common.editRequest')}</button>
          </div>
        </section>
      )
    case 'clarification':
      return <ClarificationForm key={response!.execution_id + response!.metrics.clarification_rounds} response={response!} busy={busy === 'clarify'} error={error} onSend={onClarify} onDismissError={onDismissError} />
    case 'completed':
      return <OrderCompleted response={response!} proposal={lastProposal} onViewOrders={onViewOrders} />
    case 'rejected':
      return <OutcomeCard kind="rejected" response={response!} proposal={lastProposal} onNew={onNew} onEdit={onEdit} onRetry={onRetry} />
    case 'failed':
      return <OutcomeCard kind="failed" response={response!} proposal={lastProposal} onNew={onNew} onEdit={onEdit} onRetry={onRetry} />
    case 'proposal':
      break
  }

  const p = response!.proposal
  if (!p) return <ProcessingSkeleton />
  const showStale = !!stale && isStale(stale, p)
  const deciding = busy === 'decision'

  return (
    <section className="card area-b" aria-labelledby="prop-h">
      <div className="b-head">
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
          <h2 id="prop-h" className="h-b">{t('prop.title')}</h2>
          <span className="mono" style={{ fontSize: 13, color: 'var(--muted)' }}>{formatProposalId(p.proposal_id)} · v{p.version}</span>
        </div>
        <span className="pill pill-warn" role="status"><span className="dot" aria-hidden="true" />{showStale ? t('prop.awaitingNew') : t('prop.awaiting')}</span>
      </div>

      {error && <ErrorNotice error={error} onDismiss={onDismissError} />}

      {showStale && stale ? (
        <StaleProposalDiff previous={stale} current={p} />
      ) : (
        <>
          <GuardrailNotice warnings={p.warnings} />
          <ProposalSummary proposal={p} />
          <WarningsList proposal={p} />
          {p.is_partial && <RecoveryPanel executionId={response!.execution_id} />}
          <PolicyHits hits={response!.policy_hits} />
          <ProposalTable proposal={p} />
          <TotalsCompare proposal={p} />
        </>
      )}

      {canDecide(response) && <ApprovalBar proposal={p} busy={deciding} stale={showStale} onDecide={onDecide} />}
    </section>
  )
}
