import { formatCount, formatDuration } from '../lib/format'
import type { Busy } from '../lib/panel'
import type { AgentResponse, EventKind } from '../types/api'

const KIND: Record<EventKind, { color: string; soft: string; label: string }> = {
  ai: { color: 'var(--ai)', soft: 'var(--aiSoft)', label: 'AI' },
  tool: { color: 'var(--tool)', soft: 'var(--toolSoft)', label: 'Tool' },
  deterministic: { color: 'var(--det)', soft: 'var(--detSoft)', label: 'Deterministic' },
  human: { color: 'var(--human)', soft: 'var(--humanSoft)', label: 'Human' },
}

const Legend = () => (
  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
    {(Object.keys(KIND) as EventKind[]).map((k) => (
      <span key={k} className={`tag tag-lg tag-${k}`}>{KIND[k].label}</span>
    ))}
  </div>
)

export function TracePanel({ response, busy }: { response: AgentResponse | null; busy: Busy }) {
  if (!response || (busy === 'run' || busy === 'clarify')) {
    return (
      <aside className="card area-c" aria-labelledby="trace-h" style={{ gap: 12 }}>
        <h2 id="trace-h" className="h-a">Execution trace</h2>
        {busy ? (
          <p className="sub">Events, latency and token usage appear when the run returns. Typical run: a few seconds; each pass (the first run and every clarification) stops at 10 tool calls or 4 tool-loop turns.</p>
        ) : (
          <>
            <p className="sub">Each step the agent takes appears here: AI interpretation, tool calls, deterministic checks and human decisions, with latency and token usage.</p>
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
        <h2 id="trace-h" className="h-a">Execution trace</h2>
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
                  <span style={{ fontSize: 13, fontWeight: 600 }}>{ev.title}</span>
                  <span className="num" style={{ fontSize: 12, color: 'var(--muted)', whiteSpace: 'nowrap' }}>
                    {ev.kind === 'human' && isLast && waiting ? 'waiting' : formatDuration(ev.duration_ms)}
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 4, flexWrap: 'wrap' }}>
                  <span className="tag" style={{ background: k.soft, color: k.color }}>{ev.kind === 'human' ? 'Human · LangGraph interrupt' : k.label}</span>
                  {ev.detail && <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', overflowWrap: 'anywhere' }}>{ev.detail}</span>}
                </div>
              </div>
            </li>
          )
        })}
      </ol>
      {response.events.length > 0 && (
        <div className="metrics">
          <div><div className="metric-l">Total latency</div><div className="metric-v">{formatDuration(m.total_duration_ms)}</div></div>
          <div><div className="metric-l">Tokens in / out</div><div className="metric-v">{formatCount(m.tokens_in)} / {formatCount(m.tokens_out)}</div></div>
          <div><div className="metric-l">Tool calls</div><div className="metric-v">{m.tool_calls} <small>max {m.tool_budget} per pass</small></div></div>
          <div><div className="metric-l">Model calls</div><div className="metric-v">{m.model_turns} <small>extraction + tool loop (max {m.turn_budget} per pass)</small></div></div>
        </div>
      )}
      <p className="small" style={{ fontSize: 11 }}>Shows decisions, tool calls and outcomes. Model reasoning is not displayed.</p>
    </aside>
  )
}
