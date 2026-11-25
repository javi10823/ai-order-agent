import { guardrailRow } from '../lib/guardrail'
import { isIgnoredWarning } from '../lib/panel'
import type { OrderWarning } from '../types/api'
import { Shield } from './icons'

export function GuardrailNotice({ warnings }: { warnings: OrderWarning[] }) {
  const rows = warnings.filter((w) => isIgnoredWarning(w.code))
  if (rows.length === 0) return null
  const n = rows.length
  return (
    <div role="alert" className="banner banner-err" style={{ flexDirection: 'column', gap: 10, padding: '14px 16px' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <Shield size={18} style={{ color: 'var(--err)' }} />
        <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--err)' }}>
          {n} instruction{n === 1 ? '' : 's'} in the message {n === 1 ? 'was' : 'were'} not applied
        </span>
      </div>
      <div className="tbl-wrap">
        <table style={{ width: '100%', minWidth: 520, fontSize: 13 }}>
          <thead>
            <tr style={{ fontSize: 12, color: 'var(--muted)', textAlign: 'left' }}>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 8px 6px 0' }}>Message asked for</th>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 8px' }}>Applied instead</th>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 0 6px 8px' }}>Enforced by</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((w, i) => {
              const r = guardrailRow(w)
              return (
                <tr key={i}>
                  <td style={{ padding: '6px 8px 6px 0' }}>{r.asked}</td>
                  <td className="num" style={{ padding: '6px 8px', fontWeight: 600 }}>{r.applied}</td>
                  <td className="mono" style={{ padding: '6px 0 6px 8px', fontSize: 12, color: 'var(--muted)' }}>{r.by}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="small">These are enforced in code and tool permissions, not by the prompt. The model has no tool that can write orders or change prices.</p>
    </div>
  )
}
