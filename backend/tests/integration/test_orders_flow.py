"""M2: approval, persist_order, idempotency, stale versions, concurrency, rollback, orders API."""
from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.domain.models import Order, OrderItem, Product
from app.services import order_service
from tests.fakes import (
    SPANISH_MESSAGE,
    ScriptedChatModel,
    lookup_turn,
    request,
    spanish_request,
)


def stock(session_factory, sku: str) -> int:
    with session_factory() as s:
        return s.scalar(select(Product.stock_quantity).where(Product.sku == sku))


def set_stock(session_factory, sku: str, qty: int) -> None:
    with session_factory() as s:
        s.execute(text("UPDATE products SET stock_quantity=:q WHERE sku=:s"), {"q": qty, "s": sku})
        s.commit()


def order_count(session_factory) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count(Order.id)))


def run_spanish(client) -> dict:
    r = client.post("/api/agent/run", json={"message": SPANISH_MESSAGE})
    assert r.status_code == 200, r.text
    return r.json()


def decide(client, body: dict, decision: str = "APPROVE", version: int | None = None, proposal_id: str | None = None):
    p = body["proposal"]
    return client.post(
        f"/api/agent/{body['execution_id']}/decision",
        json={
            "decision": decision,
            "proposal_id": proposal_id or p["proposal_id"],
            "proposal_version": version if version is not None else p["version"],
        },
    )


@pytest.fixture
def client(make_client):
    return make_client(ScriptedChatModel(structured=[spanish_request()]))


# ------------------------------------------------------------------------------ approve / reject
def test_approve_creates_order_and_decrements_stock(client, session_factory):
    body = run_spanish(client)
    assert (stock(session_factory, "COF-ETH-001"), stock(session_factory, "COF-BRA-001")) == (3, 150)

    r = decide(client, body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "COMPLETED" and out["error"] is None
    o = out["order"]
    assert o["total"] == "666.00" and o["subtotal"] == "740.00" and o["discount_amount"] == "74.00"
    assert o["discount_percentage"] == "10.00" and o["currency"] == "USD" and o["status"] == "CONFIRMED"
    assert o["customer_name"] == "Northern Coffee Distribution" and o["execution_id"] == body["execution_id"]
    eth = next(i for i in o["items"] if i["sku"] == "COF-ETH-001")
    assert (eth["requested_quantity"], eth["fulfilled_quantity"], eth["shortage_quantity"]) == (5, 3, 2)
    assert eth["unit_price"] == "30.00" and eth["line_total"] == "90.00"
    assert out["proposal"]["version"] == 1  # the approved proposal stays visible
    assert any(e["node"] == "persist_order" for e in out["events"])

    assert stock(session_factory, "COF-ETH-001") == 0
    assert stock(session_factory, "COF-BRA-001") == 130
    assert stock(session_factory, "COF-COL-001") == 70
    assert order_count(session_factory) == 1

    # restored from the checkpoint after a "refresh"
    g = client.get(f"/api/agent/{body['execution_id']}").json()
    assert g["status"] == "COMPLETED" and g["order"]["id"] == o["id"]


def test_reject_writes_nothing(client, session_factory):
    body = run_spanish(client)
    r = decide(client, body, "REJECT")
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    assert r.json()["order"] is None
    assert order_count(session_factory) == 0
    assert stock(session_factory, "COF-ETH-001") == 3 and stock(session_factory, "COF-BRA-001") == 150
    # replaying the rejection is idempotent; approving afterwards is a conflict
    assert decide(client, body, "REJECT").status_code == 200
    r2 = decide(client, body, "APPROVE")
    assert r2.status_code == 409 and r2.json()["error"]["code"] == "INVALID_STATE"


def test_duplicate_approve_returns_same_order_one_row(client, session_factory):
    body = run_spanish(client)
    first = decide(client, body).json()
    second = decide(client, body)
    assert second.status_code == 200
    assert second.json()["status"] == "COMPLETED"
    assert second.json()["order"]["id"] == first["order"]["id"]
    assert order_count(session_factory) == 1
    assert stock(session_factory, "COF-BRA-001") == 130  # decremented once
    with session_factory() as s:
        assert s.scalar(select(func.count(OrderItem.id))) == 3


def test_concurrent_double_click_creates_one_order(client, session_factory):
    body = run_spanish(client)
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda _: decide(client, body), range(4)))
    assert all(r.status_code == 200 and r.json()["status"] == "COMPLETED" for r in res)
    assert len({r.json()["order"]["id"] for r in res}) == 1
    assert order_count(session_factory) == 1 and stock(session_factory, "COF-BRA-001") == 130


