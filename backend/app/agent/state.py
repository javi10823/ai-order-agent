"""LangGraph engine state: re-exports the shared state and adds the LangChain-specific deps."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.dates import system_today
from app.pipeline.state import MAX_CLARIFICATION_ROUNDS, MAX_MODEL_TURNS, MAX_TOOL_CALLS, AgentState, PipelineDeps

__all__ = ["MAX_CLARIFICATION_ROUNDS", "MAX_MODEL_TURNS", "MAX_TOOL_CALLS", "AgentState", "AgentDeps", "PipelineDeps"]


@dataclass
class AgentDeps:
    session_factory: sessionmaker[Session]
    chat_model_factory: Callable[[], BaseChatModel]
    settings: Settings
    tools: list[BaseTool]
    today: Callable[[], date] = system_today  # injectable clock (delivery-date resolution)
    now: Callable[[], datetime] = datetime.now  # injectable clock (policy cut-off evaluation, M4)
    embeddings: Embeddings | None = None  # None = policy search disabled
