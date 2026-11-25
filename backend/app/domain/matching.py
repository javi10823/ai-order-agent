"""Deterministic alias/name matching for customers and products.

Ranking: exact alias (3) > exact name (2) > token containment (1). Ties at the top
rank are *ambiguous* and are never auto-picked. Similarity scores are never used.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypeVar

STOP_WORDS = frozenset(
    {"coffee", "cafe", "box", "boxes", "caja", "cajas", "de", "of", "del", "the", "el", "la"}
)

MatchType = Literal["alias", "name", "tokens"]
_RANK = {"alias": 3, "name": 2, "tokens": 1}


class Matchable(Protocol):
    id: int
    name: str
    aliases: list[str]
    active: bool


T = TypeVar("T", bound=Matchable)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_tokens(text: str) -> tuple[str, ...]:
    text = _strip_accents(text.lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return tuple(t for t in text.split() if t not in STOP_WORDS)


def normalize(text: str) -> str:
    return " ".join(normalize_tokens(text))


@dataclass
class Candidate[T]:
    record: T
    match_type: MatchType
    matched_alias: str | None = None

    @property
    def rank(self) -> int:
        return _RANK[self.match_type]


@dataclass
class MatchResult[T]:
    status: Literal["found", "ambiguous", "not_found", "inactive"]
    matches: list[Candidate[T]] = field(default_factory=list)

    @property
    def record(self) -> T | None:
        return self.matches[0].record if self.status == "found" else None


def _score(ref_tokens: tuple[str, ...], record: Matchable) -> Candidate | None:
    ref = " ".join(ref_tokens)
    best: Candidate | None = None

    def consider(c: Candidate) -> None:
        nonlocal best
        if best is None or c.rank > best.rank:
            best = c

    for alias in record.aliases:
        a_tokens = normalize_tokens(alias)
        if not a_tokens:
            continue
        if " ".join(a_tokens) == ref:
            consider(Candidate(record, "alias", alias))
        elif set(ref_tokens) <= set(a_tokens) or set(a_tokens) <= set(ref_tokens):
            consider(Candidate(record, "tokens", alias))
    n_tokens = normalize_tokens(record.name)
    if n_tokens:
        if " ".join(n_tokens) == ref:
            consider(Candidate(record, "name", None))
        elif set(ref_tokens) <= set(n_tokens):
            consider(Candidate(record, "tokens", None))
    return best


def _top(cands: list[Candidate]) -> list[Candidate]:
    if not cands:
        return []
    best = max(c.rank for c in cands)
    return sorted((c for c in cands if c.rank == best), key=lambda c: c.record.id)


def match(reference: str | None, records: list[T]) -> MatchResult[T]:
    """Match a free-text reference against records.

    Inactive records never win over active ones. If the only hits are inactive the
    status is ``inactive`` (callers decide whether that is an error or "not found").
    """
    if not reference:
        return MatchResult("not_found")
    ref_tokens = normalize_tokens(reference)
    if not ref_tokens:
        return MatchResult("not_found")
    scored = [c for r in records if (c := _score(ref_tokens, r)) is not None]
    active = _top([c for c in scored if c.record.active])
    if active:
        return MatchResult("found" if len(active) == 1 else "ambiguous", active)
    inactive = _top([c for c in scored if not c.record.active])
    if inactive:
        return MatchResult("inactive", inactive)
    return MatchResult("not_found")
