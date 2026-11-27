import { LANGS, LANG_NAME, getLang, setLang, t, type Lang } from '../i18n'

/** ES / EN switch. The choice is persisted in localStorage; Spanish is the default. */
export function LangToggle() {
  const current = getLang()
  return (
    <div role="group" aria-label={t('lang.label')} className="tabs" style={{ padding: 2 }}>
      {LANGS.map((l: Lang) => (
        <button
          key={l}
          type="button"
          className="tab"
          lang={l}
          aria-pressed={l === current}
          aria-current={l === current ? 'true' : undefined}
          aria-label={l === current ? LANG_NAME[l] : t('lang.switchTo', { name: LANG_NAME[l] })}
          title={LANG_NAME[l]}
          style={{ minWidth: 40, padding: '0 10px' }}
          onClick={() => setLang(l)}
        >
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  )
}
