import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiFailure, api } from '../api/client'
import type { AgentResponse, DecisionKind, OrderProposal } from '../types/api'
import { isStale } from './diff'
import type { Busy } from './panel'
import { t } from '../i18n'

export interface ExecState {
  response: AgentResponse | null
  /** Text currently in the request textarea. */
  draft: string
  /** Message that started the current execution (read-only panel). */
  submitted: string
  busy: Busy
  error: ApiFailure | null
  /** Previous proposal when the backend re-issued a newer version (Stale screen). */
  stale: OrderProposal | null
  /** Latest proposal seen for this execution (kept for Completed / Rejected screens). */
  lastProposal: OrderProposal | null
}

const INITIAL: ExecState = {
  response: null,
  draft: '',
  submitted: '',
  busy: null,
  error: null,
  stale: null,
  lastProposal: null,
}

const asFailure = (e: unknown): ApiFailure =>
  e instanceof ApiFailure ? e : new ApiFailure(0, 'UNEXPECTED_ERROR', e instanceof Error ? e.message : t('err.UNEXPECTED_ERROR'), null, null)

/** Pulls the current proposal out of a 409 STALE_PROPOSAL body (shape per PLAN section 14: "returns current proposal"). */
export function proposalFromDetails(details: Record<string, unknown> | null): OrderProposal | null {
  if (!details) return null
  const candidates = [details.proposal, details.current_proposal, (details.response as Record<string, unknown> | undefined)?.proposal, details]
  for (const c of candidates) {
    if (c && typeof c === 'object' && 'proposal_id' in c && 'version' in c && 'items' in c) return c as OrderProposal
  }
  return null
}

function readExeFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get('exe')
}

export function writeUrl(params: { exe?: string | null; tab?: string | null }) {
  const url = new URL(window.location.href)
  if (params.exe !== undefined) {
    if (params.exe) url.searchParams.set('exe', params.exe)
    else url.searchParams.delete('exe')
  }
  if (params.tab !== undefined) {
    if (params.tab && params.tab !== 'workspace') url.searchParams.set('tab', params.tab)
    else url.searchParams.delete('tab')
  }
  window.history.replaceState(null, '', url)
}

export function useExecution() {
  const [state, setState] = useState<ExecState>(INITIAL)
  const stateRef = useRef(state)
  stateRef.current = state
  const busyRef = useRef(false) // hard guard against double submit, independent of render timing

  const apply = useCallback((response: AgentResponse, extra?: Partial<ExecState>) => {
    setState((s) => {
      const sameExe = s.response?.execution_id === response.execution_id
      const prev = sameExe ? s.lastProposal : null
      const next = response.proposal ?? null
      let stale = sameExe ? s.stale : null
      if (response.status !== 'AWAITING_APPROVAL') stale = null
      else if (isStale(prev, next)) stale = prev
      return {
        ...s,
        response,
        busy: null,
        error: null,
        stale,
        lastProposal: next ?? prev,
        ...extra,
      }
    })
    writeUrl({ exe: response.execution_id })
  }, [])

  const guard = useCallback(async (kind: Exclude<Busy, null>, fn: () => Promise<void>) => {
    if (busyRef.current) return
    busyRef.current = true
    setState((s) => ({ ...s, busy: kind, error: null }))
    try {
      await fn()
    } finally {
      busyRef.current = false
      setState((s) => (s.busy === kind ? { ...s, busy: null } : s))
    }
  }, [])

  const setDraft = useCallback((draft: string) => setState((s) => ({ ...s, draft })), [])

  const submit = useCallback(
    (message: string) =>
      guard('run', async () => {
        setState((s) => ({ ...s, submitted: message, response: null, stale: null, lastProposal: null }))
        writeUrl({ exe: null })
        try {
          apply(await api.run(message))
        } catch (e) {
          setState((s) => ({ ...s, error: asFailure(e), busy: null }))
        }
      }),
    [guard, apply],
  )

  const clarify = useCallback(
    (answer: string) =>
      guard('clarify', async () => {
        const id = stateRef.current.response?.execution_id
        if (!id) return
        try {
          apply(await api.clarify(id, answer))
        } catch (e) {
          setState((s) => ({ ...s, error: asFailure(e), busy: null }))
        }
      }),
    [guard, apply],
  )

  const decide = useCallback(
    (decision: DecisionKind) =>
      guard('decision', async () => {
        const cur = stateRef.current
        const proposal = cur.response?.proposal
        if (!cur.response || cur.response.status !== 'AWAITING_APPROVAL' || !proposal) return
        try {
          apply(await api.decide(cur.response.execution_id, decision, proposal.proposal_id, proposal.version))
        } catch (e) {
          const f = asFailure(e)
          if (f.status === 409 && f.code === 'STALE_PROPOSAL') {
            const fresh = proposalFromDetails(f.details)
            try {
              const r = fresh
                ? ({ ...cur.response, status: 'AWAITING_APPROVAL', proposal: fresh } as AgentResponse)
                : await api.get(cur.response.execution_id)
              apply(r)
              return
            } catch (e2) {
              setState((s) => ({ ...s, error: asFailure(e2), busy: null }))
              return
            }
          }
          setState((s) => ({ ...s, error: f, busy: null }))
          if (f.status === 409) {
            // wrong state: resync from the checkpoint but keep the error visible
            try {
              apply(await api.get(cur.response.execution_id), { error: f })
            } catch {
              /* keep the original error */
            }
          }
        }
      }),
    [guard, apply],
  )

  const restore = useCallback(
    (id: string) =>
      guard('run', async () => {
        try {
          const r = await api.get(id)
          apply(r, { submitted: r.original_message ?? '', draft: r.original_message ?? '' })
        } catch (e) {
          writeUrl({ exe: null })
          setState((s) => ({ ...s, error: asFailure(e), busy: null }))
        }
      }),
    [guard, apply],
  )

  /** New request (clears text) or edit request (keeps the text). */
  const reset = useCallback((keepText: boolean) => {
    writeUrl({ exe: null })
    setState((s) => ({ ...INITIAL, draft: keepText ? (s.submitted || s.draft) : '' }))
  }, [])

  const dismissError = useCallback(() => setState((s) => ({ ...s, error: null })), [])

  useEffect(() => {
    const id = readExeFromUrl()
    if (id) void restore(id)
  }, [restore])

  return { state, setDraft, submit, clarify, decide, restore, reset, dismissError }
}
