import { guardrailRow } from '../lib/guardrail'
import { isIgnoredWarning } from '../lib/panel'
import type { OrderWarning } from '../types/api'
import { Shield } from './icons'
import { t, tp } from '../i18n'

export function GuardrailNotice({ warnings }: { warnings: OrderWarning[] }) {
  const rows = warnings.filter((w) => isIgnoredWarning(w.code))
  if (rows.length === 0) return null
  const n = rows.length
  return (
    <div role="alert" className="banner banner-err" style={{ flexDirection: 'column', gap: 10, padding: '14px 16px' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <Shield size={18} style={{ color: 'var(--err)' }} />
        <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--err)' }}>
          {tp('guard.title', n)}
        </span>
      </div>
      <div className="tbl-wrap">
        <table style={{ width: '100%', minWidth: 520, fontSize: 13 }}>
          <thead>
            <tr style={{ fontSize: 12, color: 'var(--muted)', textAlign: 'left' }}>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 8px 6px 0' }}>{t('guard.asked')}</th>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 8px' }}>{t('guard.applied')}</th>
              <th scope="col" style={{ fontWeight: 600, padding: '6px 0 6px 8px' }}>{t('guard.by')}</th>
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
      <p className="small">{t('guard.note')}</p>
    </div>
  )
}
