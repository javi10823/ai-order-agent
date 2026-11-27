import { ThemeToggle } from '../theme/ThemeToggle'
import { BoxLogo } from './icons'
import { t } from '../i18n'
import { LangToggle } from './LangToggle'

export type Tab = 'workspace' | 'inbox' | 'orders'

interface Props {
  tab: Tab
  onTab: (t: Tab) => void
  fakeLlm: boolean
}

export function AppHeader({ tab, onTab, fakeLlm }: Props) {
  return (
    <header className="hdr">
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div className="logo" aria-hidden="true">
          <BoxLogo size={18} />
        </div>
        <div>
          <div style={{ fontWeight: 600, fontSize: 15, letterSpacing: '-0.01em' }}>{t('app.name')}</div>
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('app.tagline')}</div>
        </div>
      </div>
      <nav aria-label={t('nav.main')} className="tabs">
        <button type="button" className="tab" aria-current={tab === 'workspace' ? 'page' : undefined} onClick={() => onTab('workspace')}>
          {t('nav.workspace')}
        </button>
        <button type="button" className="tab" aria-current={tab === 'inbox' ? 'page' : undefined} onClick={() => onTab('inbox')}>
          {t('nav.inbox')}
        </button>
        <button type="button" className="tab" aria-current={tab === 'orders' ? 'page' : undefined} onClick={() => onTab('orders')}>
          {t('nav.orders')}
        </button>
      </nav>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span className="chip">{fakeLlm ? t('chip.fake') : t('chip.demo')}</span>
        <LangToggle />
        <ThemeToggle />
      </div>
    </header>
  )
}
