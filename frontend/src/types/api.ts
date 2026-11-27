// Mirrors backend/app/domain/schemas.py. Money values are decimal STRINGS ("666.00"); never parse them for math.

export type ExecutionStatus =
  | 'RECEIVED'
  | 'PROCESSING'
  | 'NEEDS_CLARIFICATION'
  | 'AWAITING_APPROVAL'
  | 'COMPLETED'
  | 'REJECTED'
  | 'FAILED'

export type IssueCode =
  | 'UNKNOWN_CUSTOMER'
  | 'AMBIGUOUS_CUSTOMER'
  | 'INACTIVE_CUSTOMER'
  | 'UNKNOWN_PRODUCT'
  | 'AMBIGUOUS_PRODUCT'
  | 'MISSING_QUANTITY'
  | 'INVALID_QUANTITY'
  | 'UNSUPPORTED_UNIT'
  | 'NO_ITEMS'

export type WarningCode =
  | 'SHORTAGE'
  | 'OUT_OF_STOCK'
  | 'IGNORED_DISCOUNT_REQUEST'
  | 'IGNORED_PRICE_REQUEST'
  | 'IGNORED_APPROVAL_CLAIM'
  | 'STOCK_CHANGED'
  | 'PRICE_CHANGED'
  | 'DISCOUNT_CHANGED'
  | 'DELIVERY_DATE_UNRESOLVED'

/** A catalog record a reference could mean (clarification chip). Products have product_id, customers customer_id. */
export interface IssueCandidate {
  product_id?: number | null
  customer_id?: number | null
  name: string
  sku?: string | null
  unit_price?: string | null
  currency?: string | null
  available?: number | null
}

export interface ValidationIssue {
  code: IssueCode
  message: string
  item_ref?: string | null
  params?: Record<string, string | number>
  candidates: IssueCandidate[]
}

export interface OrderWarning {
  code: WarningCode | string
  message: string // full sentence (logs / trace)
  item_ref?: string | null
  params?: Record<string, string | number>
  module?: string | null
  // IGNORED_* only: the three Guardrail columns
  requested?: string | null
  applied?: string | null
  enforced_by?: string | null
}

export interface PartialCustomer {
  id: number
  name: string
  discount_percentage: string
}

export interface PartialItem {
  reference: string
  product_id: number
  sku: string
  product_name: string
  quantity: number
}

/** "Resolved so far" while an execution needs clarification. */
export interface PartialResolution {
  customer: PartialCustomer | null
  items: PartialItem[]
}

export interface ResolvedOrderItem {
  product_id: number
  sku: string
  product_name: string
  unit_of_measure: string
  requested_quantity: number
  available_quantity: number
  fulfillable_quantity: number
  shortage_quantity: number
  unit_price: string
  line_total: string
  requested_line_total: string
  currency: string
}

export interface OrderProposal {
  proposal_id: string
  execution_id: string
  version: number
  fingerprint: string
  customer_id: number
  customer_name: string
  items: ResolvedOrderItem[]
  requested_subtotal: string
  requested_discount: string
  requested_total: string
  fulfillable_subtotal: string
  discount_percentage: string
  discount_amount: string
  final_payable_amount: string
  currency: string
  warnings: OrderWarning[]
  requested_delivery_date?: string | null // resolved by the backend (domain/dates.py)
  requested_delivery_text?: string | null // as written, e.g. "el viernes"
  customer_notes?: string | null
  requires_approval: true
  is_partial: boolean
}

export type EventKind = 'ai' | 'tool' | 'deterministic' | 'human'

export interface ExecutionEvent {
  seq: number
  node: string
  kind: EventKind
  title: string
  detail?: string | null
  started_at: string
  duration_ms: number
  tokens_in?: number | null
  tokens_out?: number | null
}

export interface ExecutionMetrics {
  total_duration_ms: number
  tokens_in: number
  tokens_out: number
  tool_calls: number
  model_turns: number
  tool_budget: number
  turn_budget: number
  clarification_rounds: number
}

export interface ErrorInfo {
  code: string
  message: string
  details?: Record<string, unknown> | null
}

