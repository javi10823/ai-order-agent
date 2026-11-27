"""Embeddings for policy search (informational RAG). Engine-neutral: no LangChain, LangGraph or Agents SDK.

`OpenAIEmbeddings` calls the `openai` client directly; `HashEmbeddings` is the offline test mode.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from abc import ABC, abstractmethod

from app.config import Settings, get_settings


class Embeddings(ABC):
    """The two calls the policy index needs (same shape as LangChain's interface, so either can be passed)."""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]: ...


class OpenAIEmbeddings(Embeddings):
    def __init__(self, model: str, api_key: str, timeout: float) -> None:
        from openai import OpenAI  # noqa: PLC0415

        self.model = model
        self._client = OpenAI(api_key=api_key, timeout=timeout, max_retries=0)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        res = self._client.embeddings.create(model=self.model, input=texts)
        return [d.embedding for d in res.data]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class HashEmbeddings(Embeddings):
    """TEST / OFFLINE MODE ONLY: a deterministic hashed bag-of-words embedding (no network, no key).

    It matches shared WORDS (after accent folding and light stemming), not meaning. It exists so tests, fake-mode
    evals and the Docker demo work offline. Real retrieval quality needs EMBEDDINGS_MODE=openai and a key.
    """

    DIM = 256
    model_id = "offline-hash-bow-v1-256"
    is_offline = True
    default_max_distance = 0.70  # cosine distance; calibrated on policies.json only
    _STOP = frozenset(
        "a an and are as at be by can for from in is it of on or that the this to with we you your our "
        "de el la los las un una y en con por para que es se al del lo su sus mi me".split()
    )

    @staticmethod
    def _stem(w: str) -> str:
        if w.endswith("ies") and len(w) > 4:
            return w[:-3] + "y"
        for suf in ("ments", "ment", "ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                return w[: -len(suf)]
        return w

    def _vector(self, text: str) -> list[float]:
        folded = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
        vec = [0.0] * self.DIM
        for tok in re.findall(r"[a-z0-9]+", folded):
            if tok in self._STOP or len(tok) < 2:
                continue
            h = int.from_bytes(hashlib.sha1(self._stem(tok).encode()).digest()[:8], "big")
            vec[h % self.DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    """OpenAI embeddings when EMBEDDINGS_MODE=openai and a key is set; otherwise the offline hash embedding."""
    s = settings or get_settings()
    if s.llm_mode == "fake" or s.embeddings_mode == "hash" or not s.openai_api_key:
        return HashEmbeddings()
    return OpenAIEmbeddings(model=s.openai_embedding_model, api_key=s.openai_api_key, timeout=s.llm_timeout_seconds)


def embedding_id(emb: Embeddings) -> str:
    """Stable identifier stored with the vectors, to detect an embedder change."""
    mid = getattr(emb, "model_id", None)
    if mid:
        return str(mid)
    return f"openai:{getattr(emb, 'model', type(emb).__name__)}"


def default_max_distance(emb: Embeddings) -> float:
    """Cosine-distance cut-off (exclusive of anything above it).

    OpenAI text-embedding-3-small: 0.50, calibrated live on 25/11/2026 against policies.json. Correct top hits
    measured 0.14-0.48; unrelated policies 0.50-0.89. See docs/DECISIONS.md (M4-10). Recalibrate if policies change.
    """
    return float(getattr(emb, "default_max_distance", 0.50))
