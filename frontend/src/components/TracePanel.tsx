import { formatCount, formatDuration } from '../lib/format'
import type { Busy } from '../lib/panel'
import type { AgentResponse, EventKind } from '../types/api'
import { t, type Key } from '../i18n'
import { traceDetail, traceTitle } from '../i18n/backend'

const KIND: Record<EventKind, { color: string; soft: string; label: Key }> = {
  ai: { color: 'var(--ai)', soft: 'var(--aiSoft)', label: 'trace.kind.ai' },
  tool: { color: 'var(--tool)', soft: 'var(--toolSoft)', label: 'trace.kind.tool' },
  deterministic: { color: 'var(--det)', soft: 'var(--detSoft)', label: 'trace.kind.deterministic' },
  human: { color: 'var(--human)', soft: 'var(--humanSoft)', label: 'trace.kind.human' },
}

const Legend = () => (
  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
    {(Object.keys(KIND) as EventKind[]).map((k) => (
      <span key={k} className={`tag tag-lg tag-${k}`}>{t(KIND[k].label)}</span>
    ))}
  </div>
)

export function TracePanel({ response, busy }: { response: AgentResponse | null; busy: Busy }) {
  if (!response || (busy === 'run' || busy === 'clarify')) {
    return (
      <aside className="card area-c" aria-labelledby="trace-h" style={{ gap: 12 }}>
        <h2 id="trace-h" className="h-a">{t('trace.title')}</h2>
        {busy ? (
          <p className="sub">{t('trace.busy')}</p>
        ) : (
          <>
            <p className="sub">{t('trace.idle')}</p>
            <div style={{ marginTop: 4 }}><Legend /></div>
          </>
        )}
      </aside>
    )
  }
  const waiting = response.status === 'AWAITING_APPROVAL' || response.status === 'NEEDS_CLARIFICATION'
  const m = response.metrics
  return (
    <aside className="card area-c" aria-labelledby="trace-h">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
        <h2 id="trace-h" className="h-a">{t('trace.title')}</h2>
        <span className="mono small" style={{ overflowWrap: 'anywhere', textAlign: 'right' }}>{response.execution_id}</span>
      </div>
      <Legend />
      <ol className="tl" style={{ margin: 0 }}>
        {response.events.map((ev, i) => {
          const k = KIND[ev.kind] ?? KIND.deterministic
          const isLast = i === response.events.length - 1
          return (
            <li key={ev.seq}>
              <div className="rail" aria-hidden="true">
                <span className="node" style={{ background: k.color, boxShadow: `0 0 0 3px ${k.soft}` }} />
                <span className="line" />
              </div>
              <div style={{ flex: 1, minWidth: 0, paddingBottom: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>{traceTitle(ev.title)}</span>
                  <span className="num" style={{ fontSize: 12, color: 'var(--muted)', whiteSpace: 'nowrap' }}>
                    {ev.kind === 'human' && isLast && waiting ? t('trace.waiting') : formatDuration(ev.duration_ms)}
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 4, flexWrap: 'wrap' }}>
                  <span className="tag" style={{ background: k.soft, color: k.color }}>{ev.kind === 'human' ? t('trace.humanInterrupt') : t(k.label)}</span>
                  {ev.detail && <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', overflowWrap: 'anywhere' }}>{traceDetail(ev.detail)}</span>}
                </div>
              </div>
            </li>
          )
        })}
      </ol>
      {response.events.length > 0 && (
        <div className="metrics">
          <div><div className="metric-l">{t('trace.totalLatency')}</div><div className="metric-v">{formatDuration(m.total_duration_ms)}</div></div>
          <div><div className="metric-l">{t('trace.tokens')}</div><div className="metric-v">{formatCount(m.tokens_in)} / {formatCount(m.tokens_out)}</div></div>
          <div><div className="metric-l">{t('trace.toolCalls')}</div><div className="metric-v">{m.tool_calls} <small>{t('trace.maxPerPass', { n: m.tool_budget })}</small></div></div>
          <div><div className="metric-l">{t('trace.modelCalls')}</div><div className="metric-v">{m.model_turns} <small>{t('trace.modelCallsNote', { n: m.turn_budget })}</small></div></div>
        </div>
      )}
      <p className="small" style={{ fontSize: 11 }}>{t('trace.footer')}</p>
    </aside>
  )
}
