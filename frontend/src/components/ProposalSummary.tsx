import { deliveryDisplay, formatPercent } from '../lib/format'
import type { OrderProposal } from '../types/api'
import { t } from '../i18n'

export function ProposalSummary({ proposal: p }: { proposal: OrderProposal }) {
  const delivery = deliveryDisplay(p)
  return (
    <div className="b-facts">
      <div>
        <div className="fact-l">{t('fact.customer')}</div>
        <div className="fact-v">{p.customer_name}</div>
      </div>
      <div>
        <div className="fact-l">{t('fact.discount')}</div>
        <div className="fact-v num">{formatPercent(p.discount_percentage)}</div>
        <div className="fact-s">{t('fact.fromCustomer')}</div>
      </div>
      <div>
        <div className="fact-l">{t('fact.delivery')}</div>
        <div className="fact-v num">{delivery.value}</div>
        {delivery.sub && <div className="fact-s">{delivery.sub}</div>}
      </div>
      <div>
        <div className="fact-l">{t('fact.currency')}</div>
        <div className="fact-v">{p.currency}</div>
        <div className="fact-s">{t('fact.singleCurrency')}</div>
      </div>
    </div>
  )
}
