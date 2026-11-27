import { useState } from 'react'
import { ApiFailure, api } from '../api/client'
import { t } from '../i18n'
import { formatDate, formatMoney, formatPercent } from '../lib/format'
import type { RecoveryResponse } from '../types/api'
import { ErrorNotice } from './ErrorNotice'
import { Spinner } from './icons'

/** Shortage recovery: the plan is computed by code; the reply draft is written by the model and number-checked. */
export function RecoveryPanel({ executionId }: { executionId: string }) {
  const [data, setData] = useState<RecoveryResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiFailure | null>(null)
  const [copied, setCopied] = useState(false)

  const load = async () => {
    setBusy(true)
    setError(null)
    try {
      setData(await api.recovery(executionId))
    } catch (e) {
      setError(e instanceof ApiFailure ? e : new ApiFailure(0, 'UNEXPECTED_ERROR', String(e), null, null))
    } finally {
      setBusy(false)
    }
  }

  if (!data) {
    return (
      <div style={{ margin: '16px 24px 0', display: 'flex', flexDirection: 'column', gap: 8 }}>
        {error && <ErrorNotice error={error} onDismiss={() => setError(null)} style={{ margin: 0 }} />}
        <div>
          <button type="button" className="btn" disabled={busy} aria-busy={busy} onClick={() => void load()}>
            {busy && <Spinner className="spin" size={16} />}
            {busy ? t('recovery.loading') : t('recovery.button')}
          </button>
        </div>
      </div>
    )
  }

  const { plan, draft } = data
  const text = `${t('recovery.subject')}: ${draft.subject}\n\n${draft.body}`
  return (
    <section aria-labelledby="rec-h" style={{ margin: '16px 24px 0', padding: '16px 18px', borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface2)', display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', alignItems: 'baseline' }}>
        <h3 id="rec-h" style={{ fontSize: 14, fontWeight: 600 }}>{t('recovery.title')}</h3>
        <span className="num" style={{ fontSize: 13, fontWeight: 600, color: 'var(--warn)' }}>{t('recovery.atRisk', { amount: formatMoney(plan.at_risk_value, plan.currency) })}</span>
      </div>
      <p className="small">{t('recovery.sub')}</p>

      {plan.lines.map((ln) => (
        <div key={ln.product_id} style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13 }}>
          <div style={{ fontWeight: 600 }}>{t('recovery.line', { name: ln.product_name, short: ln.shortage, requested: ln.requested })}</div>
          {ln.restock ? (
            <div>
              {ln.restock.covers_shortage ? (
                <>
                  {t('recovery.restock', { ref: ln.restock.reference ?? '—', date: formatDate(ln.restock.eta) ?? ln.restock.eta })}{' '}
                  <strong>{t('recovery.split', { now: ln.restock.ship_now_quantity, later: ln.restock.ship_later_quantity, date: formatDate(ln.restock.eta) ?? ln.restock.eta })}</strong>
                </>
              ) : (
                t('recovery.restockPartial', { n: ln.restock.ship_later_quantity, date: formatDate(ln.restock.eta) ?? ln.restock.eta })
              )}
            </div>
          ) : (
            <div style={{ color: 'var(--muted)' }}>{t('recovery.noRestock')}</div>
          )}
          <div>
            <div className="label" style={{ marginBottom: 4 }}>{t('recovery.subs')}</div>
            {ln.substitutes.length === 0 ? (
              <div style={{ color: 'var(--muted)' }}>{t('recovery.noSubs')}</div>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 4 }}>
                {ln.substitutes.map((s) => (
                  <li key={s.product_id}>
                    {t('recovery.sub.item', { name: s.name, price: formatMoney(s.unit_price, s.currency), total: formatMoney(s.estimated_total, s.currency), n: s.quantity })}{' '}
                    <span style={{ color: 'var(--muted)' }}>
                      ({t('recovery.sub.delta', { pct: `${Number(s.price_delta_percent) > 0 ? '+' : ''}${formatPercent(s.price_delta_percent)}` })}
                      {s.shared_aliases.length > 0 ? ` · ${t('recovery.sub.shared')}` : ''})
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      ))}

      <div style={{ borderTop: '1px solid var(--border)', paddingTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <div className="label">{t('recovery.draft')}</div>
          <span className={draft.source === 'model' ? 'tag tag-ai' : 'tag'}>{draft.source === 'model' ? t('recovery.draft.model') : t('recovery.draft.template')}</span>
        </div>
        <div style={{ fontWeight: 600, fontSize: 13 }}>{draft.subject}</div>
        <pre style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: 13, lineHeight: 1.55, margin: 0, padding: 12, borderRadius: 8, background: 'var(--surface)', border: '1px solid var(--border)' }}>{draft.body}</pre>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn"
            onClick={() => {
              void navigator.clipboard?.writeText(text).then(
                () => {
                  setCopied(true)
                  window.setTimeout(() => setCopied(false), 1800)
                },
                () => undefined, // clipboard blocked by the browser: the text stays selectable in the box
              )
            }}
          >
            {copied ? t('recovery.copied') : t('recovery.copy')}
          </button>
          <span className="small">{t('recovery.notSent')}</span>
        </div>
      </div>
    </section>
  )
}