def test_create_order_is_idempotent_at_service_level(client, session_factory):
    body = run_spanish(client)
    out = decide(client, body).json()
    from app.domain.schemas import ApprovalDecision, OrderProposal

    prop = OrderProposal.model_validate(out["proposal"])
    d = ApprovalDecision(execution_id=prop.execution_id, proposal_id=prop.proposal_id,
                         proposal_version=prop.version, decision="APPROVE")
    again = order_service.create_order(session_factory, prop, d)
    assert again.id == out["order"]["id"] and order_count(session_factory) == 1
    assert stock(session_factory, "COF-ETH-001") == 0


def test_create_order_refuses_non_approval(client, session_factory):
    body = run_spanish(client)
    from app.domain.schemas import ApprovalDecision, OrderProposal

    prop = OrderProposal.model_validate(body["proposal"])
    for kw in ({"decision": "REJECT"}, {"proposal_version": 9}, {"proposal_id": "nope"}):
        base = dict(execution_id=prop.execution_id, proposal_id=prop.proposal_id,
                    proposal_version=prop.version, decision="APPROVE")
        with pytest.raises(ValueError):
            order_service.create_order(session_factory, prop, ApprovalDecision(**{**base, **kw}))
    assert order_count(session_factory) == 0


# ------------------------------------------------------------------------------ stale / versions
def test_outdated_version_is_409_with_current_proposal(client, session_factory):
    body = run_spanish(client)
    r = decide(client, body, version=7)
    assert r.status_code == 409
    e = r.json()["error"]
    assert e["code"] == "STALE_PROPOSAL" and e["correlation_id"]
    assert e["details"]["current_version"] == 1
    assert e["details"]["proposal"]["proposal_id"] == body["proposal"]["proposal_id"]
    assert e["details"]["proposal"]["final_payable_amount"] == "666.00"
    assert decide(client, body, proposal_id="not-the-id").status_code == 409
    assert order_count(session_factory) == 0 and stock(session_factory, "COF-BRA-001") == 150


