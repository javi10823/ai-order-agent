import { useEffect, useState } from 'react'
import { api } from './api/client'
import { AppHeader, type Tab } from './components/AppHeader'
import { InboxView } from './components/InboxView'
import { OrdersView } from './components/OrdersView'
import { ProposalPanel } from './components/ProposalPanel'
import { RequestPanel } from './components/RequestPanel'
import { TracePanel } from './components/TracePanel'
import { useLang, t } from './i18n'
import { statusLabel } from './lib/panel'
import { useExecution, writeUrl } from './lib/useExecution'

const initialTab = (): Tab => {
  const t = new URLSearchParams(window.location.search).get('tab')
  return t === 'orders' || t === 'inbox' ? t : 'workspace'
}

export default function App() {
  const [tab, setTab] = useState<Tab>(initialTab)
  const [fakeLlm, setFakeLlm] = useState(false)
  const [openOrder, setOpenOrder] = useState<number | null>(null)
  useLang() // re-render the whole tree when the language changes
  const ex = useExecution()
  const { state } = ex

  useEffect(() => {
    api.health().then((h) => setFakeLlm(h.llm_mode === 'fake'), () => undefined)
  }, [])

  const go = (t: Tab) => {
    setTab(t)
    writeUrl({ tab: t })
  }

  const announce = state.busy ? t('announce.processing') : state.response ? t('announce.status', { status: statusLabel(state.response.status) }) : ''

  return (
    <div className="app">
      <AppHeader tab={tab} onTab={go} fakeLlm={fakeLlm} />
      <p className="sr-only" role="status" aria-live="polite">{announce}</p>
      {tab === 'inbox' ? (
        <InboxView
          onOpen={(id) => {
            go('workspace')
            writeUrl({ exe: id })
            void ex.restore(id)
          }}
        />
      ) : tab === 'orders' ? (
        <OrdersView initialId={openOrder} />
      ) : (
        <main className="main">
          <RequestPanel
            response={state.response}
            draft={state.draft}
            submitted={state.submitted}
            busy={state.busy}
            onDraft={ex.setDraft}
            onProcess={() => void ex.submit(state.draft)}
            onNew={() => ex.reset(false)}
          />
          <ProposalPanel
            state={state}
            onDecide={(d) => void ex.decide(d)}
            onClarify={(a) => void ex.clarify(a)}
            onNew={() => ex.reset(false)}
            onEdit={() => ex.reset(true)}
            onRetry={() => void ex.submit(state.submitted)}
            onDismissError={ex.dismissError}
            onViewOrders={(id) => {
              setOpenOrder(id)
              go('orders')
            }}
          />
          <TracePanel response={state.response} busy={state.busy} />
        </main>
      )}
    </div>
  )
}
