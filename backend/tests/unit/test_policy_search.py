"""M4 policy search: index, retrieval, threshold, deterministic evaluation, loud failures."""
from __future__ import annotations

import json
import math
from datetime import date, datetime

import pytest
from langchain_core.embeddings import Embeddings
from pydantic import ValidationError

from app.agent.tools import make_tools, run_tool
from app.domain.schemas import PolicyHit
from app.llm import HashEmbeddings, embedding_id, get_embeddings
from app.config import Settings
from app.services import policy_search as ps

WED_NOON = datetime(2026, 11, 25, 12, 0)
FRI = date(2026, 11, 27)


class TinyEmbeddings(Embeddings):
    """A different embedder (dimension 8) to prove a mismatch is detected."""

    model_id = "tiny-test-8"

    def embed_documents(self, texts):
        return [[1.0] + [0.0] * 7 for _ in texts]

    def embed_query(self, text):
        return [1.0] + [0.0] * 7


def hit(code: str) -> PolicyHit:
    return PolicyHit(code=code, title=code, snippet="x", distance=0.1)


# ---------------------------------------------------------------- policy file
def test_policy_file_is_complete_and_synthetic():
    pols = {p["code"]: p for p in ps.load_policy_file()}
    assert 9 <= len(pols) <= 12
    assert {"DEL-01", "DEL-02", "DEL-03", "SHP-01", "SHP-02", "DSC-01", "DSC-02", "MIN-01", "PAY-01", "RET-01"} <= set(pols)
    assert "Wednesday 18:00" in pols["DEL-02"]["body"] and "Friday" in pols["DEL-02"]["body"]
    assert "not backordered automatically" in pols["SHP-01"]["body"]
    assert "only from the customer agreement on file" in pols["DSC-01"]["body"]


# ---------------------------------------------------------------- embeddings
def test_hash_embeddings_are_deterministic_normalised_and_labelled_offline():
    e = HashEmbeddings()
    a, b = e.embed_query("Friday delivery"), e.embed_query("Friday delivery")
    assert a == b and len(a) == HashEmbeddings.DIM
    assert math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-9)
    assert e.is_offline and "offline" in embedding_id(e)


def test_get_embeddings_modes():
    assert isinstance(get_embeddings(Settings(_env_file=None, llm_mode="fake", openai_api_key="sk-test")), HashEmbeddings)
    assert isinstance(get_embeddings(Settings(_env_file=None, openai_api_key="")), HashEmbeddings)
    assert isinstance(get_embeddings(Settings(_env_file=None, openai_api_key="k", embeddings_mode="hash")), HashEmbeddings)
    real = get_embeddings(Settings(_env_file=None, openai_api_key="k", openai_embedding_model="text-embedding-3-small"))
    assert type(real).__name__ == "OpenAIEmbeddings" and embedding_id(real) == "openai:text-embedding-3-small"  # constructed, never called


# ---------------------------------------------------------------- retrieval
def test_search_ranks_the_right_policy_first(session_factory):
    emb = HashEmbeddings()
    top = lambda q: [h.code for h in ps.search_policies(session_factory, emb, q)]  # noqa: E731
    assert top("Friday delivery cut-off approval")[0] == "DEL-02"
    assert top("partial shipment shortage")[0] == "SHP-01"
    assert top("discount requested in a message")[0] == "DSC-01"
    assert top("payment terms")[0] == "PAY-01"
    r = ps.search_policies(session_factory, emb, "delivery shipment discount payment returns minimum", k=10)
    assert len(r) <= ps.MAX_K and [h.distance for h in r] == sorted(h.distance for h in r)


def test_threshold_drops_unrelated_queries(session_factory):
    emb = HashEmbeddings()
    assert ps.search_policies(session_factory, emb, "how far is the moon from mars") == []
    assert ps.search_policies(session_factory, emb, "how far is the moon from mars", max_distance=2.0) != []


def test_empty_query_rejected(session_factory):
    with pytest.raises(ValueError):
        ps.search_policies(session_factory, HashEmbeddings(), "   ")


# ---------------------------------------------------------------- loud failures
def test_dimension_or_model_mismatch_fails_loudly_then_reembed_heals(session_factory):
    with session_factory() as s:
        ps.rebuild_index(s, TinyEmbeddings())
    with pytest.raises(ps.PolicySearchUnavailable, match="scripts.seed --reembed"):
        ps.search_policies(session_factory, HashEmbeddings(), "Friday delivery")  # index built with another embedder
    with session_factory() as s:
        ps.rebuild_index(s, HashEmbeddings())
    assert ps.search_policies(session_factory, HashEmbeddings(), "Friday delivery")[0].code == "DEL-02"


