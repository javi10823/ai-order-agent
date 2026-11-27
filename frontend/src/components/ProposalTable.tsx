import { formatMoney, unitName } from '../lib/format'
import type { OrderProposal } from '../types/api'
import { t } from '../i18n'

export function ProposalTable({ proposal: p }: { proposal: OrderProposal }) {
  return (
    <div className="tbl-wrap pad-x" style={{ paddingTop: 16 }} role="region" aria-label={t('tbl.orderLines')} tabIndex={0}>
      <table className="tbl bordered cards" style={{ minWidth: 640 }}>
        <caption className="sr-only">{t('tbl.orderLines')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('tbl.product')}</th>
            <th scope="col">{t('tbl.requested')}</th>
            <th scope="col">{t('tbl.available')}</th>
            <th scope="col">{t('tbl.fulfillable')}</th>
            <th scope="col">{t('tbl.shortage')}</th>
            <th scope="col">{t('tbl.unitPrice')}</th>
            <th scope="col">{t('tbl.lineTotal')}</th>
          </tr>
        </thead>
        <tbody>
          {p.items.map((i) => {
            const short = i.shortage_quantity > 0
            return (
              <tr key={i.product_id} className={short ? 'warn-row' : undefined}>
                <th scope="row">
                  {i.product_name}
                  <div className="mono sku">{i.sku} · {unitName(i.unit_of_measure)}</div>
                </th>
                <td data-label={t('tbl.requested')}>{i.requested_quantity}</td>
                <td data-label={t('tbl.available')} style={short ? { color: 'var(--warn)', fontWeight: 600 } : { color: 'var(--muted)' }}>{i.available_quantity}</td>
                <td data-label={t('tbl.fulfillable')} style={{ fontWeight: 600 }}>{i.fulfillable_quantity}</td>
                <td data-label={t('tbl.shortage')} style={short ? { color: 'var(--warn)', fontWeight: 600 } : { color: 'var(--muted)' }}>{short ? i.shortage_quantity : '—'}</td>
                <td data-label={t('tbl.unitPrice')}>{formatMoney(i.unit_price, i.currency)}</td>
                <td data-label={t('tbl.lineTotal')} style={{ fontWeight: 600 }}>{formatMoney(i.line_total, i.currency)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
