"""Engine-neutral outcome mapping: public exceptions and the AgentState -> AgentResponse translation."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.domain.schemas import AgentResponse, ErrorInfo, ExecutionMetrics, ExecutionStatus
from app.pipeline.state import MAX_MODEL_TURNS, MAX_TOOL_CALLS
from app.services import order_service


class ExecutionNotFound(Exception):
    pass


class InvalidState(Exception):
    def __init__(self, message: str, status: ExecutionStatus | None = None):
        super().__init__(message)
        self.status = status


class StaleDecision(Exception):
    """The client's proposal id/version is not the current one (-> 409 STALE_PROPOSAL)."""

    def __init__(self, response: AgentResponse):
        super().__init__("stale proposal")
        self.response = response



def to_response(session_factory: sessionmaker[Session], v: dict[str, Any]) -> AgentResponse:
    status: ExecutionStatus = v.get("status", ExecutionStatus.RECEIVED)
    events = list(v.get("events", []))
    meta = v.get("execution_metadata")
    metrics = ExecutionMetrics(
        total_duration_ms=sum(e.duration_ms for e in events),
        tokens_in=sum(e.tokens_in or 0 for e in events),
        tokens_out=sum(e.tokens_out or 0 for e in events),
        tool_calls=meta.tool_calls if meta else 0,
        model_turns=meta.model_turns if meta else 0,
        tool_budget=MAX_TOOL_CALLS,
        turn_budget=MAX_MODEL_TURNS,
        clarification_rounds=meta.clarification_rounds if meta else 0,
    )
    proposal = v.get("order_proposal")
    if status not in (
        ExecutionStatus.AWAITING_APPROVAL,
        ExecutionStatus.REJECTED,
        ExecutionStatus.COMPLETED,
        ExecutionStatus.FAILED,
    ):
        proposal = None
    order = None
    if status == ExecutionStatus.COMPLETED and v.get("created_order_id"):
        order = order_service.get_order(session_factory, v["created_order_id"])
    error = v.get("error")
    question = v.get("clarification_question") if status == ExecutionStatus.NEEDS_CLARIFICATION else None
    return AgentResponse(
        execution_id=v["execution_id"],
        status=status,
        language=v.get("language") if v.get("language") in ("en", "es") else None,
        has_image=bool(v.get("image_data_url")),
        message=_message(status, proposal, question, error, order),
        original_message=v.get("original_message"),
        clarification_question=question,
        validation_issues=v.get("validation_errors", []) if status == ExecutionStatus.NEEDS_CLARIFICATION else [],
        partial_resolution=v.get("partial_resolution") if status == ExecutionStatus.NEEDS_CLARIFICATION else None,
        proposal=proposal,
        policy_hits=list(v.get("policy_hits") or []) if proposal is not None else [],
        order=order,
        events=events,
        metrics=metrics,
        error=error,
    )




def _message(status: ExecutionStatus, proposal: Any, question: str | None, error: ErrorInfo | None, order: Any = None) -> str:
    if status == ExecutionStatus.COMPLETED and order:
        return f"Order #{order.id} created: {order.total} {order.currency}. Stock updated."
    if status == ExecutionStatus.AWAITING_APPROVAL and proposal and proposal.version > 1:
        return (
            f"Stock or prices changed before approval. Review updated proposal v{proposal.version}: "
            f"{proposal.final_payable_amount} {proposal.currency}."
        )
    if status == ExecutionStatus.AWAITING_APPROVAL and proposal:
        suffix = " (partial: some items are short on stock)" if proposal.is_partial else ""
        return f"Proposal v{proposal.version} ready for approval: {proposal.final_payable_amount} {proposal.currency}{suffix}."
    if status == ExecutionStatus.NEEDS_CLARIFICATION:
        return question or "More information is needed."
    if status == ExecutionStatus.REJECTED:
        return "Proposal rejected. No order was created and stock is unchanged."
    if status == ExecutionStatus.FAILED and error:
        return error.message
    return status.value.replace("_", " ").capitalize()