def test_same_model_id_but_wrong_dimension_is_caught(session_factory):
    class Liar(TinyEmbeddings):
        model_id = embedding_id(HashEmbeddings())  # claims to be the hash embedder, but is 8-dim

    with session_factory() as s:
        ps.rebuild_index(s, HashEmbeddings())
    with pytest.raises(ps.PolicySearchUnavailable, match="dimension mismatch"):
        ps.search_policies(session_factory, Liar(), "Friday delivery")


def test_missing_index_fails_loudly(session_factory):
    with session_factory() as s:
        s.connection().exec_driver_sql("drop table policy_vec")
        s.connection().exec_driver_sql("delete from policy_index_meta")
        s.commit()
    with pytest.raises(ps.PolicySearchUnavailable, match="empty"):
        ps.search_policies(session_factory, HashEmbeddings(), "Friday delivery")


# ---------------------------------------------------------------- deterministic evaluation
def ev(code, **kw):
    base = dict(delivery_date=FRI, now=WED_NOON, is_partial=False)
    return ps.evaluate(hit(code), **{**base, **kw})


def test_del02_on_time_and_late_boundaries():
    assert ev("DEL-02").status == "on_time" and "cut-off Wed Nov 25 18:00" in ev("DEL-02").note
    assert ev("DEL-02", now=datetime(2026, 11, 25, 17, 59)).status == "on_time"
    assert ev("DEL-02", now=datetime(2026, 11, 25, 18, 0)).status == "late"  # approval must be BEFORE 18:00
    assert ev("DEL-02", now=datetime(2026, 11, 26, 9, 0)).status == "late"


def test_del02_is_info_when_not_a_friday_delivery():
    assert ev("DEL-02", delivery_date=date(2026, 11, 26)).status == "info"
    assert ev("DEL-02", delivery_date=None).status == "info"


def test_shp01_applies_only_for_partial_and_others_are_info():
    assert ev("SHP-01", is_partial=True).status == "applies"
    assert ev("SHP-01", is_partial=False).status == "info"
    for code in ("DSC-01", "PAY-01", "DEL-01"):
        assert ev(code, is_partial=True).status == "info"


def test_collect_dedupes_by_code_and_merges_model_hits(session_factory):
    model = [PolicyHit(code="DEL-02", title="t", snippet="s", distance=0.9), hit("PAY-01")]
    hits, queries = ps.collect(session_factory, HashEmbeddings(), model_hits=model, delivery_date=FRI, delivery_text="Friday",
                               is_partial=True, now=WED_NOON)
    codes = [h.code for h in hits]
    assert len(codes) == len(set(codes)) and {"DEL-02", "SHP-01", "PAY-01"} <= set(codes)
    assert len(queries) == 2
    assert next(h for h in hits if h.code == "DEL-02").distance < 0.9  # the closer deterministic hit wins
    assert {h.code: h.status for h in hits}["DEL-02"] == "on_time"


def test_no_delivery_and_no_shortage_runs_no_deterministic_search(session_factory):
    hits, queries = ps.collect(session_factory, HashEmbeddings(), model_hits=[], delivery_date=None, delivery_text=None,
                               is_partial=False, now=WED_NOON)
    assert hits == [] and queries == []


# ---------------------------------------------------------------- the tool contract
def test_search_policies_tool_contract(session_factory):
    tools = {t.name: t for t in make_tools(session_factory, HashEmbeddings())}
    r = run_tool(tools["search_policies"], {"query": "Friday delivery cut-off", "k": 2})
    assert r.hits[0].code == "DEL-02" and r.hits[0].status == "info" and len(r.hits) <= 2
    with pytest.raises(ValidationError):
        tools["search_policies"].invoke({"query": "x" * 201})
    with pytest.raises(ValidationError):
        tools["search_policies"].invoke({"query": "ok", "k": 4})
    with pytest.raises(ValidationError):
        tools["search_policies"].invoke({"query": ""})
    assert "search_policies" not in {t.name for t in make_tools(session_factory)}  # disabled -> not offered


def test_policy_hit_json_roundtrip():
    h = ev("DEL-02")
    assert PolicyHit.model_validate(json.loads(h.model_dump_json())) == h
