"""Provider isolation: the only module that knows which chat provider is used.

`get_chat_model()` is the default factory; the runner accepts any callable
returning a chat model so tests can inject a scripted fake.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from app.config import Settings, get_settings

if TYPE_CHECKING:  # LangChain is only needed by the LangGraph engine
    from langchain_core.language_models.chat_models import BaseChatModel

ChatModelFactory = Callable[[], "BaseChatModel"]


class LLMNotConfigured(RuntimeError):
    pass


def get_chat_model(settings: Settings | None = None) -> "BaseChatModel":
    s = settings or get_settings()
    if s.llm_mode == "fake":  # TEST MODE ONLY: deterministic scripted model, no network
        from app.llm_fake import DemoFakeChatModel  # noqa: PLC0415

        return DemoFakeChatModel()
    if not s.llm_configured:
        raise LLMNotConfigured("OPENAI_API_KEY and OPENAI_MODEL must be set")
    from langchain_openai import ChatOpenAI  # noqa: PLC0415

    return ChatOpenAI(
        model=s.openai_model,
        api_key=s.openai_api_key,
        timeout=s.llm_timeout_seconds,
        max_retries=0,
        temperature=0,
    )


# Embeddings moved to app/embeddings.py (engine-neutral); re-exported so existing imports keep working.
from app.embeddings import (  # noqa: E402,F401
    Embeddings,
    HashEmbeddings,
    OpenAIEmbeddings,
    default_max_distance,
    embedding_id,
    get_embeddings,
)
