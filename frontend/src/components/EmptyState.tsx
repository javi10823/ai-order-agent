import { DocIcon } from './icons'

const STEPS = [
  { tag: '1 · AI', cls: 'var(--ai)', title: 'Interpret', text: 'Customer, products, quantities, dates' },
  { tag: '2 · Tools', cls: 'var(--tool)', title: 'Resolve', text: 'Read-only lookups in the database' },
  { tag: '3 · Deterministic', cls: 'var(--det)', title: 'Validate and price', text: 'Stock, discount, totals in code' },
  { tag: '4 · Human', cls: 'var(--human)', title: 'Approve', text: 'Nothing is created without you' },
]

export function EmptyState() {
  return (
    <section className="card area-b" aria-labelledby="prop-h" style={{ padding: '48px 40px', alignItems: 'center', textAlign: 'center', gap: 12, minHeight: 620, justifyContent: 'center' }}>
      <div aria-hidden="true" style={{ width: 56, height: 56, borderRadius: 14, background: 'var(--accentSoft)', color: 'var(--accent)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <DocIcon size={26} />
      </div>
      <h2 id="prop-h" style={{ margin: '8px 0 0', fontSize: 18, fontWeight: 600 }}>No order proposal yet</h2>
      <p style={{ maxWidth: 460, fontSize: 14, color: 'var(--muted)', lineHeight: 1.55 }}>
        Paste a request and press Process order. The agent interprets it, checks customers, catalog and stock, and prepares a proposal for you to approve.
      </p>
      <ol style={{ listStyle: 'none', margin: '24px 0 0', padding: 0, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12, width: '100%', maxWidth: 720, textAlign: 'left' }}>
        {STEPS.map((s) => (
          <li key={s.tag} style={{ padding: 14, borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface2)' }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: s.cls }}>{s.tag}</div>
            <div style={{ fontSize: 13, fontWeight: 600, marginTop: 6 }}>{s.title}</div>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2, lineHeight: 1.45 }}>{s.text}</div>
          </li>
        ))}
      </ol>
    </section>
  )
}
