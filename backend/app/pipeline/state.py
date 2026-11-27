"""State shared by every orchestrator (engine-neutral: no LangChain / LangGraph / Agents SDK imports).

Model-generated data (`extracted_request`, `tool_lookups`) is kept apart from authoritative data (`resolved_*`,
`order_proposal`) that is always re-read from the DB.
"""
from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, TypedDict

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.dates import system_today
from app.domain.schemas import (
    ApprovalDecision,
    ClarificationTurn,
    CustomerRecord,
    ErrorInfo,
    ExecutionEvent,
    ExecutionMetadata,
    ExecutionStatus,
    ExtractedPurchaseRequest,
    OrderProposal,
    OrderWarning,
    PartialResolution,
    PolicyHit,
    ResolvedOrderItem,
    ValidationIssue,
)

MAX_TOOL_CALLS = 10
MAX_MODEL_TURNS = 4
MAX_CLARIFICATION_ROUNDS = 3


class AgentState(TypedDict, total=False):
    execution_id: str
    original_message: str
    conversation_context: list[ClarificationTurn]
    language: str
    extracted_request: ExtractedPurchaseRequest | None  # model-generated
    messages: list[Any]  # tool-calling transcript (LangGraph engine only; not shown to users)
    tool_lookups: list[dict[str, Any]]  # what the model's tool calls returned (for disagreement logging)
    resolved_customer: CustomerRecord | None  # authoritative
    resolved_products: list[ResolvedOrderItem]  # authoritative
    policy_hits: list[PolicyHit]  # informational (never read by pricing/validation/approval)
    validation_errors: list[ValidationIssue]
    partial_resolution: PartialResolution | None  # what resolved while clarification is pending
    warnings: list[OrderWarning]
    clarification_question: str | None
    order_proposal: OrderProposal | None
    approval_decision: ApprovalDecision | None
    status: ExecutionStatus
    created_order_id: int | None
    execution_metadata: ExecutionMetadata
    error: ErrorInfo | None
    events: Annotated[list[ExecutionEvent], operator.add]


@dataclass
class PipelineDeps:
    session_factory: sessionmaker[Session]
    settings: Settings
    today: Callable[[], date] = system_today  # injectable clock (delivery-date resolution)
    now: Callable[[], datetime] = datetime.now  # injectable clock (policy cut-off evaluation)
    embeddings: Any | None = None  # None = policy search disabled
