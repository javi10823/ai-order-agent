import { DocIcon } from './icons'
import { t } from '../i18n'

const STEPS = [
  { n: 's1', cls: 'var(--ai)' },
  { n: 's2', cls: 'var(--tool)' },
  { n: 's3', cls: 'var(--det)' },
  { n: 's4', cls: 'var(--human)' },
] as const

export function EmptyState() {
  return (
    <section className="card area-b" aria-labelledby="prop-h" style={{ padding: '48px 40px', alignItems: 'center', textAlign: 'center', gap: 12, minHeight: 620, justifyContent: 'center' }}>
      <div aria-hidden="true" style={{ width: 56, height: 56, borderRadius: 14, background: 'var(--accentSoft)', color: 'var(--accent)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <DocIcon size={26} />
      </div>
      <h2 id="prop-h" style={{ margin: '8px 0 0', fontSize: 18, fontWeight: 600 }}>{t('empty.title')}</h2>
      <p style={{ maxWidth: 460, fontSize: 14, color: 'var(--muted)', lineHeight: 1.55 }}>
        {t('empty.text')}
      </p>
      <ol style={{ listStyle: 'none', margin: '24px 0 0', padding: 0, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12, width: '100%', maxWidth: 720, textAlign: 'left' }}>
        {STEPS.map((s) => (
          <li key={s.n} style={{ padding: 14, borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface2)' }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: s.cls }}>{t(`empty.${s.n}.tag`)}</div>
            <div style={{ fontSize: 13, fontWeight: 600, marginTop: 6 }}>{t(`empty.${s.n}.title`)}</div>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2, lineHeight: 1.45 }}>{t(`empty.${s.n}.text`)}</div>
          </li>
        ))}
      </ol>
    </section>
  )
}
