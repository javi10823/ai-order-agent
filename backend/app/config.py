"""Application settings loaded from environment / .env (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str = ""
    openai_model: str = ""
    llm_mode: Literal["openai", "fake"] = "openai"  # "fake" = scripted TEST MODE, never for production
    # Policy search (M4). "openai" uses OpenAIEmbeddings; with LLM_MODE=fake, no key, or "hash" a deterministic
    # local bag-of-words embedding is used instead (TEST/OFFLINE MODE: not semantic, never a quality claim).
    embeddings_mode: Literal["openai", "hash"] = "openai"
    openai_embedding_model: str = "text-embedding-3-small"
    policy_search_enabled: bool = True
    policy_max_distance: float | None = Field(default=None, gt=0)  # cosine distance; None = embedder default
    llm_timeout_seconds: float = 30.0
    database_path: str = "./data/app.db"
    checkpoint_path: str = "./data/checkpoints.db"
    # Orchestrator: "openai-agents" (OpenAI Agents SDK, the default) or "langgraph" (StateGraph + SqliteSaver + LangSmith).
    agent_engine: Literal["langgraph", "openai-agents"] = "openai-agents"
    # Agents SDK tracing (traces appear at platform.openai.com/traces). Opt-in, like LangSmith: prompts are sent.
    agents_tracing: bool = False
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = ""
    # Inbox autopilot (opt-in): orders that satisfy EVERY rule of app/domain/autopilot.py are approved by policy
    # instead of by a person. Off by default; the order is then marked approved_by="autopilot".
    autopilot_enabled: bool = False
    autopilot_allow_attachments: bool = False  # photos / voice notes go to a person unless this is on
    autopilot_max_total_cents: int = Field(default=100_000, ge=0)  # orders above this always go to a person
    cors_origins: str = "http://localhost:5173"
    max_input_chars: int = Field(default=4000, ge=1)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def tracing_enabled(self) -> bool:
        """LangSmith tracing is effective only when explicitly requested AND a key is present."""
        return self.langsmith_tracing and bool(self.langsmith_api_key)

    @property
    def agents_tracing_enabled(self) -> bool:
        """SDK tracing is effective only when explicitly requested AND an OpenAI key is present."""
        return self.agents_tracing and bool(self.openai_api_key) and self.llm_mode != "fake"

    @property
    def llm_configured(self) -> bool:
        return self.llm_mode == "fake" or bool(self.openai_api_key and self.openai_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
