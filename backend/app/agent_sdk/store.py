"""Execution persistence for the Agents SDK engine (replaces LangGraph checkpoints).

One row per execution holds the whole `AgentState` as JSON, plus where it is waiting. Clarification and approval
are plain states, not framework interrupts: resuming means loading the row and continuing the pipeline.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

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

Awaiting = Literal["clarification", "approval"] | None


class PersistedState(BaseModel):
    """Typed mirror of AgentState (minus the LangChain transcript) so JSON round-trips with real models."""

    execution_id: str
    original_message: str = ""
    conversation_context: list[ClarificationTurn] = Field(default_factory=list)
    language: str = "en"
    extracted_request: ExtractedPurchaseRequest | None = None
    tool_lookups: list[dict[str, Any]] = Field(default_factory=list)
    resolved_customer: CustomerRecord | None = None
    resolved_products: list[ResolvedOrderItem] = Field(default_factory=list)
    policy_hits: list[PolicyHit] = Field(default_factory=list)
    validation_errors: list[ValidationIssue] = Field(default_factory=list)
    partial_resolution: PartialResolution | None = None
    warnings: list[OrderWarning] = Field(default_factory=list)
    clarification_question: str | None = None
    order_proposal: OrderProposal | None = None
    approval_decision: ApprovalDecision | None = None
    status: ExecutionStatus = ExecutionStatus.RECEIVED
    created_order_id: int | None = None
    execution_metadata: ExecutionMetadata = Field(default_factory=ExecutionMetadata)
    error: ErrorInfo | None = None
    events: list[ExecutionEvent] = Field(default_factory=list)
    image_data_url: str | None = None  # an order received as a photo; re-sent to the model after a clarification
    awaiting: Awaiting = None


def to_state(p: PersistedState) -> dict[str, Any]:
    """Model objects stay objects (model_dump would turn them into dicts)."""
    return {name: getattr(p, name) for name in PersistedState.model_fields}


def from_state(state: dict[str, Any]) -> PersistedState:
    return PersistedState.model_validate({k: v for k, v in state.items() if k in PersistedState.model_fields})


class ExecutionStore:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS sdk_executions ("
            "execution_id TEXT PRIMARY KEY, state TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        self._conn.commit()
        self._mutex = threading.Lock()

    def load(self, execution_id: str) -> dict[str, Any] | None:
        with self._mutex:
            row = self._conn.execute("SELECT state FROM sdk_executions WHERE execution_id = ?", (execution_id,)).fetchone()
        return to_state(PersistedState.model_validate_json(row[0])) if row else None

    def save(self, state: dict[str, Any]) -> None:
        payload = from_state(state).model_dump_json()
        with self._mutex:
            self._conn.execute(
                "INSERT INTO sdk_executions (execution_id, state, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(execution_id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
                (state["execution_id"], payload, datetime.now(UTC).isoformat()),
            )
            self._conn.commit()

    def ping(self) -> bool:
        try:
            with self._mutex:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def close(self) -> None:
        self._conn.close()
