import { formatMoney, formatMoneyNegative, formatPercent } from '../lib/format'
import type { OrderProposal } from '../types/api'
import { t } from '../i18n'

const boxes = (p: OrderProposal, key: 'requested_quantity' | 'fulfillable_quantity') => p.items.reduce((n, i) => n + i[key], 0)

export function TotalsCompare({ proposal: p }: { proposal: OrderProposal }) {
  const pct = formatPercent(p.discount_percentage)
  const c = p.currency
  return (
    <>
      <div className="compare">
        <div className="cmp-box">
          <div className="label" style={{ marginBottom: 10 }}>{t('cmp.requestedOrder', { n: boxes(p, 'requested_quantity') })}</div>
          <div className="num row-sp" style={{ color: 'var(--muted)', marginBottom: 4 }}><span>{t('cmp.subtotal')}</span><span>{formatMoney(p.requested_subtotal, c)}</span></div>
          <div className="num row-sp" style={{ color: 'var(--muted)', marginBottom: 10 }}><span>{t('cmp.discount', { pct })}</span><span>{formatMoneyNegative(p.requested_discount, c)}</span></div>
          <div className="num" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
            <span style={{ fontSize: 13, color: 'var(--muted)' }}>{t('cmp.requestedTotal')}</span>
            <span style={{ fontSize: 22, fontWeight: 600, color: 'var(--muted)' }}>{formatMoney(p.requested_total, c)}</span>
          </div>
        </div>
        <div className="cmp-box cmp-main">
          <div className="label" style={{ color: 'var(--accent)', marginBottom: 10 }}>{t('cmp.fulfillableOrder', { n: boxes(p, 'fulfillable_quantity') })}</div>
          <div className="num row-sp" style={{ marginBottom: 4 }}><span>{t('cmp.subtotal')}</span><span>{formatMoney(p.fulfillable_subtotal, c)}</span></div>
          <div className="num row-sp" style={{ marginBottom: 10 }}><span>{t('cmp.discount', { pct })}</span><span>{formatMoneyNegative(p.discount_amount, c)}</span></div>
          <div className="num" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
            <span style={{ fontSize: 13, fontWeight: 600 }}>{t('cmp.payableTotal')}</span>
            <span style={{ fontSize: 28, fontWeight: 700, letterSpacing: '-0.02em' }}>{formatMoney(p.final_payable_amount, c)}</span>
          </div>
        </div>
      </div>
      <p className="small" style={{ margin: '0 24px' }}>
        {t('cmp.note')}
      </p>
    </>
  )
}
