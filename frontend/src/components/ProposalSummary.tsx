import { deliveryDisplay, formatPercent } from '../lib/format'
import type { OrderProposal } from '../types/api'

export function ProposalSummary({ proposal: p }: { proposal: OrderProposal }) {
  const delivery = deliveryDisplay(p)
  return (
    <div className="b-facts">
      <div>
        <div className="fact-l">Customer</div>
        <div className="fact-v">{p.customer_name}</div>
      </div>
      <div>
        <div className="fact-l">Discount</div>
        <div className="fact-v num">{formatPercent(p.discount_percentage)}</div>
        <div className="fact-s">From customer record</div>
      </div>
      <div>
        <div className="fact-l">Requested delivery</div>
        <div className="fact-v num">{delivery.value}</div>
        {delivery.sub && <div className="fact-s">{delivery.sub}</div>}
      </div>
      <div>
        <div className="fact-l">Currency</div>
        <div className="fact-v">{p.currency}</div>
        <div className="fact-s">Single currency per order</div>
      </div>
    </div>
  )
}
