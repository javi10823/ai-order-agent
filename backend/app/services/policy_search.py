"""Commercial-policy search (M4): RAG over ~10 synthetic policies, INFORMATIONAL ONLY.

Policies are stored in `policies` and embedded into a sqlite-vec `policy_vec` table inside the same SQLite file.
Nothing here is read by pricing, stock, discount, status or approval code: removing this module changes no
money, stock or state (enforced by a test). `status` on a hit is computed here by code, never by a model.
Catalog and customer matching stay deterministic; a similarity score never picks a SKU.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path

import sqlite_vec
from langchain_core.embeddings import Embeddings
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.models import Policy, PolicyIndexMeta
from app.domain.schemas import PolicyHit, PolicyStatus
from app.llm import default_max_distance, embedding_id

log = logging.getLogger("app.policy")

POLICIES_FILE = Path(__file__).resolve().parent.parent.parent / "scripts" / "data" / "policies.json"
MAX_K = 3
SNIPPET_CHARS = 240
FRIDAY = 4
CUTOFF_DAYS_BEFORE = 2  # Friday - 2 days = Wednesday
CUTOFF_TIME = time(18, 0)

QUERY_DELIVERY = "Friday delivery cut-off approval, entrega del viernes"
QUERY_SHORTAGE = "partial shipment shortage backorder, envío parcial faltante"


class PolicySearchUnavailable(RuntimeError):
    """The policy index cannot answer (no sqlite-vec, no index, or built with another embedder). Say so, never guess."""


# ------------------------------------------------------------------------------------------ index
def load_policy_file(path: Path = POLICIES_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def _doc_text(title: str, body: str) -> str:
    return f"{title}. {body}"


def _check_vec(session: Session) -> None:
    try:
        session.connection().exec_driver_sql("select vec_version()").scalar_one()
    except Exception as e:  # noqa: BLE001
        raise PolicySearchUnavailable(f"sqlite-vec is not loaded in this SQLite build ({e})") from e


def rebuild_index(s: Session, embeddings: Embeddings, *, reload_policies: bool = False) -> int:
    """(Re)build `policy_vec` with the active embedder; `reload_policies` first replaces `policies` from the JSON file.

    One embedder call for all documents; commits. Returns the number of vectors written.
    """
    _check_vec(s)
    if reload_policies:
        s.execute(delete(Policy))
        for p in load_policy_file():
            s.add(Policy(code=p["code"], title=p["title"], body=p["body"], tags=p.get("tags", [])))
        s.flush()
    rows = list(s.scalars(select(Policy).order_by(Policy.id)))
    conn = s.connection()
    conn.exec_driver_sql("drop table if exists policy_vec")
    s.execute(delete(PolicyIndexMeta))
    if not rows:
        s.commit()
        return 0
    vectors = embeddings.embed_documents([_doc_text(r.title, r.body) for r in rows])
    dim = len(vectors[0])
    conn.exec_driver_sql(f"create virtual table policy_vec using vec0(embedding float[{dim}] distance_metric=cosine)")
    for r, v in zip(rows, vectors, strict=True):
        conn.exec_driver_sql(
            "insert into policy_vec(rowid, embedding) values (?, ?)", (r.id, sqlite_vec.serialize_float32(v))
        )
    s.add_all(
        [
            PolicyIndexMeta(key="embedding_model", value=embedding_id(embeddings)),
            PolicyIndexMeta(key="embedding_dim", value=str(dim)),
        ]
    )
    s.commit()
    return len(rows)


# ------------------------------------------------------------------------------------------ search
def _snippet(body: str) -> str:
    if len(body) <= SNIPPET_CHARS:
        return body
    return body[:SNIPPET_CHARS].rsplit(" ", 1)[0] + "…"


def search_policies(
    sf: sessionmaker[Session], embeddings: Embeddings, query: str, k: int = MAX_K, max_distance: float | None = None
) -> list[PolicyHit]:
    """Top-k policies within the distance threshold, closest first. `status` is always "info" here."""
    query = query.strip()
    if not query:
        raise ValueError("query must not be empty")
    k = max(1, min(k, MAX_K))
    cutoff = max_distance if max_distance is not None else default_max_distance(embeddings)
    with sf() as s:
        _check_vec(s)
        meta = {m.key: m.value for m in s.scalars(select(PolicyIndexMeta))}
        if not meta:
            raise PolicySearchUnavailable("policy index is empty: run `python -m scripts.seed --reembed`")
        active = embedding_id(embeddings)
        if meta.get("embedding_model") != active:
            raise PolicySearchUnavailable(
                f"policy index was built with '{meta.get('embedding_model')}' but the active embedder is '{active}': "
                "run `python -m scripts.seed --reembed`"
            )
        qv = embeddings.embed_query(query)
        if len(qv) != int(meta["embedding_dim"]):
            raise PolicySearchUnavailable(
                f"embedding dimension mismatch (index {meta['embedding_dim']}, query {len(qv)}): "
                "run `python -m scripts.seed --reembed`"
            )
        found = (
            s.connection()
            .exec_driver_sql(
                "select rowid, distance from policy_vec where embedding match ? and k = ?",
                (sqlite_vec.serialize_float32(qv), k),
            )
            .all()
        )
        by_id = {p.id: p for p in s.scalars(select(Policy).where(Policy.id.in_([r[0] for r in found])))}
    return [
        PolicyHit(code=by_id[rid].code, title=by_id[rid].title, snippet=_snippet(by_id[rid].body), distance=round(dist, 4))
        for rid, dist in sorted(found, key=lambda r: r[1])
        if rid in by_id and dist <= cutoff
    ]


# ------------------------------------------------------------------------------------------ evaluation
def friday_cutoff(delivery: date) -> datetime | None:
    """DEL-02: the Wednesday 18:00 before a Friday delivery; None when the delivery is not a Friday."""
    if delivery.weekday() != FRIDAY:
        return None
    return datetime.combine(delivery - timedelta(days=CUTOFF_DAYS_BEFORE), CUTOFF_TIME)


def evaluate(hit: PolicyHit, *, delivery_date: date | None, now: datetime, is_partial: bool) -> PolicyHit:
    """Attach a deterministic status where it is trivially computable (DEL-02, SHP-01); everything else is "info"."""
    status: PolicyStatus = "info"
    note: str | None = None
    if hit.code == "DEL-02" and delivery_date is not None:
        cutoff = friday_cutoff(delivery_date)
        if cutoff is not None:
            status = "on_time" if now < cutoff else "late"
            note = f"Checked {now:%a %b %d %H:%M}; cut-off {cutoff:%a %b %d %H:%M} for delivery on {delivery_date:%a %b %d}."
    elif hit.code == "SHP-01" and is_partial:
        status = "applies"
        note = "This proposal has a shortage."
    return hit.model_copy(update={"status": status, "note": note})


def collect(
    sf: sessionmaker[Session],
    embeddings: Embeddings,
    *,
    model_hits: list[PolicyHit],
    delivery_date: date | None,
    delivery_text: str | None,
    is_partial: bool,
    now: datetime,
    max_distance: float | None = None,
) -> tuple[list[PolicyHit], list[str]]:
    """Merge the model's hits with deterministic searches (delivery wish / shortage), dedupe by code, evaluate.

    Returns (hits, queries_run). Raises PolicySearchUnavailable if the index cannot answer; the caller keeps going.
    """
    queries: list[str] = []
    if delivery_date is not None or delivery_text:
        queries.append(QUERY_DELIVERY)
    if is_partial:
        queries.append(QUERY_SHORTAGE)
    merged: dict[str, PolicyHit] = {h.code: h for h in model_hits}
    for q in queries:
        for h in search_policies(sf, embeddings, q, MAX_K, max_distance):
            if h.code not in merged or h.distance < merged[h.code].distance:
                merged[h.code] = h
    ordered = sorted(merged.values(), key=lambda h: h.code)  # stable order for the UI (DEL-02 before SHP-01)
    return [evaluate(h, delivery_date=delivery_date, now=now, is_partial=is_partial) for h in ordered], queries
