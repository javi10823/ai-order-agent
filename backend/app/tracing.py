"""Optional LangSmith tracing, driven only by settings/env (nothing is sent unless explicitly enabled).

LangChain reads `LANGSMITH_*` from `os.environ`, not from our `.env` file, so when tracing is effective
(`LANGSMITH_TRACING=true` AND a key) we export those variables; otherwise we force tracing off so a stray
variable can never leak execution data. `execution_id` travels as run metadata/tags (see `AgentRunner._cfg`).

Data-sharing caveat: with tracing on, prompts (including the customer's message), tool inputs/outputs and model
responses are sent to LangSmith. Do not enable it with real customer data unless that is acceptable.
"""
from __future__ import annotations

import os

from app.config import Settings


def configure_tracing(settings: Settings) -> bool:
    """Apply the tracing decision to the process environment. Returns whether tracing is on."""
    if settings.tracing_enabled:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        if settings.langsmith_project:
            os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        return True
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return False
