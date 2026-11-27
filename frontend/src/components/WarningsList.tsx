import { warningText } from '../i18n/backend'
import { pluralUnit, unitName } from '../lib/format'
import { isIgnoredWarning } from '../lib/panel'
import type { OrderProposal } from '../types/api'
import { Warning } from './icons'
import { has, t, type Key } from '../i18n'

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
            <div style={{ fontWeight: 600, color: 'var(--warn)' }}>{t('warn.inventoryException')}</div>
            {short.length > 0 ? (
              short.map((i) => (
                <div key={i.product_id}>
                  {t('warn.cannotFulfill', { name: i.product_name, short: i.shortage_quantity, requested: i.requested_quantity, unit: pluralUnit(i.unit_of_measure) })}
                  {p.is_partial ? t('warn.partialNote', { short: i.shortage_quantity, unit: unitName(i.unit_of_measure), units: i.shortage_quantity === 1 ? unitName(i.unit_of_measure) : pluralUnit(i.unit_of_measure) }) : ''}
                </div>
              ))
            ) : (
              p.warnings.filter((w) => w.code === 'SHORTAGE' || w.code === 'OUT_OF_STOCK').map((w, k) => <div key={k}>{warningText(w)}</div>)
            )}
          </div>
        </div>
      )}
      {others.map((w, k) => (
        <div key={k} role="alert" className="banner banner-warn" style={{ marginTop: 12 }}>
          <Warning size={18} style={{ flex: 'none', color: 'var(--warn)', marginTop: 1 }} />
          <div>
            <div style={{ fontWeight: 600, color: 'var(--warn)' }}>{has(`warn.title.${w.code}`) ? t(`warn.title.${w.code}` as Key) : t('warn.generic')}</div>
            <div>{warningText(w)}</div>
          </div>
        </div>
      ))}
    </>
  )
}
