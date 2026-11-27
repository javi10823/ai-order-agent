import { formatDate, formatDateTime, formatMoney, formatOrderId } from '../lib/format'
import type { AgentResponse, OrderProposal } from '../types/api'
import { CheckCircle } from './icons'

interface Props {
  response: AgentResponse
  proposal: OrderProposal | null
  onViewOrders: (orderId: number) => void
}

export function OrderCompleted({ response, proposal, onViewOrders }: Props) {
  const order = response.order
  if (!order) {
    return (
      <section className="card area-b" aria-labelledby="ord-h" style={{ padding: 24 }}>
        <h2 id="ord-h" className="h-b">Order completed</h2>
        <p className="sub" style={{ marginTop: 8 }}>{response.message}</p>
      </section>
    )
  }
  const oid = formatOrderId(order.id)
  const before = new Map((proposal?.items ?? []).map((i) => [i.product_id, i.available_quantity]))
  return (
    <section className="card area-b" aria-labelledby="ord-h">
      <div role="status" style={{ margin: '20px 24px 0', display: 'flex', gap: 14, alignItems: 'flex-start', padding: 16, borderRadius: 10, background: 'var(--okSoft)', border: '1px solid var(--okBorder)' }}>
        <CheckCircle size={22} style={{ flex: 'none', color: 'var(--ok)' }} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 id="ord-h" style={{ fontSize: 16, fontWeight: 600, color: 'var(--ok)' }}>Order {oid} created</h2>
          <p style={{ margin: '4px 0 0', fontSize: 13, lineHeight: 1.5 }}>
            Stock and commercial conditions were re-checked at approval{proposal ? ` and matched proposal v${proposal.version}` : ''}. Order and inventory were written in one transaction.
          </p>
        </div>
        <span className="pill" style={{ flex: 'none', background: 'var(--surface)', color: 'var(--ok)' }}>Completed</span>
      </div>

      <div className="b-facts">
        <div><div className="fact-l">Customer</div><div className="fact-v">{order.customer_name}</div></div>
        <div><div className="fact-l">Delivery</div><div className="fact-v num">{formatDate(order.requested_delivery_date) ?? 'Not specified'}</div></div>
        <div><div className="fact-l">Created</div><div className="fact-v num">{formatDateTime(order.created_at)}</div></div>
        <div><div className="fact-l">Payable total</div><div className="num" style={{ fontSize: 22, fontWeight: 700, letterSpacing: '-0.02em' }}>{formatMoney(order.total, order.currency)}</div></div>
      </div>

      <div style={{ padding: '20px 24px 0' }}>
        <h3 style={{ margin: '0 0 10px', fontSize: 13, fontWeight: 600 }}>Inventory updated</h3>
        <div className="tbl-wrap">
          <table className="tbl bordered cards" style={{ minWidth: 560 }}>
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Fulfilled</th>
                <th scope="col">Shortage recorded</th>
                <th scope="col">Stock before</th>
                <th scope="col">Stock after</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((i) => {
                const b = before.get(i.product_id)
                const after = b === undefined ? undefined : b - i.fulfilled_quantity // the only arithmetic done client-side: integer stock
                return (
                  <tr key={i.product_id}>
                    <th scope="row">{i.product_name} <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', fontWeight: 400 }}>{i.sku}</span></th>
                    <td data-label="Fulfilled" style={{ fontWeight: 600 }}>{i.fulfilled_quantity}</td>
                    <td data-label="Shortage recorded" style={i.shortage_quantity > 0 ? { color: 'var(--warn)', fontWeight: 600 } : { color: 'var(--muted)' }}>{i.shortage_quantity > 0 ? i.shortage_quantity : '—'}</td>
                    <td data-label="Stock before" style={{ color: 'var(--muted)' }}>{b ?? '—'}</td>
                    <td data-label="Stock after" style={{ fontWeight: 600, color: after === 0 ? 'var(--warn)' : undefined }}>{after ?? '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div style={{ padding: '20px 24px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <p className="small" style={{ maxWidth: 520 }}>Sending the same approval again returns {oid}: the execution ID is unique per order, so no duplicate is created.</p>
        <button type="button" className="btn" onClick={() => onViewOrders(order.id)}>View in orders</button>
      </div>
    </section>
  )
}
