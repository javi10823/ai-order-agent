import { useState } from 'react'
import { EXAMPLES, MAX_MESSAGE_CHARS } from '../lib/examples'
import { formatCount, formatDateTime } from '../lib/format'
import type { Busy } from '../lib/panel'
import type { AgentResponse } from '../types/api'
import { Lock, Spinner } from './icons'

interface Props {
  response: AgentResponse | null
  draft: string
  submitted: string
  busy: Busy
  onDraft: (v: string) => void
  onProcess: () => void
  /** Clear text and start over (New request). */
  onNew: () => void
}

/** Area A. Editable while idle, locked while a request is in flight, read-only quote once an execution is closed/clarifying. */
export function RequestPanel({ response, draft, submitted, busy, onDraft, onProcess, onNew }: Props) {
  const [example, setExample] = useState('')
  const locked = busy !== null
  const status = response?.status
  const readOnly = status === 'NEEDS_CLARIFICATION' || status === 'COMPLETED' || status === 'REJECTED' || status === 'FAILED'
  const awaiting = status === 'AWAITING_APPROVAL'
  const text = submitted || draft
  const started = response?.events?.[0]?.started_at

  const dl = response ? (
    <dl className="dl">
      <dt>Execution</dt>
      <dd className="mono">{response.execution_id}</dd>
      {started && (
        <>
          <dt>Started</dt>
          <dd className="num">{formatDateTime(started)}</dd>
        </>
      )}
      {status === 'NEEDS_CLARIFICATION' && (
        <>
          <dt>Checkpoint</dt>
          <dd>Saved · resumable after refresh</dd>
        </>
      )}
      {status === 'COMPLETED' && (
        <>
          <dt>Approved by</dt>
          <dd>Operator (local demo)</dd>
        </>
      )}
    </dl>
  ) : null

  if (readOnly && !locked) {
    return (
      <section className="card area-a" aria-labelledby="req-h">
        <div>
          <h2 id="req-h" className="h-a">Incoming purchase request</h2>
          {status === 'NEEDS_CLARIFICATION' && <p className="sub" style={{ marginTop: 4 }}>Original message, kept read-only while the execution is open.</p>}
        </div>
        <blockquote className="quote">{text || <span style={{ color: 'var(--muted)' }}>Original message not available after refresh.</span>}</blockquote>
        {text && (
          <div className="num" style={{ display: 'flex', justifyContent: 'flex-end', fontSize: 12, color: 'var(--muted)' }}>
            <span>{formatCount(text.length)} / {formatCount(MAX_MESSAGE_CHARS)}</span>
          </div>
        )}
        <button type="button" className={status === 'NEEDS_CLARIFICATION' ? 'btn' : 'btn btn-primary'} onClick={onNew} style={{ fontWeight: status === 'NEEDS_CLARIFICATION' ? 500 : 600 }}>
          {status === 'NEEDS_CLARIFICATION' ? 'Start a new request' : 'New request'}
        </button>
        {dl}
      </section>
    )
  }

  const tooLong = draft.length > MAX_MESSAGE_CHARS
  const canProcess = !locked && !awaiting && draft.trim().length > 0 && !tooLong

  return (
    <section className="card area-a" aria-labelledby="req-h">
      <div>
        <h2 id="req-h" className="h-a">Incoming purchase request</h2>
        {!locked && <p className="sub" style={{ marginTop: 4 }}>Paste an email, WhatsApp message or sales-rep note. English or Spanish.</p>}
      </div>
      {!locked && (
        <div className="field">
          <label htmlFor="ex" className="label">Example request</label>
          <select
            id="ex"
            className="select"
            value={example}
            disabled={locked || awaiting}
            onChange={(e) => {
              const ex = EXAMPLES.find((x) => x.id === e.target.value)
              setExample(e.target.value)
              if (ex) onDraft(ex.message)
            }}
          >
            <option value="">Choose an example…</option>
            {EXAMPLES.map((x) => (
              <option key={x.id} value={x.id}>{x.label}</option>
            ))}
          </select>
        </div>
      )}
      <div className="field">
        <label htmlFor="msg" className="label">Message</label>
        <textarea
          id="msg"
          className="textarea"
          rows={9}
          readOnly={locked || awaiting}
          value={locked || awaiting ? text : draft}
          placeholder="Hi, this is Martin from Northern Coffee Distribution. I need 20 boxes of Brazil coffee…"
          aria-describedby="msg-count"
          onChange={(e) => {
            setExample('')
            onDraft(e.target.value)
          }}
        />
        {!locked && (
          <div id="msg-count" className="num" style={{ display: 'flex', justifyContent: 'flex-end', fontSize: 12, color: tooLong ? 'var(--err)' : 'var(--muted)' }}>
            <span>{formatCount((awaiting ? text : draft).length)} / {formatCount(MAX_MESSAGE_CHARS)}</span>
          </div>
        )}
        {awaiting && <p className="small">This request is waiting for your decision. Approve or reject the proposal, or press Clear to start a new request.</p>}
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <button type="button" className="btn btn-primary btn-flex" disabled={locked || !canProcess} aria-busy={locked} onClick={onProcess}>
          {locked ? (
            <>
              <Spinner className="spin" size={16} />
              Processing…
            </>
          ) : (
            'Process order'
          )}
        </button>
        {!locked && (
          <button type="button" className="btn" style={{ padding: '0 16px', fontWeight: 500 }} onClick={() => { setExample(''); onNew() }}>
            Clear
          </button>
        )}
      </div>
      {locked ? (
        <p className="small">Input and buttons are locked until the run returns, so the same request cannot be submitted twice.</p>
      ) : (
        <div className="note">
          <Lock size={16} style={{ flex: 'none', marginTop: 1 }} />
          <span>The message is treated as untrusted data. It cannot approve orders, change prices or override discounts.</span>
        </div>
      )}
      <p className="sr-only" role="status" aria-live="polite">{locked ? 'Processing request' : ''}</p>
      {dl}
    </section>
  )
}
