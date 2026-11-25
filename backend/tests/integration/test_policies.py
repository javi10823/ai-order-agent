"""M4 end to end: policies appear with the proposal, are deterministic, and never change money, stock or status."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select

from app.agent.runner import AgentRunner
from app.config import Settings
from app.database import init_db, make_engine, make_session_factory
from app.domain.models import Order, Product
from app.llm import HashEmbeddings
from scripts.seed import seed_database
from tests.fakes import SPANISH_MESSAGE, ScriptedChatModel, lookup_turn, request, spanish_request
from tests.conftest import FROZEN_TODAY


def eth_fake(policy_call: bool = True) -> ScriptedChatModel:
    turn = lookup_turn("Distribuidora Norte", ["Brasil", "Colombia", "Etiopía"])
    if policy_call:
        turn = [*turn, ("search_policies", {"query": "Friday delivery, partial shipment"})]
    return ScriptedChatModel(structured=[spanish_request()], tool_turns=[turn])


def run_b(client):
    r = client.post("/api/agent/run", json={"message": SPANISH_MESSAGE})
    assert r.status_code == 200
    return r.json()


def test_ethiopia_scenario_shows_del02_and_shp01(make_client):
    b = run_b(make_client(eth_fake()))
    by = {h["code"]: h for h in b["policy_hits"]}
    assert by["DEL-02"]["status"] == "on_time" and by["SHP-01"]["status"] == "applies"
    assert "not backordered automatically" in by["SHP-01"]["snippet"]
    assert len(by) == len(b["policy_hits"])  # deduped by code
    assert [h["code"] for h in b["policy_hits"]] == sorted(by)  # stable order: DEL-02 before SHP-01
    titles = [e["title"] for e in b["events"] if e["kind"] == "tool"]
    assert titles.count("Policies retrieved") == 2  # the model's tool call + the deterministic pass
    model_ev = next(e for e in b["events"] if e["title"] == "Policies retrieved" and e["node"] == "resolve")
    assert model_ev["detail"].startswith('search_policies("Friday delivery, partial shipment")') and "hit(s)" in model_ev["detail"]
    assert b["metrics"]["tool_calls"] == 5  # customer + 3 products + search_policies: counted in the budget


def test_deterministic_pass_works_when_the_model_never_calls_the_tool(make_client):
    b = run_b(make_client(eth_fake(policy_call=False)))
    assert {"DEL-02", "SHP-01"} <= {h["code"] for h in b["policy_hits"]}
    assert b["metrics"]["tool_calls"] == 4


def test_del02_late_after_wednesday_18(make_runner):
    runner = make_runner(eth_fake(False))  # only to borrow the temp DB + settings
    late = AgentRunner(runner.settings, runner.session_factory, lambda: eth_fake(False),
                       checkpoint_path=runner.settings.checkpoint_path + ".late", today=lambda: FROZEN_TODAY,
                       now=lambda: datetime(2026, 11, 25, 18, 30))
    try:
        resp = late.run(SPANISH_MESSAGE)
    finally:
        late.close()
    assert {h.code: h.status for h in resp.policy_hits}["DEL-02"] == "late"


def test_no_policies_without_delivery_or_shortage(make_client):
    fake = ScriptedChatModel(structured=[request("Distribuidora Norte", [("Brasil", 5)])],
                             tool_turns=[lookup_turn("Distribuidora Norte", ["Brasil"])])
    r = make_client(fake).post("/api/agent/run", json={"message": "5 Brasil"}).json()
    assert r["status"] == "AWAITING_APPROVAL" and r["policy_hits"] == []


def test_broken_index_never_blocks_the_order(make_client, session_factory):
    with session_factory() as s:
        s.connection().exec_driver_sql("delete from policy_index_meta")
        s.commit()
    b = run_b(make_client(eth_fake()))
    assert b["status"] == "AWAITING_APPROVAL" and b["proposal"]["final_payable_amount"] == "666.00"
    assert b["policy_hits"] == []
    assert any(e["title"] == "Policy search unavailable" and "--reembed" in e["detail"] for e in b["events"])


# ---------------------------------------------------------------- the invariant
def _world(tmp_path, name: str, *, enabled: bool):
    settings = Settings(_env_file=None, database_path=str(tmp_path / f"{name}.db"),
                        checkpoint_path=str(tmp_path / f"{name}-cp.db"), policy_search_enabled=enabled)
    engine = make_engine(settings.database_path)
    init_db(engine)
    sf = make_session_factory(engine)
    with sf() as s:
        seed_database(s, HashEmbeddings())
    runner = AgentRunner(settings, sf, lambda: eth_fake(enabled), today=lambda: FROZEN_TODAY)
    return runner, sf, engine


def test_policies_change_no_money_stock_or_status(tmp_path):
    out = {}
    for name, enabled in (("on", True), ("off", False)):
        runner, sf, engine = _world(tmp_path, name, enabled=enabled)
        try:
            r = runner.run(SPANISH_MESSAGE)
            p = r.proposal
            from app.domain.schemas import ApprovalDecision

            done = runner.resume_decision(
                r.execution_id,
                ApprovalDecision(execution_id=r.execution_id, proposal_id=p.proposal_id, proposal_version=p.version, decision="APPROVE"),
            )
            with sf() as s:
                stock = {x.sku: x.stock_quantity for x in s.scalars(select(Product))}
                orders = [(o.total_cents, o.discount_cents, o.subtotal_cents) for o in s.scalars(select(Order))]
            out[name] = dict(
                status=(r.status, done.status),
                money=p.model_dump(include={"requested_subtotal", "requested_discount", "requested_total", "fulfillable_subtotal",
                                            "discount_percentage", "discount_amount", "final_payable_amount", "fingerprint",
                                            "is_partial", "requires_approval", "version", "requested_delivery_date"}),
                lines=[(i.sku, i.requested_quantity, i.fulfillable_quantity, i.shortage_quantity, i.unit_price) for i in p.items],
                warnings=[w.code for w in p.warnings],
                stock=stock, orders=orders, hits=len(r.policy_hits),
            )
        finally:
            runner.close()
            engine.dispose()
    assert out["on"]["hits"] >= 2 and out["off"]["hits"] == 0  # the feature really was on / off
    for k in ("status", "money", "lines", "warnings", "stock", "orders"):
        assert out["on"][k] == out["off"][k], k
    assert out["on"]["money"]["final_payable_amount"] == Decimal("666.00")
    assert out["on"]["stock"]["COF-ETH-001"] == 0
