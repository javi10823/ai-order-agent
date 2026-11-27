import { diffProposals } from '../lib/diff'
import type { OrderProposal } from '../types/api'
import { Refresh } from './icons'
import { t } from '../i18n'

export function StaleProposalDiff({ previous, current }: { previous: OrderProposal; current: OrderProposal }) {
  const d = diffProposals(previous, current)
  return (
    <>
      <div role="alert" className="banner banner-err" style={{ border: '1px solid var(--border)' }}>
        <Refresh size={18} style={{ flex: 'none', color: 'var(--err)', marginTop: 1 }} />
        <div>
          <div style={{ fontWeight: 600, color: 'var(--err)' }}>{t('stale.title', { prev: previous.version })}</div>
          <div>
            {d.stockChanges.length > 0 ? t('stale.inventory', { prev: previous.version, changes: d.stockChanges.join('; ') }) : t('stale.changed', { prev: previous.version })}{t('stale.tail', { cur: current.version })}
          </div>
        </div>
      </div>
      <div className="tbl-wrap pad-x" style={{ paddingTop: 20 }}>
        <table className="tbl bordered cards" style={{ minWidth: 600 }}>
          <caption style={{ textAlign: 'left', fontSize: 12, fontWeight: 600, color: 'var(--muted)', paddingBottom: 8 }}>
            {t('stale.caption', { prev: previous.version, cur: current.version })}
          </caption>
          <thead>
            <tr>
              <th scope="col"><span className="sr-only">{t('stale.field')}</span></th>
              <th scope="col">{t('stale.colPrev', { v: previous.version })}</th>
              <th scope="col">{t('stale.colCur', { v: current.version })}</th>
            </tr>
          </thead>
          <tbody>
            {d.rows.map((r) => (
              <tr key={r.label}>
                <th scope="row" style={r.emphasis === 'total' ? { fontWeight: 600 } : undefined}>{r.label}</th>
                <td data-label={t('stale.colPrev', { v: previous.version })} style={{ color: 'var(--muted)', textDecoration: 'line-through' }}>{r.before}</td>
                <td data-label={t('stale.colCur', { v: current.version })} style={{ fontWeight: r.emphasis === 'total' ? 700 : 600, fontSize: r.emphasis === 'total' ? 20 : undefined, color: r.emphasis === 'warn' ? 'var(--warn)' : undefined }}>{r.after}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.unchanged && <p className="small" style={{ margin: '12px 24px 0' }}>{d.unchanged}</p>}
    </>
  )
}
