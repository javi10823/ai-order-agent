"""Read-only LangChain tools (PLAN section 13). No tool writes; none is exposed for order creation."""
from __future__ import annotations

import contextvars
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.pipeline.lookups import DESCRIPTIONS, MAX_MATCHES, make_lookups  # noqa: F401

TOOL_TIMEOUT_SECONDS = 5.0
MAX_MATCHES = 5


def make_tools(
    session_factory: sessionmaker[Session],
    embeddings: Embeddings | None = None,
    policy_max_distance: float | None = None,
) -> list[BaseTool]:
    """LangChain wrappers around the shared lookups (app/pipeline/lookups.py)."""
    return [
        StructuredTool.from_function(fn, name=name, description=DESCRIPTIONS[name], args_schema=schema)
        for name, (fn, schema) in make_lookups(session_factory, embeddings, policy_max_distance).items()
    ]


_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool")


def run_tool(tool: BaseTool, args: dict[str, Any], timeout: float = TOOL_TIMEOUT_SECONDS) -> BaseModel:
    """Invoke a tool with a hard timeout. Raises on tool error/timeout (caller makes a ToolMessage).

    The worker thread runs in a copy of the caller's context so the active LangChain/LangGraph run (and with
    it LangSmith's trace tree) is inherited; without it every tool call shows up as a separate root trace.
    """
    ctx = contextvars.copy_context()
    fut = _executor.submit(ctx.run, tool.invoke, args)
    try:
        return fut.result(timeout=timeout)
    except FutureTimeout as e:
        raise TimeoutError(f"tool {tool.name} timed out after {timeout}s") from e
