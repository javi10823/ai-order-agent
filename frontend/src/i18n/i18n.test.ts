import { afterEach, describe, expect, it } from 'vitest'
import { en } from './en'
import { es } from './es'
import { appliedText, issueText, traceDetail, traceTitle, warningText } from './backend'
import { getLang, setLang, t, tp } from './index'
import { formatMoney, formatPercent, pluralUnit } from '../lib/format'
import { statusLabel } from '../lib/panel'
import type { OrderWarning, ValidationIssue } from '../types/api'

afterEach(() => setLang('en'))

describe('catalogs', () => {
  it('Spanish defines exactly the English keys, with no empty strings', () => {
    expect(Object.keys(es).sort()).toEqual(Object.keys(en).sort())
    for (const [k, v] of Object.entries(es)) expect(v.trim(), k).not.toBe('')
  })
  it('every {param} in English also appears in Spanish', () => {
    // `units` (plural form of `unit`) is allowed in Spanish where English uses the singular `unit`
    const ph = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => (m[1] === 'units' ? 'unit' : m[1])).sort()
    for (const k of Object.keys(en) as (keyof typeof en)[]) expect(ph(es[k]), k).toEqual(ph(en[k]))
  })
})

describe('t / tp', () => {
  it('switches language and interpolates', () => {
    setLang('es')
    expect(getLang()).toBe('es')
    expect(t('approve.stale', { v: 2 })).toBe('Aprobar v2')
    setLang('en')
    expect(t('approve.stale', { v: 2 })).toBe('Approve v2')
  })
  it('plural by count', () => {
    setLang('es')
    expect(tp('orders.count', 1)).toBe('1 orden guardada')
    expect(tp('orders.count', 3)).toBe('3 órdenes guardadas')
  })
})

describe('formatting follows the language', () => {
  it('money, percent and units', () => {
    setLang('es')
    expect(formatMoney('1666.5')).toBe('$1.666,50')
    expect(formatPercent('12.50')).toBe('12,5%')
    expect(pluralUnit('box')).toBe('cajas')
    setLang('en')
    expect(formatMoney('1666.5')).toBe('$1,666.50')
    expect(pluralUnit('box')).toBe('boxes')
  })
  it('status labels', () => {
    setLang('es')
    expect(statusLabel('AWAITING_APPROVAL')).toBe('Esperando aprobación')
    expect(statusLabel('SOMETHING_NEW')).toBe('SOMETHING_NEW')
  })
})

describe('backend text', () => {
  const warn = (o: Partial<OrderWarning>): OrderWarning => ({ code: 'SHORTAGE', message: 'English fallback', ...o })
  const issue = (o: Partial<ValidationIssue>): ValidationIssue => ({ code: 'UNKNOWN_PRODUCT', message: 'English fallback', candidates: [], ...o })

  it('warnings use code + params in Spanish and fall back without params', () => {
    setLang('es')
    expect(warningText(warn({ params: { name: 'Etiopía', requested: 5, available: 2, short: 3 } }))).toBe('Etiopía: pedido 5, solo 2 disponibles (faltan 3)')
    expect(warningText(warn({}))).toBe('English fallback')
  })
  it('issues pick the right variant', () => {
    setLang('es')
    expect(issueText(issue({ code: 'UNKNOWN_CUSTOMER', params: { ref: '' } }))).toBe('No se identificó ningún cliente')
    expect(issueText(issue({ code: 'INVALID_QUANTITY', params: { ref: 'Brasil', value: 5, max: 1000, negative: 1 } }))).toContain('-5')
    expect(issueText(issue({ code: 'UNKNOWN_PRODUCT', params: { ref: 'Perú' } }))).toBe('No se encontró el producto “Perú”')
    expect(issueText(issue({ code: 'UNKNOWN_PRODUCT', params: { sku: 'X', currency: 'EUR', customer_currency: 'USD', kind: 'currency' } }))).toContain('EUR')
  })
  it('guardrail, trace titles and details translate in Spanish only', () => {
    setLang('es')
    expect(appliedText('10% from customer record')).toBe('10% de la ficha del cliente')
    expect(appliedText('$20.00 from catalog')).toBe('$20.00 del catálogo')
    expect(traceTitle('Model turn 2: 3 tool call(s)')).toBe('Vuelta del modelo 2: 3 llamada(s) a herramientas')
    expect(traceTitle('get_customer({"reference":"x"})')).toBe('get_customer({"reference":"x"})')
    expect(traceDetail('144 characters')).toBe('144 caracteres')
    setLang('en')
    expect(traceTitle('Input accepted')).toBe('Input accepted')
  })
})