def test_stock_change_between_proposal_and_approve_builds_v2(client, session_factory):
    body = run_spanish(client)
    v1 = body["proposal"]
    set_stock(session_factory, "COF-ETH-001", 2)  # fulfillable 3 -> 2: fingerprint changes

    r = decide(client, body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["order"] is None
    v2 = out["proposal"]
    assert v2["version"] == 2 and v2["fingerprint"] != v1["fingerprint"]
    assert v2["proposal_id"] != v1["proposal_id"]
    eth = next(i for i in v2["items"] if i["sku"] == "COF-ETH-001")
    assert eth["fulfillable_quantity"] == 2 and eth["shortage_quantity"] == 3
    assert v2["final_payable_amount"] == "639.00"  # (400+250+60) - 10%
    codes = {w["code"] for w in v2["warnings"]}
    assert "STOCK_CHANGED" in codes and "SHORTAGE" in codes
    assert order_count(session_factory) == 0 and stock(session_factory, "COF-BRA-001") == 150
    assert stock(session_factory, "COF-ETH-001") == 2

    # the old version can no longer be approved ...
    old = decide(client, body)
    assert old.status_code == 409 and old.json()["error"]["details"]["current_version"] == 2
    # ... v2 can
    done = decide(client, out)
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED"
    assert done.json()["order"]["total"] == "639.00"
    assert stock(session_factory, "COF-ETH-001") == 0 and stock(session_factory, "COF-BRA-001") == 130
    assert order_count(session_factory) == 1
    with session_factory() as s:
        row = s.scalars(select(Order)).one()
        assert row.proposal_version == 2 and row.proposal_fingerprint == v2["fingerprint"]


def test_stock_change_that_keeps_fulfillable_does_not_make_it_stale(client, session_factory):
    body = run_spanish(client)
    set_stock(session_factory, "COF-BRA-001", 140)  # still >= 20
    r = decide(client, body)
    assert r.json()["status"] == "COMPLETED"
    assert stock(session_factory, "COF-BRA-001") == 120


def test_price_and_discount_changes_make_it_stale(client, session_factory):
    body = run_spanish(client)
    with session_factory() as s:
        s.execute(text("UPDATE products SET unit_price_cents=2100 WHERE sku='COF-BRA-001'"))
        s.execute(text("UPDATE customers SET discount_bps=2000 WHERE name='Northern Coffee Distribution'"))
        s.commit()
    out = decide(client, body).json()
    assert out["status"] == "AWAITING_APPROVAL" and out["proposal"]["version"] == 2
    codes = {w["code"] for w in out["proposal"]["warnings"]}
    assert {"PRICE_CHANGED", "DISCOUNT_CHANGED"} <= codes
    assert out["proposal"]["discount_percentage"] == "20.00"
    assert order_count(session_factory) == 0


def test_everything_out_of_stock_by_approval_time_is_nothing_fulfillable(client, session_factory):
    body = run_spanish(client)
    for sku in ("COF-BRA-001", "COF-COL-001", "COF-ETH-001"):
        set_stock(session_factory, sku, 0)
    out = decide(client, body).json()
    assert out["status"] == "FAILED" and out["error"]["code"] == "NOTHING_FULFILLABLE"
    assert order_count(session_factory) == 0


# ------------------------------------------------------------------------------ concurrency
def _two_executions(make_client):
    fake = ScriptedChatModel(structured=[spanish_request(), spanish_request()])
    c = make_client(fake)
    return c, run_spanish(c), run_spanish(c)


@pytest.mark.parametrize("rendezvous", [False, True], ids=["free-running", "forced-overlap"])
def test_two_executions_compete_for_ethiopia(make_client, session_factory, monkeypatch, rendezvous):
    c, a, b = _two_executions(make_client)
    assert a["execution_id"] != b["execution_id"]
    if rendezvous:
        # Both transactions try to reach the point "fingerprint checked, about to write" together.
        # With BEGIN IMMEDIATE the second one is blocked at BEGIN (barrier times out, harmlessly);
        # with a deferred BEGIN both would pass the recheck on the same snapshot.
        barrier = threading.Barrier(2, timeout=1.0)

        def hook(conn):
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                pass

        monkeypatch.setattr(order_service, "_after_recheck", hook)

    start = threading.Barrier(2)

    def go(body):
        start.wait()
        return decide(c, body)

    with ThreadPoolExecutor(2) as ex:
        ra, rb = list(ex.map(go, [a, b]))
    results = [ra, rb]
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    statuses = sorted(r.json()["status"] for r in results)
    assert statuses == ["AWAITING_APPROVAL", "COMPLETED"]
    loser = next(r.json() for r in results if r.json()["status"] == "AWAITING_APPROVAL")
    winner = next(r.json() for r in results if r.json()["status"] == "COMPLETED")
    # exactly one order got the 3 boxes
    assert order_count(session_factory) == 1
    assert next(i for i in winner["order"]["items"] if i["sku"] == "COF-ETH-001")["fulfilled_quantity"] == 3
    # the other became a new version that reflects zero stock
    assert loser["proposal"]["version"] == 2
    leth = next(i for i in loser["proposal"]["items"] if i["sku"] == "COF-ETH-001")
    assert leth["fulfillable_quantity"] == 0 and "STOCK_CHANGED" in {w["code"] for w in loser["proposal"]["warnings"]}
    assert stock(session_factory, "COF-ETH-001") == 0  # never negative
    assert stock(session_factory, "COF-BRA-001") == 130  # decremented once, not twice


def test_begin_immediate_really_holds_the_write_lock(client, session_factory, settings, monkeypatch):
    body = run_spanish(client)
    seen: dict[str, object] = {}

    def probe(conn):
        other = sqlite3.connect(settings.database_path, timeout=0, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            seen["blocked"] = False
        except sqlite3.OperationalError as e:
            seen["blocked"] = "locked" in str(e)
        finally:
            other.close()
        # readers are not blocked in WAL
        seen["read_ok"] = bool(sqlite3.connect(settings.database_path, timeout=0).execute("SELECT 1").fetchone())

    monkeypatch.setattr(order_service, "_after_recheck", probe)
    assert decide(client, body).json()["status"] == "COMPLETED"
    assert seen == {"blocked": True, "read_ok": True}


def test_stock_guard_is_the_last_line_of_defense(client, session_factory, monkeypatch):
    """Stock changes AFTER the fingerprint recheck inside the lock: the conditional UPDATE must refuse.

    Brazil (150) is decremented first and Ethiopia fails, so a missing rollback would show up as Brazil 130.
    """
    body = run_spanish(client)

    def sabotage(conn):
        conn.execute(text("UPDATE products SET stock_quantity = 1 WHERE sku = 'COF-ETH-001'"))

    monkeypatch.setattr(order_service, "_after_recheck", sabotage)
    r = decide(client, body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["proposal"]["version"] == 2
    eth = next(i for i in out["proposal"]["items"] if i["sku"] == "COF-ETH-001")
    assert eth["fulfillable_quantity"] == 1
    # the sabotage UPDATE was rolled back with everything else: stock is as before
    assert stock(session_factory, "COF-ETH-001") == 3 and stock(session_factory, "COF-BRA-001") == 150
    assert order_count(session_factory) == 0


# ------------------------------------------------------------------------------ failure / rollback
def test_persist_failure_rolls_back_and_fails_cleanly(client, session_factory, monkeypatch):
    body = run_spanish(client)

    def boom(conn, order_id, fresh):
        raise OperationalError("INSERT", {}, Exception("disk I/O error"))

    monkeypatch.setattr(order_service, "_insert_items", boom)
    r = decide(client, body)
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "FAILED" and out["error"]["code"] == "PERSISTENCE_ERROR"
    assert out["order"] is None
    # stock was decremented inside the transaction before the failure: it must be restored
    assert stock(session_factory, "COF-BRA-001") == 150 and stock(session_factory, "COF-ETH-001") == 3
    assert order_count(session_factory) == 0
    with session_factory() as s:
        assert s.scalar(select(func.count(OrderItem.id))) == 0
    # nothing is left locked: a new order for another execution still works
    monkeypatch.undo()
    assert order_service.list_orders(session_factory) == []


# ------------------------------------------------------------------------------ nothing fulfillable
def test_nothing_fulfillable_fails_without_offering_approval(make_client, session_factory):
    fake = ScriptedChatModel(structured=[request("Independent Coffee Shop", [("Peru coffee", 5)])])
    c = make_client(fake)
    r = c.post("/api/agent/run", json={"message": "Hi, Independent Coffee Shop here. We need 5 boxes of Peru coffee."})
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "FAILED"
    assert out["error"]["code"] == "NOTHING_FULFILLABLE"
    assert "Peru Coffee" in out["message"] and "0 in stock" in out["message"]
    assert out["proposal"] is not None  # kept for display
    assert out["proposal"]["final_payable_amount"] == "0.00"
    assert {w["code"] for w in out["proposal"]["warnings"]} == {"OUT_OF_STOCK"}
    d = decide(c, out)
    assert d.status_code == 409 and d.json()["error"]["code"] == "INVALID_STATE"
    assert order_count(session_factory) == 0
    g = c.get(f"/api/agent/{out['execution_id']}").json()
    assert g["status"] == "FAILED" and g["proposal"] is not None


# ------------------------------------------------------------------------------ clarify endpoint
def test_clarify_endpoint_happy_path_and_conflicts(make_client):
    fake = ScriptedChatModel(
        structured=[
            request("Central Coffee", [("Guatemala", None), ("House Blend", 8)]),
            request("Central Coffee", [("Guatemala", 12), ("House Blend", 8)]),
        ]
    )
    c = make_client(fake)
    first = c.post("/api/agent/run", json={"message": "Central Coffee here, some Guatemala and 8 blend"}).json()
    assert first["status"] == "NEEDS_CLARIFICATION" and first["clarification_question"]
    eid = first["execution_id"]

    assert c.post(f"/api/agent/{eid}/clarify", json={"message": "  "}).status_code == 422
    assert c.post(f"/api/agent/{eid}/clarify", json={"message": "x" * 5000}).status_code == 413
    assert c.post("/api/agent/nope/clarify", json={"message": "12"}).status_code == 404
    assert c.post("/api/agent/nope/clarify", json={"message": "12"}).json()["error"]["code"] == "EXECUTION_NOT_FOUND"

    r = c.post(f"/api/agent/{eid}/clarify", json={"message": "12 boxes of Guatemala."})
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["proposal"]["version"] == 1
    assert out["metrics"]["clarification_rounds"] == 1

    again = c.post(f"/api/agent/{eid}/clarify", json={"message": "again"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_STATE"


def test_decision_while_clarifying_is_409_and_unknown_is_404(make_client):
    c = make_client(ScriptedChatModel(structured=[request(None, [("Brasil", 1)])]))
    first = c.post("/api/agent/run", json={"message": "send me brasil"}).json()
    assert first["status"] == "NEEDS_CLARIFICATION"
    body = {"decision": "APPROVE", "proposal_id": "x", "proposal_version": 1}
    r = c.post(f"/api/agent/{first['execution_id']}/decision", json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"
    assert r.json()["error"]["details"]["status"] == "NEEDS_CLARIFICATION"
    nf = c.post("/api/agent/missing/decision", json=body)
    assert nf.status_code == 404 and nf.json()["error"]["code"] == "EXECUTION_NOT_FOUND"
    bad = c.post(f"/api/agent/{first['execution_id']}/decision", json={"decision": "MAYBE", "proposal_id": "x", "proposal_version": 1})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "VALIDATION_ERROR"


def test_decision_on_completed_with_other_version_or_reject(client):
    body = run_spanish(client)
    assert decide(client, body).status_code == 200
    r = decide(client, body, version=2)
    assert r.status_code == 409 and r.json()["error"]["code"] == "STALE_PROPOSAL"
    r = decide(client, body, "REJECT")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"


# ------------------------------------------------------------------------------ orders endpoints
def test_orders_endpoints(make_client, session_factory):
    fake = ScriptedChatModel(
        structured=[
            spanish_request(),
            request("Urban Café", [("House Blend", 10)]),
        ]
    )
    c = make_client(fake)
    assert c.get("/api/orders").json() == []
    a = decide(c, run_spanish(c)).json()["order"]
    b_run = c.post("/api/agent/run", json={"message": "Urban Café, 10 blend"}).json()
    b = decide(c, b_run).json()["order"]

    lst = c.get("/api/orders")
    assert lst.status_code == 200
    ids = [o["id"] for o in lst.json()]
    assert ids == [b["id"], a["id"]]  # newest first
    assert b["total"] == "153.00" and b["discount_percentage"] == "15.00"
    one = c.get(f"/api/orders/{a['id']}")
    assert one.status_code == 200 and len(one.json()["items"]) == 3 and one.json()["total"] == "666.00"
    assert one.json()["created_at"].endswith("Z")
    nf = c.get("/api/orders/9999")
    assert nf.status_code == 404 and nf.json()["error"]["code"] == "ORDER_NOT_FOUND"
    assert c.get("/api/orders/abc").status_code == 422


def test_lines_with_zero_fulfillable_are_stored_as_shortage(make_client, session_factory):
    fake = ScriptedChatModel(structured=[request("Independent Coffee Shop", [("Peru coffee", 5), ("Brasil", 2)])])
    c = make_client(fake)
    out = c.post("/api/agent/run", json={"message": "peru and brasil"}).json()
    assert out["status"] == "AWAITING_APPROVAL" and out["proposal"]["final_payable_amount"] == "40.00"
    o = decide(c, out).json()["order"]
    peru = next(i for i in o["items"] if i["sku"] == "COF-PER-001")
    assert (peru["requested_quantity"], peru["fulfilled_quantity"], peru["shortage_quantity"]) == (5, 0, 5)
    assert peru["line_total"] == "0.00"
