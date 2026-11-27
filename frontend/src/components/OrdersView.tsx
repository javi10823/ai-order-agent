import { useEffect, useState } from 'react'
import { ApiFailure, api } from '../api/client'
import { formatDate, formatDateTime, formatMoney, formatMoneyNegative, formatOrderId, formatPercent, titleCase } from '../lib/format'
import type { OrderOut } from '../types/api'
import { ErrorNotice } from './ErrorNotice'

const statusPill = (s: string) => (s.toUpperCase() === 'COMPLETED' ? 'pill-ok' : 'pill-neutral')

export function OrdersView({ initialId }: { initialId: number | null }) {
  const [orders, setOrders] = useState<OrderOut[] | null>(null)
  const [error, setError] = useState<ApiFailure | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(initialId)
  const [fetched, setFetched] = useState<OrderOut | null>(null)

  useEffect(() => {
    let live = true
    api.orders().then(
      (o) => {
        if (!live) return
        setOrders(o)
        setSelectedId((cur) => cur ?? o[0]?.id ?? null)
      },
      (e) => live && setError(e instanceof ApiFailure ? e : new ApiFailure(0, 'UNEXPECTED_ERROR', String(e), null, null)),
    )
    return () => {
      live = false
    }
  }, [])

  useEffect(() => {
    if (selectedId == null) return
    let live = true
    api.order(selectedId).then(
      (o) => live && setFetched(o),
      () => undefined, // the list item (if any) stays as the fallback
    )
    return () => {
      live = false
    }
  }, [selectedId])

  const count = orders?.length ?? 0
  const sel = fetched?.id === selectedId ? fetched : (orders?.find((o) => o.id === selectedId) ?? null)

  return (
    <main className="main">
      <section className="card orders-list" aria-labelledby="list-h">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12, padding: '20px 24px 12px' }}>
          <h1 id="list-h" className="h-b">Orders</h1>
          <span className="num small" aria-live="polite">{orders ? `${count} persisted order${count === 1 ? '' : 's'}` : 'Loading…'}</span>
        </div>
        {error && <ErrorNotice error={error} style={{ margin: '0 24px 16px' }} />}
        {orders && orders.length === 0 && <p className="sub" style={{ padding: '0 24px 24px' }}>No orders yet. Approve a proposal in the Workspace to create one.</p>}
        {orders && orders.length > 0 && (
          <div className="tbl-wrap" style={{ padding: '0 12px 12px' }}>
            <table className="tbl bordered cards" style={{ minWidth: 600 }}>
              <thead>
                <tr>
                  <th scope="col" style={{ textAlign: 'left', padding: '10px 12px' }}>Order</th>
                  <th scope="col" style={{ textAlign: 'left', padding: '10px 12px' }}>Customer</th>
                  <th scope="col" style={{ textAlign: 'left', padding: '10px 12px' }}>Date</th>
                  <th scope="col" style={{ padding: '10px 12px' }}>Total</th>
                  <th scope="col" style={{ textAlign: 'left', padding: '10px 12px' }}>Status</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.id} style={{ background: o.id === selectedId ? 'var(--accentSoft)' : undefined }}>
                    <td data-label="Order" style={{ textAlign: 'left', padding: '6px 12px' }}>
                      <button type="button" className="rowbtn mono" aria-pressed={o.id === selectedId} onClick={() => setSelectedId(o.id)}>{formatOrderId(o.id)}</button>
                    </td>
                    <td data-label="Customer" style={{ textAlign: 'left', padding: '6px 12px', fontWeight: 500 }}>{o.customer_name}</td>
                    <td data-label="Date" style={{ textAlign: 'left', padding: '6px 12px', color: 'var(--muted)' }}>{formatDateTime(o.created_at)}</td>
                    <td data-label="Total" style={{ padding: '6px 12px', fontWeight: 600 }}>{formatMoney(o.total, o.currency)}</td>
                    <td data-label="Status" style={{ textAlign: 'left', padding: '6px 12px' }}><span className={`pill ${statusPill(o.status)}`} style={{ padding: '4px 9px' }}>{titleCase(o.status)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {sel && (
        <aside className="card orders-det" aria-labelledby="det-h">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
            <h2 id="det-h" className="mono" style={{ fontSize: 16, fontWeight: 500 }}>{formatOrderId(sel.id)}</h2>
            <span className={`pill ${statusPill(sel.status)}`} style={{ padding: '4px 9px' }}>{titleCase(sel.status)}</span>
          </div>
          <dl className="num" style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '8px 12px', fontSize: 13 }}>
            <dt style={{ color: 'var(--muted)' }}>Customer</dt><dd style={{ textAlign: 'right', fontWeight: 600 }}>{sel.customer_name}</dd>
            <dt style={{ color: 'var(--muted)' }}>Created</dt><dd style={{ textAlign: 'right' }}>{formatDateTime(sel.created_at)}</dd>
            <dt style={{ color: 'var(--muted)' }}>Delivery</dt><dd style={{ textAlign: 'right' }}>{formatDate(sel.requested_delivery_date) ?? 'Not specified'}</dd>
            <dt style={{ color: 'var(--muted)' }}>Execution</dt><dd className="mono" style={{ textAlign: 'right', fontSize: 12, overflowWrap: 'anywhere' }}>{sel.execution_id}</dd>
          </dl>
          <div className="tbl-wrap">
            <table className="tbl bordered">
              <thead>
                <tr>
                  <th scope="col" style={{ padding: '8px 8px 8px 0' }}>Item</th>
                  <th scope="col" style={{ padding: 8 }}>Qty</th>
                  <th scope="col" style={{ padding: 8 }}>Short</th>
                  <th scope="col" style={{ padding: '8px 0 8px 8px' }}>Line</th>
                </tr>
              </thead>
              <tbody>
                {(sel.items ?? []).map((it) => (
                  <tr key={it.product_id}>
                    <th scope="row" style={{ padding: '10px 8px 10px 0' }}>{it.product_name}<div className="mono sku">{it.sku}</div></th>
                    <td style={{ padding: '10px 8px' }}>{it.fulfilled_quantity}</td>
                    <td style={{ padding: '10px 8px', color: it.shortage_quantity > 0 ? 'var(--warn)' : 'var(--muted)', fontWeight: 600 }}>{it.shortage_quantity > 0 ? it.shortage_quantity : '—'}</td>
                    <td style={{ padding: '10px 0 10px 8px', fontWeight: 600 }}>{formatMoney(it.line_total, sel.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="num" style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
            <div className="row-sp" style={{ color: 'var(--muted)' }}><span>Subtotal</span><span>{formatMoney(sel.subtotal, sel.currency)}</span></div>
            <div className="row-sp" style={{ color: 'var(--muted)' }}><span>Discount {formatPercent(sel.discount_percentage)}</span><span>{formatMoneyNegative(sel.discount_amount, sel.currency)}</span></div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 6, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
              <span style={{ fontWeight: 600 }}>Total</span>
              <span style={{ fontSize: 22, fontWeight: 700, letterSpacing: '-0.02em' }}>{formatMoney(sel.total, sel.currency)}</span>
            </div>
          </div>
          <p className="small">Amounts are stored in cents and were calculated in code at approval. Taxes and shipping not included.</p>
        </aside>
      )}
    </main>
  )
}
