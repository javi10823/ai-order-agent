import { ThemeToggle } from '../theme/ThemeToggle'
import { BoxLogo } from './icons'

export type Tab = 'workspace' | 'orders'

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
          <div style={{ fontWeight: 600, fontSize: 15, letterSpacing: '-0.01em' }}>AI Order Agent</div>
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>Intelligent order processing</div>
        </div>
      </div>
      <nav aria-label="Main" className="tabs">
        <button type="button" className="tab" aria-current={tab === 'workspace' ? 'page' : undefined} onClick={() => onTab('workspace')}>
          Workspace
        </button>
        <button type="button" className="tab" aria-current={tab === 'orders' ? 'page' : undefined} onClick={() => onTab('orders')}>
          Orders
        </button>
      </nav>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span className="chip">{fakeLlm ? 'Test mode · fake LLM' : 'Local demo · SQLite'}</span>
        <ThemeToggle />
      </div>
    </header>
  )
}
