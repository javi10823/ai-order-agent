import { diffProposals } from '../lib/diff'
import type { OrderProposal } from '../types/api'
import { Refresh } from './icons'

export function StaleProposalDiff({ previous, current }: { previous: OrderProposal; current: OrderProposal }) {
  const d = diffProposals(previous, current)
  return (
    <>
      <div role="alert" className="banner banner-err" style={{ border: '1px solid var(--border)' }}>
        <Refresh size={18} style={{ flex: 'none', color: 'var(--err)', marginTop: 1 }} />
        <div>
          <div style={{ fontWeight: 600, color: 'var(--err)' }}>Your approval of v{previous.version} was not applied</div>
          <div>
            {d.stockChanges.length > 0 ? `Inventory changed after v${previous.version} was created: ${d.stockChanges.join('; ')}.` : `The proposal changed after v${previous.version} was created.`} No order was created and no stock was touched. Review v{current.version} and approve again.
          </div>
        </div>
      </div>
      <div className="tbl-wrap pad-x" style={{ paddingTop: 20 }}>
        <table className="tbl bordered cards" style={{ minWidth: 600 }}>
          <caption style={{ textAlign: 'left', fontSize: 12, fontWeight: 600, color: 'var(--muted)', paddingBottom: 8 }}>
            What changed between v{previous.version} and v{current.version}
          </caption>
          <thead>
            <tr>
              <th scope="col"><span className="sr-only">Field</span></th>
              <th scope="col">v{previous.version} (stale)</th>
              <th scope="col">v{current.version} (current)</th>
            </tr>
          </thead>
          <tbody>
            {d.rows.map((r) => (
              <tr key={r.label}>
                <th scope="row" style={r.emphasis === 'total' ? { fontWeight: 600 } : undefined}>{r.label}</th>
                <td data-label={`v${previous.version} (stale)`} style={{ color: 'var(--muted)', textDecoration: 'line-through' }}>{r.before}</td>
                <td data-label={`v${current.version} (current)`} style={{ fontWeight: r.emphasis === 'total' ? 700 : 600, fontSize: r.emphasis === 'total' ? 20 : undefined, color: r.emphasis === 'warn' ? 'var(--warn)' : undefined }}>{r.after}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.unchanged && <p className="small" style={{ margin: '12px 24px 0' }}>{d.unchanged}</p>}
    </>
  )
}
