"""AgentRunner: owns the compiled graph, the SqliteSaver and per-execution locks.

Maps LangGraph state to the public AgentResponse. A new runner on the same checkpoint
file resumes executions started by a previous process.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, time as dtime
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy.orm import Session, sessionmaker

from app.agent.graph import build_graph
from app.agent.state import MAX_MODEL_TURNS, MAX_TOOL_CALLS, AgentDeps
from app.agent.tools import make_tools
from app.config import Settings
from app.llm import get_embeddings
from app.domain.dates import system_today
from app.services import order_service
from app.domain.schemas import (
    AgentResponse,
    ApprovalDecision,
    ErrorInfo,
    ExecutionMetrics,
    ExecutionStatus,
)

log = logging.getLogger("app.runner")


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


class AgentRunner:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        chat_model_factory: Callable[[], BaseChatModel],
        checkpoint_path: str | None = None,
        today: Callable[[], date] | None = None,
        now: Callable[[], datetime] | None = None,
        embeddings: Embeddings | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        path = checkpoint_path or settings.checkpoint_path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.saver = SqliteSaver(self._conn)
        # Policy search (M4) is informational and optional: POLICY_SEARCH_ENABLED=false removes the tool and the lookups.
        if settings.policy_search_enabled and embeddings is None:
            embeddings = get_embeddings(settings)
        if not settings.policy_search_enabled:
            embeddings = None
        today_fn = today or system_today
        if now is None:  # a frozen `today` (tests, evals) implies a fixed 12:00 so cut-off evaluation is deterministic
            now = (lambda: datetime.combine(today_fn(), dtime(12, 0))) if today is not None else datetime.now
        deps = AgentDeps(
            session_factory=session_factory,
            chat_model_factory=chat_model_factory,
            settings=settings,
            tools=make_tools(session_factory, embeddings, settings.policy_max_distance),
            today=today_fn,
            now=now,
            embeddings=embeddings,
        )
        self.graph = build_graph(deps).compile(checkpointer=self.saver)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _lock(self, execution_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(execution_id, threading.Lock())

    @staticmethod
    def _cfg(execution_id: str) -> dict[str, Any]:
        # metadata/tags are what LangSmith shows for a run; they are inert when tracing is off.
        return {
            "configurable": {"thread_id": execution_id},
            "recursion_limit": 60,
            "metadata": {"execution_id": execution_id},
            "tags": [f"execution:{execution_id}"],
        }

    def check_checkpoints(self) -> bool:
        try:
            self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------ public API
    def run(self, message: str, execution_id: str | None = None) -> AgentResponse:
        exe_id = execution_id or uuid.uuid4().hex
        with self._lock(exe_id):
            init = {
                "execution_id": exe_id,
                "original_message": message,
                "conversation_context": [],
                "status": ExecutionStatus.RECEIVED,
                "events": [],
            }
            return self._invoke(exe_id, init)

    def resume_clarification(self, execution_id: str, answer: str) -> AgentResponse:
        with self._lock(execution_id):
            snap = self.graph.get_state(self._cfg(execution_id))
            if not snap.values:
                raise ExecutionNotFound(execution_id)
            status = snap.values.get("status")
            if status != ExecutionStatus.NEEDS_CLARIFICATION or "clarify" not in snap.next:
                raise InvalidState(f"Execution is {status}, not awaiting clarification", status)
            return self._invoke(execution_id, Command(resume=answer))

    def resume_decision(self, execution_id: str, decision: ApprovalDecision) -> AgentResponse:
        """APPROVE/REJECT the current proposal. Idempotent for replays; stale versions raise StaleDecision."""
        with self._lock(execution_id):
            cfg = self._cfg(execution_id)
            snap = self._settled_state(cfg)
            if not snap.values:
                raise ExecutionNotFound(execution_id)
            status = snap.values.get("status")
            proposal = snap.values.get("order_proposal")
            current = self._to_response(snap.values)

            if status == ExecutionStatus.COMPLETED:
                if decision.decision == "APPROVE" and proposal and decision.proposal_version == proposal.version:
                    return current  # idempotent: the existing order, no write
                if decision.decision == "APPROVE" and proposal:
                    raise StaleDecision(current)
                raise InvalidState("Execution is already COMPLETED", status)
            if status == ExecutionStatus.REJECTED and decision.decision == "REJECT":
                return current  # idempotent replay of a rejection
            if status != ExecutionStatus.AWAITING_APPROVAL or "await_approval" not in snap.next:
                raise InvalidState(f"Execution is {status}, not awaiting approval", status)
            assert proposal is not None
            if decision.proposal_version != proposal.version or decision.proposal_id != proposal.proposal_id:
                raise StaleDecision(current)
            payload = decision.model_copy(update={"execution_id": execution_id}).model_dump()
            return self._invoke(execution_id, Command(resume=payload))

    def _settled_state(self, cfg: dict[str, Any], timeout: float = 5.0):
        """get_state, but if ANOTHER worker is mid-approval wait briefly for it to finish.

        While a proposal is being approved, the checkpoint can still say AWAITING_APPROVAL although it is no
        longer waiting for a human (`persist_order` pending or running, or a transient step). A request that
        lands in that window must not answer "awaiting approval" or 409; it waits for the outcome and gets the
        idempotent answer (the same order). The in-process lock already serialises requests inside one
        process; this covers several processes sharing the same files. Normal waiting-for-a-human proposals
        (`await_approval` is the next node) return immediately.
        """
        deadline = time.monotonic() + timeout
        snap = self.graph.get_state(cfg)
        while (
            snap.values
            and snap.values.get("status") == ExecutionStatus.AWAITING_APPROVAL
            and "await_approval" not in snap.next
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
            snap = self.graph.get_state(cfg)
        return snap

    def get(self, execution_id: str) -> AgentResponse:
        snap = self.graph.get_state(self._cfg(execution_id))
        if not snap.values:
            raise ExecutionNotFound(execution_id)
        return self._to_response(snap.values)

    # ------------------------------------------------------------------ internals
    def _invoke(self, execution_id: str, payload: Any) -> AgentResponse:
        cfg = self._cfg(execution_id)
        try:
            self.graph.invoke(payload, cfg)
        except Exception as e:  # noqa: BLE001
            log.exception("graph invocation failed", extra={"execution_id": execution_id})
            err = ErrorInfo(code="INTERNAL_ERROR", message="Unexpected error while processing the request.")
            try:
                self.graph.update_state(cfg, {"status": ExecutionStatus.FAILED, "error": err})
            except Exception:  # noqa: BLE001
                log.exception("could not persist failure state")
            snap = self.graph.get_state(cfg)
            if snap.values:
                return self._to_response(snap.values)
            raise e
        return self._to_response(self._settled_state(cfg).values)

    def _to_response(self, v: dict[str, Any]) -> AgentResponse:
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
            order = order_service.get_order(self.session_factory, v["created_order_id"])
        error = v.get("error")
        question = v.get("clarification_question") if status == ExecutionStatus.NEEDS_CLARIFICATION else None
        return AgentResponse(
            execution_id=v["execution_id"],
            status=status,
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
