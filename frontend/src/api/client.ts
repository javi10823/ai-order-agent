import type { AgentResponse, DecisionKind, ErrorResponse, HealthResponse, InboxView, OrderOut, RecoveryResponse } from '../types/api'
import { t } from '../i18n'

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

/** Typed failure built from the backend ErrorResponse (or a network/parse problem). */
export class ApiFailure extends Error {
  status: number
  code: string
  details: Record<string, unknown> | null
  correlationId: string | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> | null,
    correlationId: string | null,
  ) {
    super(message)
    this.name = 'ApiFailure'
    this.status = status
    this.code = code
    this.details = details
    this.correlationId = correlationId
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch {
    throw new ApiFailure(0, 'NETWORK_ERROR', t('err.NETWORK_ERROR'), null, null)
  }
  const headerCid = res.headers.get('X-Correlation-ID')
  let body: unknown = null
  const text = await res.text()
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      body = null
    }
  }
  if (!res.ok) {
    const err = (body as ErrorResponse | null)?.error
    throw new ApiFailure(
      res.status,
      err?.code ?? 'HTTP_ERROR',
      err?.message ?? `Request failed (${res.status})`,
      err?.details ?? null,
      err?.correlation_id ?? headerCid,
    )
  }
  if (body === null) throw new ApiFailure(res.status, 'INVALID_RESPONSE', t('err.INVALID_RESPONSE'), null, headerCid)
  return body as T
}

const post = (payload: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(payload) })

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  run: (message: string) => request<AgentResponse>('/api/agent/run', post({ message })),
  clarify: (id: string, message: string) =>
    request<AgentResponse>(`/api/agent/${encodeURIComponent(id)}/clarify`, post({ message })),
  decide: (id: string, decision: DecisionKind, proposalId: string, proposalVersion: number) =>
    request<AgentResponse>(`/api/agent/${encodeURIComponent(id)}/decision`, post({
      decision,
      proposal_id: proposalId,
      proposal_version: proposalVersion,
    })),
  get: (id: string) => request<AgentResponse>(`/api/agent/${encodeURIComponent(id)}`),
  orders: async (): Promise<OrderOut[]> => {
    const r = await request<OrderOut[] | { orders: OrderOut[] }>('/api/orders')
    return Array.isArray(r) ? r : (r.orders ?? [])
  },
  order: (id: number | string) => request<OrderOut>(`/api/orders/${encodeURIComponent(String(id))}`),
  recovery: (id: string) => request<RecoveryResponse>(`/api/agent/${encodeURIComponent(id)}/recovery`, { method: 'POST' }),
  inbox: () => request<InboxView>('/api/inbox'),
  inboxDemo: () => request<{ queued: number }>('/api/inbox/demo', { method: 'POST' }),
  inboxClear: () => request<{ deleted: number }>('/api/inbox/clear', { method: 'POST' }),
  inboxUpload: async (file: File, sender: string): Promise<{ id: number }> => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('sender', sender)
    fd.append('source', 'whatsapp')
    let res: Response
    try {
      res = await fetch(`${BASE}/api/inbox/messages/upload`, { method: 'POST', body: fd })
    } catch {
      throw new ApiFailure(0, 'NETWORK_ERROR', t('err.NETWORK_ERROR'), null, null)
    }
    const body = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string; correlation_id?: string } } | null
    if (!res.ok) throw new ApiFailure(res.status, body?.error?.code ?? 'HTTP_ERROR', body?.error?.message ?? `Request failed (${res.status})`, null, body?.error?.correlation_id ?? null)
    return body as unknown as { id: number }
  },
}
