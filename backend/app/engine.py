"""Engine selection: AGENT_ENGINE=langgraph | openai-agents. Both expose the same runner API.

Imports are lazy so the Agents SDK engine never loads LangGraph/LangSmith (and vice versa).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings


def build_runner(
    settings: Settings,
    session_factory: sessionmaker[Session],
    model_factory: Callable[[], Any] | None = None,
    **kwargs: Any,
) -> Any:
    """`model_factory` returns a LangChain chat model for the langgraph engine and an Agents SDK Model for openai-agents."""
    if settings.agent_engine == "openai-agents":
        from app.agent_sdk.runner import SdkAgentRunner  # noqa: PLC0415

        return SdkAgentRunner(settings, session_factory, model_factory, **kwargs)
    from app.agent.runner import AgentRunner  # noqa: PLC0415
    from app.llm import get_chat_model  # noqa: PLC0415

    return AgentRunner(settings, session_factory, model_factory or (lambda: get_chat_model(settings)), **kwargs)
