from __future__ import annotations

import json
import logging

from app.agent.nodes import make_nodes
from app.agent.state import AgentDeps
from app.agent.tools import make_tools
from app.domain.schemas import ExecutionStatus
from app.logging import JsonFormatter, correlation_id_var, redact


def _node(settings, session_factory):
    deps = AgentDeps(session_factory, lambda: None, settings, make_tools(session_factory))  # type: ignore[arg-type]
    return make_nodes(deps)["validate_input"]


def test_validate_input_node_rejects_empty_and_too_long(settings, session_factory):
    node = _node(settings, session_factory)
    empty = node({"execution_id": "e", "original_message": "  ", "events": []})
    assert empty["status"] == ExecutionStatus.FAILED and empty["error"].code == "INVALID_INPUT"
    long = node({"execution_id": "e", "original_message": "a" * 4001, "events": []})
    assert long["error"].code == "INPUT_TOO_LONG"
    ok = node({"execution_id": "e", "original_message": "hello", "events": []})
    assert ok["status"] == ExecutionStatus.PROCESSING and ok["events"][0].seq == 1


def test_redaction():
    assert "sk-abcdefghijkl" not in redact("key is sk-abcdefghijkl")
    assert redact("OPENAI_API_KEY=abc123") == "OPENAI_API_KEY=***"
    assert "hunter2" not in redact("LANGSMITH_API_KEY: hunter2")


def test_json_formatter_includes_correlation_id_and_redacts():
    token = correlation_id_var.set("cid-1")
    try:
        rec = logging.LogRecord("t", logging.INFO, "f", 1, "OPENAI_API_KEY=zzz hello", (), None)
        rec.openai_api_key = "zzz"
        rec.node = "interpret"
        out = json.loads(JsonFormatter().format(rec))
    finally:
        correlation_id_var.reset(token)
    assert out["correlation_id"] == "cid-1" and out["node"] == "interpret"
    assert out["openai_api_key"] == "***" and "zzz" not in out["message"]
