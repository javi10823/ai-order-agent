import { t } from '../i18n'

export function ProcessingSkeleton() {
  return (
    <section className="card area-b" aria-labelledby="prop-h" aria-busy="true" style={{ padding: '20px 24px', gap: 18 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <h2 id="prop-h" className="h-b">{t('prop.title')}</h2>
        <span className="pill pill-accent" role="status"><span className="dot" aria-hidden="true" />{t('proc.pill')}</span>
      </div>
      <p style={{ fontSize: 14, color: 'var(--muted)' }}>{t('proc.text')}</p>
      <div aria-hidden="true" style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 16 }}>
        {[0, 1, 2, 3].map((i) => <div key={i} className="skel" style={{ height: 44 }} />)}
      </div>
      <div aria-hidden="true" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div className="skel" style={{ height: 18, width: '100%', borderRadius: 6 }} />
        {[0, 1, 2].map((i) => <div key={i} className="skel" style={{ height: 40, borderRadius: 6 }} />)}
      </div>
      <div aria-hidden="true" style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 16 }}>
        <div className="skel" style={{ height: 110, borderRadius: 10 }} />
        <div className="skel" style={{ height: 110, borderRadius: 10 }} />
      </div>
    </section>
  )
}
