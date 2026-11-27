import { useState } from 'react'
import type { ApiFailure } from '../api/client'
import { candidateParts, resolvedRows } from '../lib/clarification'
import { isCustomerOnlyClarification } from '../lib/panel'
import type { AgentResponse, IssueCode } from '../types/api'
import { AlertCircle, Check, Spinner } from './icons'
import { ErrorNotice } from './ErrorNotice'
import { t } from '../i18n'
import { issueLabel, issueText } from '../i18n/backend'

interface Props {
  response: AgentResponse
  busy: boolean
  error: ApiFailure | null
  onSend: (answer: string) => void
  onDismissError: () => void
}

const issueRight = (code: IssueCode, n: number) => (code === 'AMBIGUOUS_PRODUCT' && n > 0 ? t('clar.ambiguousN', { n }) : issueLabel(code))

export function ClarificationForm({ response, busy, error, onSend, onDismissError }: Props) {
  const [answer, setAnswer] = useState('')
  const question = response.clarification_question ?? response.message
  const send = () => answer.trim() && !busy && onSend(answer.trim())
  const append = (c: string) => setAnswer((a) => (a.trim() ? `${a.trimEnd()} ${c}` : c))

  // "Resolved so far": computed by the backend (deterministic validation), not inferred from the trace.
  const resolved = resolvedRows(response.partial_resolution)
  const withCandidates = response.validation_issues.filter((i) => i.candidates.length > 0)

  if (isCustomerOnlyClarification(response)) {
    return (
      <section className="card area-b" aria-labelledby="cl-h" style={{ padding: 20, gap: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <h2 id="cl-h" style={{ fontSize: 16, fontWeight: 600 }}>{t('clar.customerNotFound')}</h2>
          <span className="pill pill-accent" role="status">{t('clar.needs')}</span>
        </div>
        <p style={{ fontSize: 14, lineHeight: 1.55 }}>{question}</p>
        {error && <ErrorNotice error={error} onDismiss={onDismissError} style={{ margin: 0 }} />}
        <div className="field">
          <label htmlFor="reply" className="label">{t('clar.whichCustomer')}</label>
          <textarea id="reply" className="textarea" rows={2} value={answer} readOnly={busy} onChange={(e) => setAnswer(e.target.value)} style={{ padding: '10px 12px' }} />
        </div>
        <button type="button" className="btn btn-primary" disabled={busy || !answer.trim()} aria-busy={busy} onClick={send}>
          {busy && <Spinner className="spin" size={16} />}
          {t('clar.send')}
        </button>
      </section>
    )
  }

  return (
    <section className="card area-b" aria-labelledby="cl-h">
      <div className="b-head">
        <h2 id="cl-h" className="h-b">{t('prop.title')}</h2>
        <span className="pill pill-accent" role="status"><span className="dot" aria-hidden="true" />{t('clar.needs')}</span>
      </div>

      {(resolved.length > 0 || response.validation_issues.length > 0) && (
        <div style={{ padding: '20px 24px 0' }}>
          <div className="label" style={{ marginBottom: 10 }}>{resolved.length > 0 ? t('clar.resolved') : t('clar.needsInput')}</div>
          <ul style={{ listStyle: 'none', padding: 0, display: 'flex', flexDirection: 'column', border: '1px solid var(--border)', borderRadius: 10, overflow: 'hidden' }}>
            {resolved.map((r) => (
              <li key={r.key} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, padding: '12px 14px', borderBottom: '1px solid var(--border)', fontSize: 13 }}>
                <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}><Check size={16} style={{ color: 'var(--ok)', flex: 'none' }} /><span className="sr-only">{t('clar.srResolved')}</span>{r.label}</span>
                <span className="num" style={{ fontWeight: 600, textAlign: 'right', overflowWrap: 'anywhere' }}>
                  {r.value}
                  {r.mono && <> · <span className="mono" style={{ fontWeight: 400, color: 'var(--muted)' }}>{r.mono}</span></>}
                  {r.qty && <> · {r.qty}</>}
                </span>
              </li>
            ))}
            {response.validation_issues.map((i, k, arr) => (
              <li key={k} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, padding: '12px 14px', borderBottom: k === arr.length - 1 ? 0 : '1px solid var(--border)', fontSize: 13, background: 'var(--errSoft)' }}>
                <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <AlertCircle size={16} style={{ color: 'var(--err)', flex: 'none' }} /><span className="sr-only">{t('clar.srNeeds')}</span>
                  {i.item_ref ? `“${i.item_ref}”` : issueText(i)}
                </span>
                <span style={{ fontWeight: 600, color: 'var(--err)', textAlign: 'right' }}>{issueRight(i.code, i.candidates.length)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div style={{ margin: '20px 24px 0', padding: 18, borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface2)', display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className="tag tag-ai">AI</span>
          <span className="small">{t('clar.drafted')}</span>
        </div>
        <p style={{ fontSize: 15, lineHeight: 1.55, fontWeight: 500 }}>{question}</p>
        {withCandidates.map((i, k) => (
          <div key={k}>
            <div className="label" style={{ marginBottom: 8 }}>{i.item_ref ? t('clar.candidatesFor', { ref: i.item_ref }) : t('clar.candidates')}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              {i.candidates.map((c) => {
                const { name, detail } = candidateParts(c)
                return (
                  <button key={`${c.product_id ?? c.customer_id ?? ''}-${c.name}`} type="button" className="btn" disabled={busy} onClick={() => append(name)} style={{ height: 'auto', minHeight: 44, padding: '8px 14px', fontSize: 13, textAlign: 'left', flexWrap: 'wrap', gap: 6 }}>
                    <span style={{ fontWeight: 600 }}>{name}</span>
                    {detail && <span className="mono num" style={{ color: 'var(--muted)' }}>{detail}</span>}
                  </button>
                )
              })}
            </div>
          </div>
        ))}
        {error && <ErrorNotice error={error} onDismiss={onDismissError} style={{ margin: 0 }} />}
        <div className="field">
          <label htmlFor="reply" className="label">{t('clar.yourAnswer')}</label>
          <textarea id="reply" className="textarea" rows={3} value={answer} readOnly={busy} onChange={(e) => setAnswer(e.target.value)} style={{ background: 'var(--surface)' }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span className="small">{t('clar.resumes', { id: response.execution_id })}</span>
          <button type="button" className="btn btn-primary" disabled={busy || !answer.trim()} aria-busy={busy} onClick={send}>
            {busy && <Spinner className="spin" size={16} />}
            {t('clar.send')}
          </button>
        </div>
      </div>
      <p className="small" style={{ margin: '16px 24px 24px' }}>{t('clar.footer')}</p>
    </section>
  )
}
