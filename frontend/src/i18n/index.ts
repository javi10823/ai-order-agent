import { useSyncExternalStore } from 'react'
import { en, type Key } from './en'
import { es } from './es'

export type Lang = 'es' | 'en'
export type { Key }
export const LANGS: Lang[] = ['es', 'en']
export const LANG_NAME: Record<Lang, string> = { es: 'Español', en: 'English' }
const CATALOG: Record<Lang, Record<Key, string>> = { es, en }
const STORAGE_KEY = 'lang'

const read = (): Lang => {
  try {
    const v = globalThis.localStorage?.getItem(STORAGE_KEY)
    if (v === 'es' || v === 'en') return v
  } catch {
    /* storage unavailable: fall through to the default */
  }
  return 'es' // Spanish by default
}

let current: Lang = read()
const listeners = new Set<() => void>()

export const getLang = (): Lang => current

export function setLang(lang: Lang): void {
  current = lang
  try {
    globalThis.localStorage?.setItem(STORAGE_KEY, lang)
  } catch {
    /* ignore */
  }
  if (typeof document !== 'undefined') document.documentElement.lang = lang
  listeners.forEach((f) => f())
}

const subscribe = (f: () => void) => {
  listeners.add(f)
  return () => listeners.delete(f)
}

/** Subscribes the component to language changes (call it once near the root; children re-render with it). */
export const useLang = (): Lang => useSyncExternalStore(subscribe, getLang, getLang)

const interpolate = (s: string, params?: Record<string, string | number>) =>
  params ? s.replace(/\{(\w+)\}/g, (m, k: string) => (k in params ? String(params[k]) : m)) : s

/** Translate a key in the current language. Falls back to English, then to the key itself. */
export function t(key: Key, params?: Record<string, string | number>): string {
  return interpolate(CATALOG[current][key] ?? en[key] ?? key, params)
}

/** Plural: picks `${key}_one` for n === 1, else `${key}_other`; `{n}` is filled in automatically. */
export function tp(key: string, n: number, params?: Record<string, string | number>): string {
  const k = (n === 1 ? `${key}_one` : `${key}_other`) as Key
  return t(k, { n, ...params })
}

/** True when the catalog (either language) has this key; used for optional lookups by backend code. */
export const has = (key: string): key is Key => key in en

/** Locale tag for Intl formatting. */
export const intlLocale = (): string => (current === 'es' ? 'es-AR' : 'en-US')
