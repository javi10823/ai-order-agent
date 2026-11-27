import type { PolicyHit } from '../types/api'
import { policyStatusView } from '../lib/policies'
import { Book } from './icons'
import { t } from '../i18n'
import { policyBody, policyNote, policyTitle } from '../i18n/backend'

/** M4: rendered only when the API returns policy hits. Informational; never changes price, stock or discount (matches Main.dc.html). */
export function PolicyHits({ hits }: { hits?: PolicyHit[] | null }) {
  if (!hits || hits.length === 0) return null
  return (
    <div style={{ margin: '12px 24px 0', padding: '14px 16px', borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface2)', display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Book size={16} style={{ color: 'var(--tool)' }} />
          <span style={{ fontSize: 13, fontWeight: 600 }}>{t('pol.title')}</span>
        </div>
        <span style={{ fontSize: 11, color: 'var(--muted)' }}>{t('pol.sub')}</span>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10 }}>
        {hits.map((h) => (
          <div key={h.code} style={{ padding: '10px 12px', borderRadius: 8, background: 'var(--surface)', border: '1px solid var(--border)', fontSize: 12, lineHeight: 1.5 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
              <span className="mono" style={{ color: 'var(--muted)' }}>{h.code} · {policyTitle(h)}</span>
              <span className={policyStatusView(h.status).pill}>{policyStatusView(h.status).label}</span>
            </div>
            <div style={{ marginTop: 4 }}>{policyBody(h)}</div>
            {h.note && <div style={{ marginTop: 4, fontSize: 11, color: 'var(--muted)' }}>{policyNote(h.note)}</div>}
          </div>
        ))}
      </div>
    </div>
  )
}