export interface OrderItemOut {
  product_id: number
  sku: string
  product_name: string
  requested_quantity: number
  fulfilled_quantity: number
  shortage_quantity: number
  unit_price: string
  line_total: string
}

export interface OrderOut {
  id: number
  execution_id: string
  customer_id: number
  customer_name: string
  subtotal: string
  discount_percentage: string
  discount_amount: string
  total: string
  currency: string
  status: string
  requested_delivery_date?: string | null
  notes?: string | null
  approved_by?: 'operator' | 'autopilot' | string
  created_at: string
  items: OrderItemOut[]
}

/** M4 (RAG): informational only. `status` is computed by backend code, never by a model. */
export type PolicyStatus = 'on_time' | 'late' | 'applies' | 'info'

export interface PolicyHit {
  code: string
  title: string
  snippet: string
  distance: number
  status: PolicyStatus
  note?: string | null
}

export interface AgentResponse {
  execution_id: string
  status: ExecutionStatus
  message: string
  language?: 'en' | 'es' | null
  has_image?: boolean // the order arrived as a photo: GET /api/agent/{id}/image
  original_message?: string | null
  clarification_question?: string | null
  validation_issues: ValidationIssue[]
  partial_resolution?: PartialResolution | null
  proposal?: OrderProposal | null
  order?: OrderOut | null
  events: ExecutionEvent[]
  metrics: ExecutionMetrics
  error?: ErrorInfo | null
  policy_hits?: PolicyHit[] // M4; empty/absent -> the policies block is not rendered
}

export interface HealthResponse {
  status: string
  db: string
  checkpoints: string
  llm_configured: boolean
  tracing: boolean
  llm_mode?: string // "openai" | "fake"
  engine?: string // "langgraph" | "openai-agents"
  autopilot?: boolean
}

export type DecisionKind = 'APPROVE' | 'REJECT'

export interface ErrorResponse {
  error: { code: string; message: string; details?: Record<string, unknown> | null; correlation_id?: string | null }
}

// ---- Shortage recovery (advisory) ------------------------------------------------------
export interface RestockOption {
  eta: string
  quantity: number
  reference?: string | null
  covers_shortage: boolean
  ship_now_quantity: number
  ship_later_quantity: number
}
export interface SubstituteOption {
  product_id: number
  sku: string
  name: string
  unit_price: string
  currency: string
  available: number
  price_delta_percent: string
  shared_aliases: string[]
  quantity: number
  estimated_total: string
}
export interface RecoveryLine {
  product_id: number
  sku: string
  product_name: string
  requested: number
  fulfillable: number
  shortage: number
  restock?: RestockOption | null
  substitutes: SubstituteOption[]
}
export interface RecoveryPlan {
  execution_id: string
  proposal_id: string
  proposal_version: number
  currency: string
  lines: RecoveryLine[]
  at_risk_value: string
}
export interface ReplyDraft {
  subject: string
  body: string
  language: 'en' | 'es'
  source: 'model' | 'template'
}
export interface RecoveryResponse {
  plan: RecoveryPlan
  draft: ReplyDraft
}

// ---- Inbox autopilot -------------------------------------------------------------------
export type InboxState =
  | 'QUEUED'
  | 'PROCESSING'
  | 'AUTO_APPROVED'
  | 'NEEDS_REVIEW'
  | 'NEEDS_CLARIFICATION'
  | 'FAILED'
  | 'COMPLETED'
  | 'REJECTED'
  | 'ERROR'
export interface InboxItem {
  id: number
  source: string
  sender: string
  preview: string
  received_at: string
  state: InboxState
  reasons: string[]
  risk: number
  execution_id?: string | null
  customer_name?: string | null
  total?: string | null
  currency?: string | null
  order_id?: number | null
  processing_ms?: number | null
  attachment?: string | null
}
export interface InboxStats {
  total: number
  processing: number
  auto_approved: number
  needs_review: number
  needs_clarification: number
  failed: number
  approved_by_person: number
  auto_rate_percent: number
  minutes_saved: number
  assumed_minutes_per_order: number
  autopilot_enabled: boolean
}
export interface InboxView {
  items: InboxItem[]
  stats: InboxStats
}
