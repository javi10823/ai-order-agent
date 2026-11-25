import { pluralUnit } from '../lib/format'
import { isIgnoredWarning } from '../lib/panel'
import type { OrderProposal } from '../types/api'
import { Warning } from './icons'

/** Amber banners: SHORTAGE / OUT_OF_STOCK (from items) and any other non-ignored warning (e.g. STOCK_CHANGED). */
export function WarningsList({ proposal: p }: { proposal: OrderProposal }) {
  const short = p.items.filter((i) => i.shortage_quantity > 0)
  const others = p.warnings.filter((w) => !isIgnoredWarning(w.code) && w.code !== 'SHORTAGE' && w.code !== 'OUT_OF_STOCK')
  const hasShortageWarning = p.warnings.some((w) => w.code === 'SHORTAGE' || w.code === 'OUT_OF_STOCK')
  if (short.length === 0 && others.length === 0 && !hasShortageWarning) return null
  return (
    <>
      {(short.length > 0 || hasShortageWarning) && (
        <div role="alert" className="banner banner-warn">
          <Warning size={18} style={{ flex: 'none', color: 'var(--warn)', marginTop: 1 }} />
          <div>
            <div style={{ fontWeight: 600, color: 'var(--warn)' }}>Inventory exception</div>
            {short.length > 0 ? (
              short.map((i) => (
                <div key={i.product_id}>
                  {i.product_name}: {i.shortage_quantity} of {i.requested_quantity} {pluralUnit(i.unit_of_measure)} cannot be fulfilled.
                  {p.is_partial ? ` Approving creates a partial order; the ${i.shortage_quantity}-${i.unit_of_measure} shortage is recorded, not backordered.` : ''}
                </div>
              ))
            ) : (
              p.warnings.filter((w) => w.code === 'SHORTAGE' || w.code === 'OUT_OF_STOCK').map((w, k) => <div key={k}>{w.message}</div>)
            )}
          </div>
        </div>
      )}
      {others.map((w, k) => (
        <div key={k} role="alert" className="banner banner-warn" style={{ marginTop: 12 }}>
          <Warning size={18} style={{ flex: 'none', color: 'var(--warn)', marginTop: 1 }} />
          <div>
            <div style={{ fontWeight: 600, color: 'var(--warn)' }}>{w.code === 'STOCK_CHANGED' ? 'Inventory changed' : w.code === 'PRICE_CHANGED' ? 'Price changed' : w.code === 'DISCOUNT_CHANGED' ? 'Discount changed' : w.code === 'DELIVERY_DATE_UNRESOLVED' ? 'Delivery date unclear' : 'Warning'}</div>
            <div>{w.message}</div>
          </div>
        </div>
      ))}
    </>
  )
}
