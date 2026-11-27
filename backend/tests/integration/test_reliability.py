"""M3: reliability across process boundaries, multi-worker idempotency, tool failures over HTTP, tracing wiring."""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.agent.runner import AgentRunner
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.domain.models import Order, OrderItem, Product
from app.domain.schemas import ApprovalDecision, ExecutionStatus
from app.tracing import configure_tracing
from tests.conftest import FROZEN_TODAY
from tests.fakes import SPANISH_MESSAGE, ScriptedChatModel, lookup_turn, spanish_request


def _count(session_factory, model) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count(model.id)))


def _stock(session_factory, sku: str) -> int:
    with session_factory() as s:
        return s.scalar(select(Product.stock_quantity).where(Product.sku == sku))


def _decision(resp, kind: str = "APPROVE") -> ApprovalDecision:
    p = resp.proposal
    return ApprovalDecision(
        execution_id=resp.execution_id, proposal_id=p.proposal_id, proposal_version=p.version, decision=kind
    )


def _fresh_runner(settings: Settings, fake: ScriptedChatModel) -> tuple[AgentRunner, object]:
    """What a restarted process builds: a new engine, a new session factory, a new checkpoint connection."""
    engine = make_engine(settings.database_path)
    sf = make_session_factory(engine)
    return AgentRunner(settings, sf, lambda: fake, today=lambda: FROZEN_TODAY), engine


# --------------------------------------------------------------------- restart across the decision
def test_approval_resumed_by_a_new_process_creates_the_order_once(settings, session_factory):
    runner_a, eng_a = _fresh_runner(settings, ScriptedChatModel(structured=[spanish_request()]))
    proposal_resp = runner_a.run(SPANISH_MESSAGE)
    assert proposal_resp.status == ExecutionStatus.AWAITING_APPROVAL
    assert _count(session_factory, Order) == 0
    runner_a.close()  # "process A dies" while the proposal waits for a human
    eng_a.dispose()

    runner_b, eng_b = _fresh_runner(settings, ScriptedChatModel())  # no model script: approval must not need the LLM
    try:
        restored = runner_b.get(proposal_resp.execution_id)
        assert restored.status == ExecutionStatus.AWAITING_APPROVAL
        assert restored.proposal.fingerprint == proposal_resp.proposal.fingerprint
        done = runner_b.resume_decision(proposal_resp.execution_id, _decision(restored))
        assert done.status == ExecutionStatus.COMPLETED and done.order.total == Decimal("666.00")
        assert _count(session_factory, Order) == 1 and _count(session_factory, OrderItem) == 3
        assert (_stock(session_factory, "COF-ETH-001"), _stock(session_factory, "COF-BRA-001")) == (0, 130)
    finally:
        runner_b.close()
        eng_b.dispose()

    # process C replays the same approval: same order, no second write
    runner_c, eng_c = _fresh_runner(settings, ScriptedChatModel())
    try:
        again = runner_c.resume_decision(proposal_resp.execution_id, _decision(restored))
        assert again.order.id == done.order.id
        assert _count(session_factory, Order) == 1 and _stock(session_factory, "COF-BRA-001") == 130
    finally:
        runner_c.close()
        eng_c.dispose()


# --------------------------------------------------------------------- two workers, one execution
def test_two_workers_approving_the_same_execution_concurrently_create_one_order(settings, session_factory):
    """Per-execution locks are in-process; across workers the DB (BEGIN IMMEDIATE + UNIQUE execution_id) must hold."""
    runner_a, eng_a = _fresh_runner(settings, ScriptedChatModel(structured=[spanish_request()]))
    resp = runner_a.run(SPANISH_MESSAGE)
    runner_b, eng_b = _fresh_runner(settings, ScriptedChatModel())
    try:
        start = threading.Barrier(2)

        def go(runner: AgentRunner):
            start.wait()
            return runner.resume_decision(resp.execution_id, _decision(resp))

        with ThreadPoolExecutor(2) as ex:
            results = list(ex.map(go, [runner_a, runner_b]))
        assert all(r.status == ExecutionStatus.COMPLETED for r in results)
        assert len({r.order.id for r in results}) == 1
        assert _count(session_factory, Order) == 1 and _count(session_factory, OrderItem) == 3
        assert _stock(session_factory, "COF-BRA-001") == 130 and _stock(session_factory, "COF-ETH-001") == 0
    finally:
        runner_a.close()
        runner_b.close()
        eng_a.dispose()
        eng_b.dispose()


# --------------------------------------------------------------------- tool failures through HTTP
def test_partial_tool_failure_over_http_still_yields_a_deterministic_proposal(make_client, session_factory, monkeypatch):
    import app.agent.nodes as nodes

    real = nodes.run_tool

    def flaky(tool, args, *a, **k):
        if tool.name == "search_products":
            raise RuntimeError("db hiccup")
        return real(tool, args, *a, **k)

    monkeypatch.setattr(nodes, "run_tool", flaky)
    fake = ScriptedChatModel(
        structured=[spanish_request()], tool_turns=[lookup_turn("Distribuidora Norte", ["Brasil", "Colombia", "Etiopía"])]
    )
    r = make_client(fake).post("/api/agent/run", json={"message": SPANISH_MESSAGE})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "AWAITING_APPROVAL" and body["proposal"]["final_payable_amount"] == "666.00"
    assert _count(session_factory, Order) == 0


