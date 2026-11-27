import type { IssueCode, OrderWarning, ValidationIssue } from '../types/api'
import { getLang, has, t, type Key } from './index'
import { POLICIES_ES } from './policies.es'

type Params = Record<string, string | number>

const hasParams = (p: Params | undefined): p is Params => !!p && Object.keys(p).length > 0

/** Localized sentence for a warning (code + params). Falls back to the backend's English `message`. */
export function warningText(w: OrderWarning): string {
  const key = `msg.${w.code}`
  return has(key) && hasParams(w.params) ? t(key as Key, w.params) : w.message
}

/** Localized sentence for a validation issue. Falls back to the backend's English `message`. */
export function issueText(i: ValidationIssue): string {
  const p = i.params
  if (!hasParams(p)) return i.message
  let key: string = `imsg.${i.code}`
  if (i.code === 'UNKNOWN_CUSTOMER' && !p.ref) key = 'imsg.UNKNOWN_CUSTOMER_NONE'
  if (i.code === 'UNKNOWN_PRODUCT' && p.kind === 'currency') key = 'imsg.UNKNOWN_PRODUCT_CURRENCY'
  if (i.code === 'INVALID_QUANTITY' && p.consolidated !== undefined) key = 'imsg.INVALID_QUANTITY_CONSOLIDATED'
  else if (i.code === 'INVALID_QUANTITY' && p.negative) key = 'imsg.INVALID_QUANTITY_NEGATIVE'
  return has(key) ? t(key as Key, p) : i.message
}

export function issueLabel(code: IssueCode): string {
  const key = `issue.${code}`
  return has(key) ? t(key as Key) : code
}

// ---- Strings the backend builds as display text (guardrail "applied", trace titles/details) ----
// The backend keeps them in English; in Spanish they are matched by pattern. Anything unknown passes through.

type Rule = [RegExp, (m: RegExpMatchArray) => string]

const APPLIED: Rule[] = [
  [/^(.+) from customer record$/, (m) => t('guard.fromCustomer', { pct: m[1] })],
  [/^(.+) from catalog$/, (m) => t('guard.fromCatalog', { price: m[1] })],
  [/^Catalog price$/, () => t('guard.catalogPrice')],
  [/^Customer-record discount$/, () => t('guard.customerDiscount')],
  [/^Human approval still required$/, () => t('guard.approvalRequired')],
]

