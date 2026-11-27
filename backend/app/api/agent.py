from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.errors import ApiError
from app.domain.schemas import AgentResponse, ApprovalDecision, ClarifyRequest, DecisionRequest, RunRequest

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


@router.get("/{execution_id}", response_model=AgentResponse)
def get_execution(execution_id: str, request: Request) -> AgentResponse:
    return _runner(request).get(execution_id)
