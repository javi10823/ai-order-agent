import { getLang, intlLocale, t } from '../i18n'

// Display helpers. Money arrives as decimal strings and is only re-formatted (string ops), never computed.

const SYMBOLS: Record<string, string> = { USD: '$', EUR: '€', GBP: '£' }

export function currencySymbol(currency: string): string {
  return SYMBOLS[currency] ?? `${currency} `
}

/** "1666.5" -> "$1,666.50" without floating point. */
export function formatMoney(value: string | null | undefined, currency = 'USD'): string {
  if (value == null || value === '') return '—'
  const neg = value.startsWith('-')
  const [intRaw, fracRaw = ''] = value.replace(/^[-+]/, '').split('.')
  const es = getLang() === 'es' // 1.666,50 in Spanish, 1,666.50 in English
  const int = (intRaw || '0').replace(/\B(?=(\d{3})+(?!\d))/g, es ? '.' : ',')
  const frac = (fracRaw + '00').slice(0, 2)
  return `${neg ? '−' : ''}${currencySymbol(currency)}${int}${es ? ',' : '.'}${frac}`
}

/** Discount line: "-$80.00" shown as "−$80.00" (display only; sign is cosmetic, not arithmetic). */
export function formatMoneyNegative(value: string, currency = 'USD'): string {
  const m = formatMoney(value, currency)
  return m.startsWith('−') ? m : `−${m}`
}

/** "10.00" -> "10%", "12.50" -> "12.5%". */
export function formatPercent(value: string | null | undefined): string {
  if (value == null || value === '') return '—'
  const trimmed = value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
  return `${getLang() === 'es' ? trimmed.replace('.', ',') : trimmed}%`
}

export function formatCount(n: number): string {
  return n.toLocaleString(intlLocale())
}

export function formatDuration(ms: number): string {
  if (ms < 1) return '<1 ms'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const s = (ms / 1000).toFixed(2)
  return `${getLang() === 'es' ? s.replace('.', ',') : s} s`
}

/** "2026-11-27" -> "Fri, Nov 27, 2026" (parsed as a calendar date, no timezone shift). */
export function formatDate(iso: string | null | undefined): string | null {
  if (!iso) return null
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return iso
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])))
  return new Intl.DateTimeFormat(intlLocale(), {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(d)
}

/** ISO timestamp -> "Nov 25, 2026 · 12:41:08" (local time). */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const date = new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', year: 'numeric' }).format(d)
  const time = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(d)
  return `${date} · ${time}`
}

/** Order display id: 1 -> "ORD-0001". */
export function formatOrderId(id: number): string {
  return `ORD-${String(id).padStart(4, '0')}`
}

/** Proposal display id: "7f3a91c2-…" -> "PRP-7F3A"; ids already starting with PRP- are kept. */
export function formatProposalId(id: string): string {
  if (/^PRP-/i.test(id)) return id.toUpperCase()
  const clean = id.replace(/^prp[_-]?/i, '').replace(/[^a-z0-9]/gi, '')
  return `PRP-${clean.slice(0, 4).toUpperCase()}`
}

/** "9c41e2b7…" -> "9c41…e2b7". */
export function shortFingerprint(fp: string): string {
  return fp.length <= 10 ? fp : `${fp.slice(0, 4)}…${fp.slice(-4)}`
}

/** "COMPLETED" -> "Completed". */
export function titleCase(s: string): string {
  return s.length ? s.charAt(0).toUpperCase() + s.slice(1).toLowerCase() : s
}

/** Unit shown to the user: "box" -> "caja" in Spanish; unknown units pass through. */
export function unitName(unit: string): string {
  return getLang() === 'es' && unit === 'box' ? 'caja' : unit
}

/** "box" -> "boxes", "bag" -> "bags" (Spanish: "cajas"). */
export function pluralUnit(unit: string): string {
  if (getLang() === 'es' && unit === 'box') return 'cajas'
  return /(s|x|ch|sh)$/i.test(unit) ? `${unit}es` : `${unit}s`
}

/** "Requested delivery" fact: resolved date + "From “el viernes”", or an honest fallback when it could not be resolved. */
export function deliveryDisplay(p: { requested_delivery_date?: string | null; requested_delivery_text?: string | null }): { value: string; sub: string | null } {
  const date = formatDate(p.requested_delivery_date)
  const text = p.requested_delivery_text?.trim() || null
  if (date) return { value: date, sub: text ? t('delivery.from', { text }) : null }
  if (text) return { value: t('delivery.unclear'), sub: t('delivery.unresolved', { text }) }
  return { value: t('common.notSpecified'), sub: null }
}
