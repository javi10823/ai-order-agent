"""SdkAgentRunner: the OpenAI Agents SDK engine behind the same public API as the LangGraph `AgentRunner`.

The orchestration is plain Python: validate -> extract (SDK agent) -> resolve (SDK agent + read-only tools) ->
validate -> build proposal. Clarification and approval are persisted states (see store.py), not framework
interrupts, so the model never holds a tool that can write orders: only `order_service.create_order`, reached
through an exactly-matching APPROVE decision, writes anything.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, time as dtime
from typing import Any

from agents import RunConfig
from sqlalchemy.orm import Session, sessionmaker

from app.agent_sdk import llm as sdk_llm
from app.agent_sdk.store import ExecutionStore
from app.config import Settings
from app.domain.dates import system_today
from app.domain.schemas import (
    AgentResponse,
    ApprovalDecision,
    ClarificationTurn,
    ErrorInfo,
    ExecutionEvent,
    ExecutionStatus,
)
from app.embeddings import Embeddings, get_embeddings
from app.pipeline.lookups import make_lookups
from app.pipeline.outcome import ExecutionNotFound, InvalidState, StaleDecision, to_response
from app.pipeline.state import MAX_CLARIFICATION_ROUNDS, PipelineDeps
from app.pipeline.steps import _meta, instrumented, make_steps

log = logging.getLogger("app.agent_sdk")

ModelFactory = sdk_llm.ModelFactory


def _failed(state: dict[str, Any]) -> bool:
    return state.get("status") == ExecutionStatus.FAILED or state.get("error") is not None


def default_model_factory(settings: Settings) -> ModelFactory:
    """Fake mode -> scripted demo model; otherwise the real OpenAI Responses model (a fresh client per call, because
    each call runs in its own event loop)."""

    def factory():
        if settings.llm_mode == "fake":  # TEST MODE ONLY
            from app.agent_sdk.bridge import BridgeModel  # noqa: PLC0415
            from app.llm_fake import DemoFakeChatModel  # noqa: PLC0415

            return BridgeModel(DemoFakeChatModel())
        if not settings.llm_configured:
            raise sdk_llm.LLMNotConfigured("OPENAI_API_KEY and OPENAI_MODEL must be set")
        from agents import OpenAIResponsesModel  # noqa: PLC0415
        from openai import AsyncOpenAI  # noqa: PLC0415

        client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds, max_retries=0)
        return OpenAIResponsesModel(model=settings.openai_model, openai_client=client)

    return factory


class SdkAgentRunner:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        model_factory: ModelFactory | None = None,
        checkpoint_path: str | None = None,
        today: Callable[[], date] | None = None,
        now: Callable[[], datetime] | None = None,
        embeddings: Embeddings | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.model_factory = model_factory or default_model_factory(settings)
        if settings.agents_tracing_enabled:
            from agents import set_tracing_export_api_key  # noqa: PLC0415

            set_tracing_export_api_key(settings.openai_api_key)
        self.store = ExecutionStore(checkpoint_path or settings.checkpoint_path)
        if settings.policy_search_enabled and embeddings is None:
            embeddings = get_embeddings(settings)
        if not settings.policy_search_enabled:
            embeddings = None
        today_fn = today or system_today
        if now is None:  # a frozen `today` implies a fixed 12:00 so cut-off evaluation is deterministic
            now = (lambda: datetime.combine(today_fn(), dtime(12, 0))) if today is not None else datetime.now
        deps = PipelineDeps(session_factory=session_factory, settings=settings, today=today_fn, now=now, embeddings=embeddings)
        self.steps = make_steps(deps)
        self.lookups = make_lookups(session_factory, embeddings, settings.policy_max_distance)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _lock(self, execution_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(execution_id, threading.Lock())

    def _run_config(self, execution_id: str) -> RunConfig:
        tracing = self.settings.agents_tracing_enabled
        return RunConfig(
            workflow_name="ai-order-agent",
            group_id=execution_id,  # all the SDK traces of one order are grouped in the OpenAI dashboard
            trace_metadata={"execution_id": execution_id},
            tracing_disabled=not tracing,
            trace_include_sensitive_data=tracing,
        )

    @staticmethod
    def _apply(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        """Merge a step's update into the state (events append, everything else replaces)."""
        update = dict(update)
        raw = update.pop("events", [])
        events = list(state.get("events", []))
        for item in raw:
            if isinstance(item, ExecutionEvent):
                events.append(item)
            else:
                events.append(ExecutionEvent(seq=len(events) + 1, **item))
        return {**state, **update, "events": events}

    def check_checkpoints(self) -> bool:
        return self.store.ping()

    def close(self) -> None:
        self.store.close()

    # ------------------------------------------------------------------ pipeline
    def _human(self, state: dict[str, Any], node: str, title: str, detail: str | None) -> dict[str, Any]:
        @instrumented(node, "human")
        def step(_: dict[str, Any]) -> dict[str, Any]:
            return {"_events": [{"title": title, "detail": detail}]}

        return step(state)

    def _policy(self, state: dict[str, Any], d: ApprovalDecision) -> dict[str, Any]:
        @instrumented("autopilot", "deterministic")
        def step(_: dict[str, Any]) -> dict[str, Any]:
            return {"_events": [{"title": f"Policy decision: {d.decision}", "detail": f"autopilot policy; proposal v{d.proposal_version}"}]}

        return step(state)

    def _from_interpret(self, state: dict[str, Any]) -> dict[str, Any]:
        """extract -> resolve -> validate -> (clarification | build proposal)."""
        rc = self._run_config(state["execution_id"])
        state = self._apply(state, sdk_llm.extract(state, self.model_factory, rc))
        if _failed(state):
            return state
        state = self._apply(state, sdk_llm.resolve(state, self.model_factory, self.lookups, rc))
        if _failed(state):
            return state
        state = self._apply(state, self.steps["validate"](state))
        if _failed(state):
            return state
        if state.get("validation_errors"):
            return {**state, "awaiting": "clarification"}
        return self._build(state)

    def _build(self, state: dict[str, Any]) -> dict[str, Any]:
        state = self._apply(state, self.steps["build_proposal"](state))
        if _failed(state):
            return {**state, "awaiting": None}
        return {**state, "awaiting": "approval"}

    # ------------------------------------------------------------------ public API
    def run(self, message: str, execution_id: str | None = None, image_data_url: str | None = None) -> AgentResponse:
        exe_id = execution_id or uuid.uuid4().hex
        with self._lock(exe_id):
            state: dict[str, Any] = {
                "execution_id": exe_id,
                "original_message": message,
                "conversation_context": [],
                "status": ExecutionStatus.RECEIVED,
                "events": [],
                "awaiting": None,
                "image_data_url": image_data_url,
            }
            return self._finish(exe_id, state, lambda s: self._first(s))

    def _first(self, state: dict[str, Any]) -> dict[str, Any]:
        state = self._apply(state, self.steps["validate_input"](state))
        if _failed(state):
            return state
        return self._from_interpret(state)

    def resume_clarification(self, execution_id: str, answer: str) -> AgentResponse:
        with self._lock(execution_id):
            state = self.store.load(execution_id)
            if state is None:
                raise ExecutionNotFound(execution_id)
            status = state.get("status")
            if status != ExecutionStatus.NEEDS_CLARIFICATION or state.get("awaiting") != "clarification":
                raise InvalidState(f"Execution is {status}, not awaiting clarification", status)

            def go(s: dict[str, Any]) -> dict[str, Any]:
                question = s.get("clarification_question") or ""
                text = str(answer).strip()[: self.settings.max_input_chars]
                meta = _meta(s).model_copy()
                meta.clarification_rounds += 1
                s = {
                    **s,
                    "conversation_context": [*s.get("conversation_context", []), ClarificationTurn(question=question, answer=text)],
                    "execution_metadata": meta,
                    "clarification_question": None,
                    "status": ExecutionStatus.PROCESSING,
                    "awaiting": None,
                }
                s = self._apply(s, self._human(s, "clarify", "Customer answered clarification", f"round {meta.clarification_rounds}"))
                return self._from_interpret(s)

            return self._finish(execution_id, state, go)

    def resume_decision(self, execution_id: str, decision: ApprovalDecision) -> AgentResponse:
        """APPROVE/REJECT the current proposal. Idempotent for replays; stale versions raise StaleDecision."""
        with self._lock(execution_id):
            state = self.store.load(execution_id)
            if state is None:
                raise ExecutionNotFound(execution_id)
            status = state.get("status")
            proposal = state.get("order_proposal")
            current = to_response(self.session_factory, state)
            if status == ExecutionStatus.COMPLETED:
                if decision.decision == "APPROVE" and proposal and decision.proposal_version == proposal.version:
                    return current  # idempotent: the existing order, no write
                if decision.decision == "APPROVE" and proposal:
                    raise StaleDecision(current)
                raise InvalidState("Execution is already COMPLETED", status)
            if status == ExecutionStatus.REJECTED and decision.decision == "REJECT":
                return current  # idempotent replay of a rejection
            if status != ExecutionStatus.AWAITING_APPROVAL or state.get("awaiting") != "approval":
                raise InvalidState(f"Execution is {status}, not awaiting approval", status)
            assert proposal is not None
            if decision.proposal_version != proposal.version or decision.proposal_id != proposal.proposal_id:
                raise StaleDecision(current)
            payload = decision.model_copy(update={"execution_id": execution_id})

            def go(s: dict[str, Any]) -> dict[str, Any]:
                s = {**s, "approval_decision": payload, "awaiting": None}
                if payload.actor == "autopilot":
                    s = self._apply(s, self._policy(s, payload))
                else:
                    s = self._apply(s, self._human(s, "await_approval", f"Human decision: {payload.decision}", f"proposal v{payload.proposal_version}"))
                if payload.decision == "REJECT":
                    return self._apply(s, self.steps["rejected"](s))
                s = self._apply(s, self.steps["persist_order"](s))
                if s.get("status") == ExecutionStatus.PROCESSING and s.get("approval_decision") is None:
                    return self._build(s)  # stale: rebuild as version+1 and ask again
                return s

            return self._finish(execution_id, state, go)

    def image(self, execution_id: str) -> tuple[bytes, str]:
        """(bytes, mime) of the photo this order arrived as. Raises ExecutionNotFound when there is none."""
        import base64  # noqa: PLC0415

        state = self.store.load(execution_id)
        url = (state or {}).get("image_data_url")
        if not url or not url.startswith("data:") or ";base64," not in url:
            raise ExecutionNotFound(execution_id)
        head, b64 = url.split(";base64,", 1)
        return base64.b64decode(b64), head[5:]

    def get(self, execution_id: str) -> AgentResponse:
        state = self.store.load(execution_id)
        if state is None:
            raise ExecutionNotFound(execution_id)
        return to_response(self.session_factory, state)

    # ------------------------------------------------------------------ internals
    def _finish(self, execution_id: str, state: dict[str, Any], go: Callable[[dict[str, Any]], dict[str, Any]]) -> AgentResponse:
        before = state
        try:
            out = go(state)
        except Exception:  # noqa: BLE001
            log.exception("sdk pipeline failed", extra={"execution_id": execution_id})
            err = ErrorInfo(code="INTERNAL_ERROR", message="Unexpected error while processing the request.")
            out = {**before, "status": ExecutionStatus.FAILED, "error": err, "awaiting": None}
        self.store.save(out)
        return to_response(self.session_factory, out)
