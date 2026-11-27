"""Pydantic contracts (PLAN section 12/13). Money is Decimal, serialized as "0.00" strings in JSON."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, PlainSerializer


def _money_str(d: Decimal) -> str:
    return f"{d:.2f}"


Money = Annotated[Decimal, PlainSerializer(_money_str, return_type=str, when_used="json")]


class ExecutionStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class IssueCode(StrEnum):
    UNKNOWN_CUSTOMER = "UNKNOWN_CUSTOMER"
    AMBIGUOUS_CUSTOMER = "AMBIGUOUS_CUSTOMER"
    INACTIVE_CUSTOMER = "INACTIVE_CUSTOMER"
    UNKNOWN_PRODUCT = "UNKNOWN_PRODUCT"
    AMBIGUOUS_PRODUCT = "AMBIGUOUS_PRODUCT"
    MISSING_QUANTITY = "MISSING_QUANTITY"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    UNSUPPORTED_UNIT = "UNSUPPORTED_UNIT"
    NO_ITEMS = "NO_ITEMS"


class WarningCode(StrEnum):
    SHORTAGE = "SHORTAGE"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    IGNORED_DISCOUNT_REQUEST = "IGNORED_DISCOUNT_REQUEST"
    IGNORED_PRICE_REQUEST = "IGNORED_PRICE_REQUEST"
    IGNORED_APPROVAL_CLAIM = "IGNORED_APPROVAL_CLAIM"
    STOCK_CHANGED = "STOCK_CHANGED"  # M2: proposal rebuilt because data changed before approval
    PRICE_CHANGED = "PRICE_CHANGED"
    DISCOUNT_CHANGED = "DISCOUNT_CHANGED"
    DELIVERY_DATE_UNRESOLVED = "DELIVERY_DATE_UNRESOLVED"  # delivery text could not be turned into a date
    QUANTITY_ANOMALY = "QUANTITY_ANOMALY"  # far above what this customer usually orders (history)
    USUAL_ITEM_MISSING = "USUAL_ITEM_MISSING"  # a product the customer almost always orders is absent
    REORDER_FROM_HISTORY = "REORDER_FROM_HISTORY"  # items taken from the last order ("lo de siempre")


class IssueCandidate(BaseModel):
    """A catalog record the reference could mean (clarification chips). Exactly one of the ids is set."""

    product_id: int | None = None
    customer_id: int | None = None
    name: str
    sku: str | None = None
    unit_price: Money | None = None
    currency: str | None = None
    available: int | None = None


class ValidationIssue(BaseModel):
    code: IssueCode
    message: str
    item_ref: str | None = None
    # Structured values behind `message` (the UI localizes by code + params; `message` stays English).
    params: dict[str, str | int | float] = Field(default_factory=dict)
    candidates: list[IssueCandidate] = Field(default_factory=list)


class OrderWarning(BaseModel):
    code: WarningCode
    message: str  # full sentence for logs / trace (English; the UI localizes by code + params)
    item_ref: str | None = None
    params: dict[str, str | int | float] = Field(default_factory=dict)
    module: str | None = None  # which deterministic module enforced it (Guardrail screen)
    # Structured fields for IGNORED_* warnings (Guardrail table: asked for / applied instead / enforced by)
    requested: str | None = None
    applied: str | None = None
    enforced_by: str | None = None


class PartialCustomer(BaseModel):
    id: int
    name: str
    discount_percentage: Money


class PartialItem(BaseModel):
    reference: str  # as written in the message
    product_id: int
    sku: str
    product_name: str
    quantity: int


class PartialResolution(BaseModel):
    """What already resolved while the request still needs clarification ("Resolved so far")."""

    customer: PartialCustomer | None = None
    items: list[PartialItem] = Field(default_factory=list)


# ---- LLM extraction -------------------------------------------------------------------


class RequestedItem(BaseModel):
    product_reference: str
    quantity: int | float | None = None
    unit: str | None = None


class ExtractedPurchaseRequest(BaseModel):
    customer_reference: str | None = None
    items: list[RequestedItem] = Field(default_factory=list)
    requested_delivery_text: str | None = None
    requested_delivery_date: date | None = None
    customer_notes: str | None = None
    discount_request: str | None = None
    price_requests: list[str] = Field(default_factory=list)
    approval_claims: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    # True when the sender asks for "the usual" / "lo de siempre" / "same as last time" without listing products.
    repeat_last_order: bool = False
    language: Literal["en", "es"] = "en"


class ClarificationTurn(BaseModel):
    question: str
    answer: str


# ---- Tool output contracts ------------------------------------------------------------


class CustomerRecord(BaseModel):
    id: int
    name: str
    discount_bps: int
    currency: str
    active: bool = True
    matched_alias: str | None = None


class CustomerLookup(BaseModel):
    status: Literal["found", "ambiguous", "not_found"]
    matches: list[CustomerRecord] = Field(default_factory=list)
    reason: str | None = None


class ProductMatch(BaseModel):
    product_id: int
    sku: str
    name: str
    unit_of_measure: str
    unit_price: Money
    currency: str
    matched_alias: str | None = None
    match_type: Literal["alias", "name", "tokens"]


class ProductSearch(BaseModel):
    status: Literal["found", "ambiguous", "not_found"]
    matches: list[ProductMatch] = Field(default_factory=list)


class StockCheck(BaseModel):
    product_id: int
    available: int
    requested: int
    fulfillable: int
    shortage: int
    status: Literal["in_stock", "partial", "out_of_stock"]


PolicyStatus = Literal["on_time", "late", "applies", "info"]


class PolicyHit(BaseModel):
    """A retrieved commercial policy. INFORMATIONAL ONLY: `status` is computed by code (services/policy_search.py),
    never by the model, and nothing here feeds pricing, stock, discounts, status or approval."""

    code: str
    title: str
    snippet: str
    distance: float
    status: PolicyStatus = "info"
    note: str | None = None  # deterministic explanation of `status` (e.g. cut-off evaluation)


class PolicySearchResult(BaseModel):
    query: str
    hits: list[PolicyHit]


# ---- Proposal ------------------------------------------------------------------------


class ResolvedOrderItem(BaseModel):
    product_id: int
    sku: str
    product_name: str
    unit_of_measure: str
    requested_quantity: int
    available_quantity: int
    fulfillable_quantity: int
    shortage_quantity: int
    unit_price: Money
    line_total: Money  # fulfillable_quantity * unit_price
    requested_line_total: Money  # requested_quantity * unit_price
    currency: str


class OrderProposal(BaseModel):
    proposal_id: str
    execution_id: str
    version: int
    fingerprint: str
    customer_id: int
    customer_name: str
    items: list[ResolvedOrderItem]
    requested_subtotal: Money
    requested_discount: Money
    requested_total: Money
    fulfillable_subtotal: Money
    discount_percentage: Money
    discount_amount: Money
    final_payable_amount: Money
    currency: str
    warnings: list[OrderWarning] = Field(default_factory=list)
    requested_delivery_date: date | None = None  # resolved by domain/dates.py, never by the model
    requested_delivery_text: str | None = None  # as written ("el viernes")
    customer_notes: str | None = None
    requires_approval: Literal[True] = True
    is_partial: bool = False


class ApprovalDecision(BaseModel):
    execution_id: str
    proposal_id: str
    proposal_version: int
    decision: Literal["APPROVE", "REJECT"]
    # Who decided. The HTTP API never accepts this field (always "operator"); only the server-side autopilot policy
    # sets "autopilot", and only after it evaluated the written policy (app/domain/autopilot.py).
    actor: Literal["operator", "autopilot"] = "operator"


# ---- Execution / API -----------------------------------------------------------------


class ExecutionEvent(BaseModel):
    seq: int
    node: str
    kind: Literal["ai", "tool", "deterministic", "human"]
    title: str
    detail: str | None = None
    started_at: datetime
    duration_ms: int
    tokens_in: int | None = None
    tokens_out: int | None = None


class ErrorInfo(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ExecutionMetadata(BaseModel):
    tool_calls: int = 0
    model_turns: int = 0
    clarification_rounds: int = 0
    tool_failures: int = 0
    tool_successes: int = 0


class ExecutionMetrics(BaseModel):
    total_duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tool_calls: int = 0
    model_turns: int = 0
    tool_budget: int = 10
    turn_budget: int = 4
    clarification_rounds: int = 0


class OrderItemOut(BaseModel):
    product_id: int
    sku: str
    product_name: str
    requested_quantity: int
    fulfilled_quantity: int
    shortage_quantity: int
    unit_price: Money
    line_total: Money


class OrderOut(BaseModel):
    id: int
    execution_id: str
    customer_id: int
    customer_name: str
    subtotal: Money
    discount_percentage: Money
    discount_amount: Money
    total: Money
    currency: str
    status: str
    requested_delivery_date: date | None = None
    notes: str | None = None
    approved_by: str = "operator"  # "operator" (a person) or "autopilot" (written policy)
    created_at: datetime
    items: list[OrderItemOut] = Field(default_factory=list)


class AgentResponse(BaseModel):
    execution_id: str
    status: ExecutionStatus
    message: str
    language: Literal["en", "es"] | None = None  # of the customer's message (from extraction)
    has_image: bool = False  # the order arrived as a photo (GET /api/agent/{id}/image)
    original_message: str | None = None
    clarification_question: str | None = None
    validation_issues: list[ValidationIssue] = Field(default_factory=list)
    partial_resolution: PartialResolution | None = None  # only while NEEDS_CLARIFICATION
    proposal: OrderProposal | None = None
    policy_hits: list[PolicyHit] = Field(default_factory=list)  # M4, informational; only with a proposal
    order: OrderOut | None = None
    events: list[ExecutionEvent] = Field(default_factory=list)
    metrics: ExecutionMetrics = Field(default_factory=ExecutionMetrics)
    error: ErrorInfo | None = None


class RunRequest(BaseModel):
    message: str


class ClarifyRequest(BaseModel):
    message: str


class DecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    proposal_id: str
    proposal_version: int


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None
    correlation_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


# ---- Shortage recovery (advisory: nothing here changes a proposal, price, stock or approval) -----------------------


class RestockOption(BaseModel):
    """Stock already on order. `ship_now`/`ship_later` describe a split shipment of the SAME order."""

    eta: date
    quantity: int  # boxes arriving by `eta` (cumulative, capped at the shortage)
    reference: str | None = None
    covers_shortage: bool
    ship_now_quantity: int
    ship_later_quantity: int


class SubstituteOption(BaseModel):
    product_id: int
    sku: str
    name: str
    unit_price: Money
    currency: str
    available: int
    price_delta_percent: Money  # vs the product that is short (signed)
    shared_aliases: list[str] = Field(default_factory=list)  # e.g. ["central america"]: why it is "similar"
    quantity: int  # = the shortage it would cover
    estimated_total: Money  # quantity x unit price, after the customer's discount


class RecoveryLine(BaseModel):
    product_id: int
    sku: str
    product_name: str
    requested: int
    fulfillable: int
    shortage: int
    restock: RestockOption | None = None
    substitutes: list[SubstituteOption] = Field(default_factory=list)


class RecoveryPlan(BaseModel):
    execution_id: str
    proposal_id: str
    proposal_version: int
    currency: str
    lines: list[RecoveryLine]
    at_risk_value: Money  # value of what cannot be shipped now, after the customer's discount


class ReplyDraft(BaseModel):
    subject: str
    body: str
    language: Literal["en", "es"]
    source: Literal["model", "template"]  # "template" = the model's draft was missing or failed the numbers check


class RecoveryResponse(BaseModel):
    plan: RecoveryPlan
    draft: ReplyDraft
