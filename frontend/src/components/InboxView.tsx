import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiFailure, api } from '../api/client'
import { t, type Key } from '../i18n'
import { formatMoney } from '../lib/format'
import type { InboxItem, InboxState, InboxView as View } from '../types/api'
import { ErrorNotice } from './ErrorNotice'

const STATE_PILL: Record<InboxState, string> = {
  QUEUED: 'pill-neutral',
  PROCESSING: 'pill-accent',
  AUTO_APPROVED: 'pill-ok',
  NEEDS_REVIEW: 'pill-warn',
  NEEDS_CLARIFICATION: 'pill-accent',
  FAILED: 'pill-err',
  COMPLETED: 'pill-ok',
  REJECTED: 'pill-neutral',
  ERROR: 'pill-err',
}

const tr = (prefix: string, key: string, fallback: string) => {
  const k = `${prefix}.${key}` as Key
  return t(k) === k ? fallback : t(k)
}

function Stat({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="stat" style={{ padding: '14px 16px', borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface2)' }}>
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>{label}</div>
      <div className="num" style={{ fontSize: 26, fontWeight: 700, letterSpacing: '-0.02em', color: tone }}>{value}</div>
      {note && <div style={{ fontSize: 11, color: 'var(--muted)' }}>{note}</div>}
    </div>
  )
}

export function InboxView({ onOpen }: { onOpen: (executionId: string) => void }) {
  const [view, setView] = useState<View | null>(null)
  const [error, setError] = useState<ApiFailure | null>(null)
  const [busy, setBusy] = useState<'demo' | 'clear' | 'upload' | null>(null)
  const file = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    try {
      setView(await api.inbox())
      setError(null)
    } catch (e) {
      setError(e instanceof ApiFailure ? e : new ApiFailure(0, 'UNEXPECTED_ERROR', String(e), null, null))
    }
  }, [])

  const processing = view?.stats.processing ?? 0
  useEffect(() => {
    void load()
  }, [load])
  useEffect(() => {
    const id = window.setInterval(() => void load(), processing > 0 ? 1200 : 5000)
    return () => window.clearInterval(id)
  }, [load, processing])

  const run = async (kind: 'demo' | 'clear' | 'upload', fn: () => Promise<unknown>) => {
    setBusy(kind)
    try {
      await fn()
      await load()
    } catch (e) {
      setError(e instanceof ApiFailure ? e : new ApiFailure(0, 'UNEXPECTED_ERROR', String(e), null, null))
    } finally {
      setBusy(null)
    }
  }

  const s = view?.stats
  const label = (i: InboxItem) => (i.attachment === 'image' ? `📷 ${t('inbox.photo')}` : i.preview || '—')

  return (
    <main className="main" style={{ gridTemplateColumns: '1fr' }}>
      <section className="card" aria-labelledby="inbox-h" style={{ padding: 24, gap: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
          <div style={{ maxWidth: 720 }}>
            <h1 id="inbox-h" className="h-b">{t('inbox.title')}</h1>
            <p className="sub" style={{ marginTop: 4 }}>{t('inbox.sub')}</p>
            {s && <p className="small" style={{ marginTop: 6, color: s.autopilot_enabled ? 'var(--ok)' : 'var(--muted)' }}>{s.autopilot_enabled ? t('inbox.autopilotOn') : t('inbox.autopilotOff')}</p>}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => void run('demo', api.inboxDemo)}>{t('inbox.loadDemo')}</button>
            <button type="button" className="btn" disabled={busy !== null} onClick={() => file.current?.click()}>{busy === 'upload' ? t('inbox.uploading') : t('inbox.upload')}</button>
            <input
              ref={file}
              type="file"
              accept="image/*,audio/*"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0]
                e.target.value = ''
                if (f) void run('upload', () => api.inboxUpload(f, '+54 11 5555-0190'))
              }}
            />
            <button type="button" className="btn" disabled={busy !== null || !view?.items.length} onClick={() => void run('clear', api.inboxClear)}>{t('inbox.clear')}</button>
          </div>
        </div>

        {error && <ErrorNotice error={error} onDismiss={() => setError(null)} style={{ margin: 0 }} />}

        {s && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 12 }}>
            <Stat label={t('inbox.stat.total')} value={String(s.total)} note={s.processing ? t('inbox.stat.processing', { n: s.processing }) : undefined} />
            <Stat label={t('inbox.stat.auto')} value={String(s.auto_approved)} tone="var(--ok)" />
            <Stat label={t('inbox.stat.review')} value={String(s.needs_review)} tone={s.needs_review ? 'var(--warn)' : undefined} />
            <Stat label={t('inbox.stat.clarify')} value={String(s.needs_clarification)} />
            <Stat label={t('inbox.stat.failed')} value={String(s.failed)} tone={s.failed ? 'var(--err)' : undefined} />
            <Stat label={t('inbox.stat.rate')} value={`${s.auto_rate_percent}%`} tone="var(--accent)" />
            <Stat label={t('inbox.stat.saved')} value={t('inbox.minutes', { n: s.minutes_saved })} note={t('inbox.stat.savedNote', { n: s.assumed_minutes_per_order })} />
          </div>
        )}

        {view && view.items.length === 0 && <p className="sub">{t('inbox.empty')}</p>}

        {view && view.items.length > 0 && (
          <div className="tbl-wrap">
            <table className="tbl bordered cards" style={{ minWidth: 820 }}>
              <thead>
                <tr>
                  <th scope="col" style={{ textAlign: 'left' }}>{t('inbox.col.message')}</th>
                  <th scope="col" style={{ textAlign: 'left' }}>{t('inbox.col.order')}</th>
                  <th scope="col" style={{ textAlign: 'left' }}>{t('inbox.col.state')}</th>
                  <th scope="col" style={{ textAlign: 'left' }}>{t('inbox.col.why')}</th>
                  <th scope="col"><span className="sr-only">{t('inbox.open')}</span></th>
                </tr>
              </thead>
              <tbody>
                {view.items.map((i) => (
                  <tr key={i.id} className={i.risk >= 4 ? 'warn-row' : undefined}>
                    <td className="stack" data-label={t('inbox.col.message')} style={{ textAlign: 'left', maxWidth: 360 }}>
                      <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                        {tr('inbox.source', i.source, i.source)} · {i.sender}
                      </div>
                      <div style={{ overflowWrap: 'anywhere' }}>{label(i)}</div>
                    </td>
                    <td data-label={t('inbox.col.order')} style={{ textAlign: 'left' }}>
                      <div style={{ fontWeight: 600 }}>{i.customer_name ?? '—'}</div>
                      <div className="num" style={{ color: 'var(--muted)' }}>{i.total ? formatMoney(i.total, i.currency ?? 'USD') : '—'}</div>
                    </td>
                    <td data-label={t('inbox.col.state')} style={{ textAlign: 'left' }}>
                      <span className={`pill ${STATE_PILL[i.state]}`} style={{ padding: '4px 9px' }}>{t(`inbox.state.${i.state}` as Key)}</span>
                    </td>
                    <td className="stack" data-label={t('inbox.col.why')} style={{ textAlign: 'left' }}>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        {i.reasons.length === 0 ? <span style={{ color: 'var(--muted)' }}>—</span> : i.reasons.map((r) => (
                          <span key={r} className="chip" style={{ whiteSpace: 'normal' }}>{tr('inbox.reason', r, r)}</span>
                        ))}
                      </div>
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      {i.execution_id && (
                        <button type="button" className="btn" style={{ height: 44, padding: '0 14px', fontWeight: 500 }} onClick={() => onOpen(i.execution_id!)}>{t('inbox.open')}</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  )
}
