from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.errors import ApiError
from app.domain import recovery as recovery_domain
from app.domain.dates import system_today
from app.domain.schemas import (
    AgentResponse,
    ApprovalDecision,
    ClarifyRequest,
    DecisionRequest,
    ExecutionStatus,
    RecoveryResponse,
    RunRequest,
)
from app.pipeline.outcome import ExecutionNotFound, InvalidState
from app.services import recovery as recovery_service

router = APIRouter(prefix="/api/agent", tags=["agent"])


def _runner(request: Request):  # AgentRunner (LangGraph) or SdkAgentRunner: same public API
    return request.app.state.runner


@router.post("/run", response_model=AgentResponse)
def run_agent(body: RunRequest, request: Request) -> AgentResponse:
    max_chars = request.app.state.settings.max_input_chars
    if not body.message.strip():
        raise ApiError(422, "VALIDATION_ERROR", "message must not be empty")
    if len(body.message) > max_chars:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", f"message exceeds {max_chars} characters", {"max_chars": max_chars})
    return _runner(request).run(body.message)


@router.post("/{execution_id}/clarify", response_model=AgentResponse)
def clarify(execution_id: str, body: ClarifyRequest, request: Request) -> AgentResponse:
    max_chars = request.app.state.settings.max_input_chars
    if not body.message.strip():
        raise ApiError(422, "VALIDATION_ERROR", "message must not be empty")
    if len(body.message) > max_chars:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", f"message exceeds {max_chars} characters", {"max_chars": max_chars})
    return _runner(request).resume_clarification(execution_id, body.message)


@router.post("/{execution_id}/decision", response_model=AgentResponse)
def decision(execution_id: str, body: DecisionRequest, request: Request) -> AgentResponse:
    d = ApprovalDecision(
        execution_id=execution_id,
        proposal_id=body.proposal_id,
        proposal_version=body.proposal_version,
        decision=body.decision,
    )
    return _runner(request).resume_decision(execution_id, d)


@router.get("/{execution_id}/image")
def image(execution_id: str, request: Request) -> Response:
    """The photo an order arrived as (Agents SDK engine only)."""
    fn = getattr(_runner(request), "image", None)
    if fn is None:
        raise ExecutionNotFound(execution_id)
    data, mime = fn(execution_id)
    return Response(content=data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{execution_id}", response_model=AgentResponse)
def get_execution(execution_id: str, request: Request) -> AgentResponse:
    return _runner(request).get(execution_id)


@router.post("/{execution_id}/recovery", response_model=RecoveryResponse)
def recovery(execution_id: str, request: Request) -> RecoveryResponse:
    """Shortage recovery: substitutes, split-shipment ETA and a reply draft. Advisory; changes nothing."""
    resp = _runner(request).get(execution_id)
    p = resp.proposal
    if p is None or not any(i.shortage_quantity > 0 for i in p.items) or resp.status not in (ExecutionStatus.AWAITING_APPROVAL, ExecutionStatus.FAILED):
        raise InvalidState("Shortage recovery needs a proposal with a shortage that has not been approved yet", resp.status)
    with request.app.state.session_factory() as s:
        plan = recovery_domain.build_plan(s, p, system_today())
    draft = recovery_service.make_draft(
        request.app.state.settings, p, plan, resp.language, getattr(request.app.state, "recovery_model_factory", None)
    )
    return RecoveryResponse(plan=plan, draft=draft)
