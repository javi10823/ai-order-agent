"""run_tool must run the tool inside the caller's context.

LangSmith (and LangChain callbacks) find the parent run through contextvars. A worker thread without a copy of
the context makes every tool call a separate root trace (found on the first live LangSmith run, 2026-11-27).
"""
from __future__ import annotations

import contextvars

from langchain_core.tools import StructuredTool

from app.agent.tools import run_tool

_marker: contextvars.ContextVar[str] = contextvars.ContextVar("marker", default="missing")


def _read_marker() -> str:
    return _marker.get()


def test_tool_thread_inherits_caller_context():
    tool = StructuredTool.from_function(func=_read_marker, name="read_marker", description="reads a contextvar")
    token = _marker.set("parent-run")
    try:
        assert run_tool(tool, {}) == "parent-run"
    finally:
        _marker.reset(token)