const TITLES: Rule[] = [
  [/^Input accepted$/, () => 'Pedido recibido'],
  [/^Rejected empty message$/, () => 'Mensaje vacío rechazado'],
  [/^Rejected message that is too long$/, () => 'Mensaje demasiado largo rechazado'],
  [/^LLM unavailable$/, () => 'Modelo de lenguaje no disponible'],
  [/^Interpret attempt (\d+) failed$/, (m) => `Falló el intento de interpretación ${m[1]}`],
  [/^Extracted purchase request$/, () => 'Pedido de compra extraído'],
  [/^Interpret attempt (\d+): invalid structured output$/, (m) => `Intento de interpretación ${m[1]}: salida estructurada inválida`],
  [/^Model turn failed during resolve$/, () => 'Falló una vuelta del modelo al resolver'],
  [/^Model turn (\d+): (\d+) tool call\(s\)$/, (m) => `Vuelta del modelo ${m[1]}: ${m[2]} llamada(s) a herramientas`],
  [/^Model turn (\d+): done$/, (m) => `Vuelta del modelo ${m[1]}: listo`],
  [/^Policies retrieved$/, () => 'Políticas recuperadas'],
  [/^Policy search unavailable$/, () => 'Búsqueda de políticas no disponible'],
  [/^No lookups performed$/, () => 'No se hicieron consultas'],
  [/^Validated against database$/, () => 'Validado contra la base de datos'],
  [/^Clarification limit reached$/, () => 'Se alcanzó el límite de aclaraciones'],
  [/^Validation found issues$/, () => 'La validación encontró problemas'],
  [/^Customer answered clarification$/, () => 'El cliente respondió la aclaración'],
  [/^Built proposal v(\d+): nothing fulfillable$/, (m) => `Propuesta v${m[1]} armada: no se puede cumplir nada`],
  [/^Built proposal v(\d+)$/, (m) => `Propuesta v${m[1]} armada`],
  [/^Human decision: (APPROVE|REJECT)$/, (m) => `Decisión humana: ${m[1] === 'APPROVE' ? 'APROBAR' : 'RECHAZAR'}`],
  [/^Proposal rejected; nothing written$/, () => 'Propuesta rechazada; no se escribió nada'],
  [/^Refused: no approval$/, () => 'Rechazado: no hay aprobación'],
  [/^Proposal is stale; rebuilding$/, () => 'La propuesta quedó desactualizada; se rearma'],
  [/^Persist refused$/, () => 'Se rechazó el guardado'],
  [/^Order not saved \(rolled back\)$/, () => 'Orden no guardada (se revirtió)'],
  [/^Order #(\d+) created$/, (m) => `Orden #${m[1]} creada`],
  [/^Policy decision: (APPROVE|REJECT)$/, (m) => `Decisión de la política: ${m[1] === 'APPROVE' ? 'APROBAR' : 'RECHAZAR'}`],
]

const DAYS: Record<string, string> = { Mon: 'lun', Tue: 'mar', Wed: 'mié', Thu: 'jue', Fri: 'vie', Sat: 'sáb', Sun: 'dom' }
const MONTHS: Record<string, string> = { Jan: 'ene', Feb: 'feb', Mar: 'mar', Apr: 'abr', May: 'may', Jun: 'jun', Jul: 'jul', Aug: 'ago', Sep: 'sep', Oct: 'oct', Nov: 'nov', Dec: 'dic' }
const dm = (dow: string, mon: string, day: string) => `${DAYS[dow] ?? dow} ${day} ${MONTHS[mon] ?? mon}`

const NOTES: Rule[] = [
  [/^Checked (\w{3}) (\w{3}) (\d{2}) ([\d:]+); cut-off (\w{3}) (\w{3}) (\d{2}) ([\d:]+) for delivery on (\w{3}) (\w{3}) (\d{2})\.$/, (m) =>
    `Revisado el ${dm(m[1], m[2], m[3])} ${m[4]}; límite el ${dm(m[5], m[6], m[7])} ${m[8]} para la entrega del ${dm(m[9], m[10], m[11])}.`],
  [/^This proposal has a shortage\.$/, () => 'Esta propuesta tiene un faltante.'],
]

const DETAILS: Rule[] = [
  [/^(\d+) issue\(s\), (\d+) warning\(s\)$/, (m) => `${m[1]} problema(s), ${m[2]} advertencia(s)`],
  [/^payable (.+), fingerprint (\w+)$/, (m) => `a pagar ${m[1]}, huella ${m[2]}`],
  [/^customer=(.+), (\d+) item\(s\), language=(\w+)$/, (m) => `cliente=${m[1]}, ${m[2]} ítem(s), idioma=${m[3]}`],
  [/^(.*) · (\d+) hit\(s\) · deterministic, informational$/, (m) => `${m[1]} · ${m[2]} coincidencia(s) · determinista, informativo`],
  [/^(.*) · (\d+) hit\(s\)$/, (m) => `${m[1]} · ${m[2]} coincidencia(s)`],
  [/^status=found$/, () => 'estado=encontrado'],
  [/^status=in_stock$/, () => 'estado=hay stock'],
  [/^status=partial$/, () => 'estado=parcial'],
  [/^status=out_of_stock$/, () => 'estado=sin stock'],
  [/^status=not_found$/, () => 'estado=no encontrado'],
  [/^status=ambiguous$/, () => 'estado=ambiguo'],
  [/^(\d+) characters$/, (m) => `${m[1]} caracteres`],
  [/^round (\d+)$/, (m) => `ronda ${m[1]}`],
  [/^proposal v(\d+)$/, (m) => `propuesta v${m[1]}`],
  [/^no order can be offered$/, () => 'no se puede ofrecer ninguna orden'],
  [/^total (.+); stock updated$/, (m) => `total ${m[1]}; stock actualizado`],
  [/^unknown tool$/, () => 'herramienta desconocida'],
  [/^autopilot policy; proposal v(\d+)$/, (m) => `política de autopiloto; propuesta v${m[1]}`],
]

const apply = (rules: Rule[], s: string): string => {
  if (getLang() !== 'es') return s
  for (const [re, f] of rules) {
    const m = s.match(re)
    if (m) return f(m)
  }
  return s
}

export const appliedText = (s: string) => apply(APPLIED, s)
export const traceTitle = (s: string) => apply(TITLES, s)
export const traceDetail = (s: string) => apply(DETAILS, s)

/** Policy cards: Spanish title/body by code (see policies.es.ts); the note is matched by pattern. */
export const policyTitle = (h: { code: string; title: string }) => (getLang() === 'es' ? (POLICIES_ES[h.code]?.title ?? h.title) : h.title)
export const policyBody = (h: { code: string; snippet: string }) => (getLang() === 'es' ? (POLICIES_ES[h.code]?.body ?? h.snippet) : h.snippet)
export const policyNote = (note: string) => apply(NOTES, note)

/** Localized API error: known codes (network, unreadable response) first; otherwise the backend's message. */
export function errorMessage(code: string | undefined, fallback: string): string {
  const key = code ? `err.${code}` : ''
  return key && has(key) ? t(key as Key) : fallback
}
