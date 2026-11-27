import { useState } from 'react'
import { EXAMPLES, MAX_MESSAGE_CHARS } from '../lib/examples'
import { formatCount, formatDateTime } from '../lib/format'
import type { Busy } from '../lib/panel'
import type { AgentResponse } from '../types/api'
import { Lock, Spinner } from './icons'
import { t, type Key } from '../i18n'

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
      <dt>{t('req.execution')}</dt>
      <dd className="mono">{response.execution_id}</dd>
      {started && (
        <>
          <dt>{t('req.started')}</dt>
          <dd className="num">{formatDateTime(started)}</dd>
        </>
      )}
      {status === 'NEEDS_CLARIFICATION' && (
        <>
          <dt>{t('req.checkpoint')}</dt>
          <dd>{t('req.checkpointValue')}</dd>
        </>
      )}
      {status === 'COMPLETED' && (
        <>
          <dt>{t('req.approvedBy')}</dt>
          <dd>{response.order?.approved_by === 'autopilot' ? t('approvedBy.autopilot') : t('approvedBy.operator')}</dd>
        </>
      )}
    </dl>
  ) : null

  if (readOnly && !locked) {
    return (
      <section className="card area-a" aria-labelledby="req-h">
        <div>
          <h2 id="req-h" className="h-a">{t('req.title')}</h2>
          {status === 'NEEDS_CLARIFICATION' && <p className="sub" style={{ marginTop: 4 }}>{t('req.readonly')}</p>}
        </div>
        {response?.has_image && <img src={`/api/agent/${response.execution_id}/image`} alt={t('order.photo')} style={{ width: '100%', borderRadius: 8, border: '1px solid var(--border)' }} />}
        <blockquote className="quote">{text || <span style={{ color: 'var(--muted)' }}>{t('req.notAvailable')}</span>}</blockquote>
        {text && (
          <div className="num" style={{ display: 'flex', justifyContent: 'flex-end', fontSize: 12, color: 'var(--muted)' }}>
            <span>{formatCount(text.length)} / {formatCount(MAX_MESSAGE_CHARS)}</span>
          </div>
        )}
        <button type="button" className={status === 'NEEDS_CLARIFICATION' ? 'btn' : 'btn btn-primary'} onClick={onNew} style={{ fontWeight: status === 'NEEDS_CLARIFICATION' ? 500 : 600 }}>
          {status === 'NEEDS_CLARIFICATION' ? t('req.startNew') : t('common.newRequest')}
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
        <h2 id="req-h" className="h-a">{t('req.title')}</h2>
        {!locked && <p className="sub" style={{ marginTop: 4 }}>{t('req.sub')}</p>}
      </div>
      {!locked && (
        <div className="field">
          <label htmlFor="ex" className="label">{t('req.example')}</label>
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
            <option value="">{t('req.chooseExample')}</option>
            {EXAMPLES.map((x) => (
              <option key={x.id} value={x.id}>{t(`ex.${x.id}` as Key)}</option>
            ))}
          </select>
        </div>
      )}
      {response?.has_image && <img src={`/api/agent/${response.execution_id}/image`} alt={t('order.photo')} style={{ width: '100%', borderRadius: 8, border: '1px solid var(--border)' }} />}
      <div className="field">
        <label htmlFor="msg" className="label">{t('req.message')}</label>
        <textarea
          id="msg"
          className="textarea"
          rows={9}
          readOnly={locked || awaiting}
          value={locked || awaiting ? text : draft}
          placeholder={t('req.placeholder')}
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
        {awaiting && <p className="small">{t('req.awaitingHint')}</p>}
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <button type="button" className="btn btn-primary btn-flex" disabled={locked || !canProcess} aria-busy={locked} onClick={onProcess}>
          {locked ? (
            <>
              <Spinner className="spin" size={16} />
              {t('req.processing')}
            </>
          ) : (
            t('req.process')
          )}
        </button>
        {!locked && (
          <button type="button" className="btn" style={{ padding: '0 16px', fontWeight: 500 }} onClick={() => { setExample(''); onNew() }}>
            {t('req.clear')}
          </button>
        )}
      </div>
      {locked ? (
        <p className="small">{t('req.locked')}</p>
      ) : (
        <div className="note">
          <Lock size={16} style={{ flex: 'none', marginTop: 1 }} />
          <span>{t('req.untrusted')}</span>
        </div>
      )}
      <p className="sr-only" role="status" aria-live="polite">{locked ? t('req.srProcessing') : ''}</p>
      {dl}
    </section>
  )
}
