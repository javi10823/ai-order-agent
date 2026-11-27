import { formatMoney } from '../lib/format'
import type { OrderProposal } from '../types/api'

export function ProposalTable({ proposal: p }: { proposal: OrderProposal }) {
  return (
    <div className="tbl-wrap pad-x" style={{ paddingTop: 16 }} role="region" aria-label="Order lines" tabIndex={0}>
      <table className="tbl bordered cards" style={{ minWidth: 640 }}>
        <caption className="sr-only">Order lines</caption>
        <thead>
          <tr>
            <th scope="col">Product</th>
            <th scope="col">Requested</th>
            <th scope="col">Available</th>
            <th scope="col">Fulfillable</th>
            <th scope="col">Shortage</th>
            <th scope="col">Unit price</th>
            <th scope="col">Line total</th>
          </tr>
        </thead>
        <tbody>
          {p.items.map((i) => {
            const short = i.shortage_quantity > 0
            return (
              <tr key={i.product_id} className={short ? 'warn-row' : undefined}>
                <th scope="row">
                  {i.product_name}
                  <div className="mono sku">{i.sku} · {i.unit_of_measure}</div>
                </th>
                <td data-label="Requested">{i.requested_quantity}</td>
                <td data-label="Available" style={short ? { color: 'var(--warn)', fontWeight: 600 } : { color: 'var(--muted)' }}>{i.available_quantity}</td>
                <td data-label="Fulfillable" style={{ fontWeight: 600 }}>{i.fulfillable_quantity}</td>
                <td data-label="Shortage" style={short ? { color: 'var(--warn)', fontWeight: 600 } : { color: 'var(--muted)' }}>{short ? i.shortage_quantity : '—'}</td>
                <td data-label="Unit price">{formatMoney(i.unit_price, i.currency)}</td>
                <td data-label="Line total" style={{ fontWeight: 600 }}>{formatMoney(i.line_total, i.currency)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