def test_total_tool_outage_over_http_fails_cleanly_and_cannot_be_approved(make_client, session_factory, break_tools):
    break_tools(None, "down")
    fake = ScriptedChatModel(
        structured=[spanish_request()], tool_turns=[lookup_turn("Distribuidora Norte", ["Brasil", "Colombia", "Etiopía"])]
    )
    c = make_client(fake)
    r = c.post("/api/agent/run", json={"message": SPANISH_MESSAGE})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "FAILED" and body["error"]["code"] == "TOOL_UNAVAILABLE"
    assert body["proposal"] is None
    got = c.get(f"/api/agent/{body['execution_id']}").json()
    assert got["status"] == "FAILED"
    d = c.post(
        f"/api/agent/{body['execution_id']}/decision",
        json={"decision": "APPROVE", "proposal_id": "x", "proposal_version": 1},
    )
    assert d.status_code == 409 and d.json()["error"]["code"] == "INVALID_STATE"
    assert _count(session_factory, Order) == 0 and _stock(session_factory, "COF-ETH-001") == 3


# --------------------------------------------------------------------- tracing wiring
@pytest.fixture
def clean_tracing_env(monkeypatch):
    for k in ("LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT", "LANGCHAIN_TRACING_V2"):
        monkeypatch.delenv(k, raising=False)
    yield
    # monkeypatch restores whatever configure_tracing wrote


def test_tracing_requires_flag_and_key(clean_tracing_env):
    base = dict(_env_file=None)
    assert Settings(langsmith_tracing=True, langsmith_api_key="", **base).tracing_enabled is False
    assert Settings(langsmith_tracing=False, langsmith_api_key="k", **base).tracing_enabled is False
    assert Settings(langsmith_tracing=True, langsmith_api_key="k", **base).tracing_enabled is True


def test_configure_tracing_off_forces_env_off_and_on_exports(clean_tracing_env):
    assert configure_tracing(Settings(langsmith_tracing=True, langsmith_api_key="", _env_file=None)) is False
    assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"
    on = Settings(langsmith_tracing=True, langsmith_api_key="test-key", langsmith_project="proj", _env_file=None)
    assert configure_tracing(on) is True
    assert os.environ["LANGSMITH_TRACING"] == "true" and os.environ["LANGSMITH_PROJECT"] == "proj"


def test_execution_id_travels_as_run_metadata_and_tag():
    cfg = AgentRunner._cfg("abc123")
    assert cfg["metadata"] == {"execution_id": "abc123"}
    assert cfg["tags"] == ["execution:abc123"]
    assert cfg["configurable"]["thread_id"] == "abc123"


def test_health_tracing_flag_follows_effective_setting(settings, session_factory, make_runner, clean_tracing_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    # LangSmith belongs to the LangGraph engine; the Agents SDK engine reports its own tracing switch instead
    on = Settings(**{**settings.model_dump(), "langsmith_tracing": True, "langsmith_api_key": "k", "agent_engine": "langgraph"}, _env_file=None)
    app = create_app(settings=on, session_factory=session_factory, runner=make_runner(ScriptedChatModel()))
    assert TestClient(app).get("/api/health").json()["tracing"] is True
    sdk_off = Settings(**{**on.model_dump(), "agent_engine": "openai-agents"}, _env_file=None)
    app = create_app(settings=sdk_off, session_factory=session_factory, runner=make_runner(ScriptedChatModel()))
    assert TestClient(app).get("/api/health").json()["tracing"] is False  # LangSmith flag is irrelevant here
    sdk_on = Settings(**{**sdk_off.model_dump(), "agents_tracing": True, "openai_api_key": "k"}, _env_file=None)
    app = create_app(settings=sdk_on, session_factory=session_factory, runner=make_runner(ScriptedChatModel()))
    assert TestClient(app).get("/api/health").json()["tracing"] is True


# --------------------------------------------------------------------- another worker mid-approval
def test_decision_waits_for_an_approval_in_flight_in_another_worker(make_runner, engine):
    """Checkpoint still says AWAITING_APPROVAL but the next step is persist_order: another process is writing.

    LangGraph-specific (it checkpoints between nodes). The Agents SDK engine saves state once, at the end of a step,
    so there is no such window; its multi-worker safety is covered by tests/integration/test_sdk_engine.py.
    """
    import pytest
    from types import SimpleNamespace

    if engine != "langgraph":
        pytest.skip("LangGraph checkpoint window; see test_sdk_engine.py for the SDK engine")

    runner = make_runner(ScriptedChatModel())
    in_flight = SimpleNamespace(values={"status": ExecutionStatus.AWAITING_APPROVAL}, next=("persist_order",))
    done = SimpleNamespace(values={"status": ExecutionStatus.COMPLETED}, next=())
    snaps = iter([in_flight, in_flight, done])
    runner.graph = SimpleNamespace(get_state=lambda cfg: next(snaps))
    assert runner._settled_state({}, timeout=2).values["status"] == ExecutionStatus.COMPLETED

    # a proposal that is genuinely waiting for a human is returned immediately (no waiting)
    waiting = SimpleNamespace(values={"status": ExecutionStatus.AWAITING_APPROVAL}, next=("await_approval",))
    runner.graph = SimpleNamespace(get_state=lambda cfg: waiting)
    assert runner._settled_state({}, timeout=2) is waiting
