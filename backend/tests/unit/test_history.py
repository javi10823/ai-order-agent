"""Customer memory: "lo de siempre", quantity anomalies and usual items missing (deterministic)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.domain import history
from app.domain.models import Customer, Order, OrderItem, Product
from app.domain.schemas import ExtractedPurchaseRequest, RequestedItem, WarningCode
from app.domain.validation import validate_request


def _add_orders(session, customer_name: str, orders: list[dict[str, int]]) -> None:
    """orders: newest LAST in the list (inserted oldest first); each dict maps product name -> requested qty."""
    cust = session.scalar(select(Customer).where(Customer.name == customer_name))
    prods = {p.name: p for p in session.scalars(select(Product))}
    base = datetime(2026, 10, 1, 9, 0)
    for i, items in enumerate(orders):
        o = Order(
            execution_id=f"hist-{customer_name}-{i}", proposal_fingerprint="x", proposal_version=1, customer_id=cust.id,
            subtotal_cents=0, discount_bps=0, discount_cents=0, total_cents=0, currency="USD", status="CONFIRMED",
            created_at=base + timedelta(days=7 * i),
        )
        session.add(o)
        session.flush()
        for name, qty in items.items():
            p = prods[name]
            session.add(OrderItem(order_id=o.id, product_id=p.id, requested_quantity=qty, fulfilled_quantity=qty,
                                  shortage_quantity=0, unit_price_cents=p.unit_price_cents, line_total_cents=p.unit_price_cents * qty))
    session.commit()


USUAL = {"Brazil Coffee": 20, "Colombia Coffee": 10}
NORTHERN = "Northern Coffee Distribution"


def _req(items: list[tuple[str, int]], **kw) -> ExtractedPurchaseRequest:
    return ExtractedPurchaseRequest(customer_reference="Northern", items=[RequestedItem(product_reference=n, quantity=q, unit="boxes") for n, q in items], **kw)


def test_usual_order_is_rebuilt_from_the_last_order(session):
    _add_orders(session, NORTHERN, [USUAL, USUAL, {"Brazil Coffee": 25, "Colombia Coffee": 12}])
    out = validate_request(session, ExtractedPurchaseRequest(customer_reference="Northern", repeat_last_order=True))
    assert not out.errors
    assert {ln.name: ln.requested for ln in out.lines} == {"Brazil Coffee": 25, "Colombia Coffee": 12}  # the LAST order, not an average
    assert [w.code for w in out.warnings] == [WarningCode.REORDER_FROM_HISTORY]
    assert out.warnings[0].params["order_id"] == 3


def test_usual_order_without_history_asks_for_the_products(session):
    out = validate_request(session, ExtractedPurchaseRequest(customer_reference="Northern", repeat_last_order=True))
    assert [e.code.value for e in out.errors] == ["NO_ITEMS"]


def test_explicit_items_win_over_the_repeat_flag(session):
    _add_orders(session, NORTHERN, [USUAL] * 3)
    out = validate_request(session, _req([("Guatemala", 5)], repeat_last_order=True))
    assert [ln.name for ln in out.lines] == ["Guatemala Coffee"]
    assert WarningCode.REORDER_FROM_HISTORY not in {w.code for w in out.warnings}


def test_quantity_far_above_usual_is_flagged_as_a_possible_typo(session):
    _add_orders(session, NORTHERN, [USUAL] * 4)
    out = validate_request(session, _req([("Brazil", 200), ("Colombia", 10)]))
    (w,) = [w for w in out.warnings if w.code == WarningCode.QUANTITY_ANOMALY]
    assert w.params == {"name": "Brazil Coffee", "requested": 200, "usual": 20, "orders": 4}


@pytest.mark.parametrize("qty", [20, 30, 79])  # normal variation and just under 4x
def test_normal_variation_is_not_flagged(session, qty):
    _add_orders(session, NORTHERN, [USUAL] * 4)
    out = validate_request(session, _req([("Brazil", qty), ("Colombia", 10)]))
    assert not [w for w in out.warnings if w.code == WarningCode.QUANTITY_ANOMALY]


def test_small_absolute_jump_is_not_flagged(session):
    _add_orders(session, NORTHERN, [{"Brazil Coffee": 2, "Colombia Coffee": 10}] * 4)
    out = validate_request(session, _req([("Brazil", 9), ("Colombia", 10)]))  # 4.5x but only 7 boxes more
    assert not [w for w in out.warnings if w.code == WarningCode.QUANTITY_ANOMALY]


def test_usual_item_missing_is_reported_and_capped(session):
    _add_orders(session, NORTHERN, [USUAL] * 4)
    out = validate_request(session, _req([("Brazil", 20)]))
    (w,) = [w for w in out.warnings if w.code == WarningCode.USUAL_ITEM_MISSING]
    assert w.params == {"name": "Colombia Coffee", "in_orders": 4, "of_orders": 4}


def test_no_claims_with_too_little_history(session):
    _add_orders(session, NORTHERN, [USUAL] * 2)  # fewer than MIN_ORDERS_FOR_PATTERNS
    out = validate_request(session, _req([("Brazil", 500)]))
    assert not [w for w in out.warnings if w.code in (WarningCode.QUANTITY_ANOMALY, WarningCode.USUAL_ITEM_MISSING)]
    assert history.MIN_ORDERS_FOR_PATTERNS == 3


def test_history_is_per_customer(session):
    _add_orders(session, NORTHERN, [USUAL] * 4)
    out = validate_request(session, ExtractedPurchaseRequest(customer_reference="Central Coffee", items=[RequestedItem(product_reference="Brazil", quantity=500, unit="boxes")]))
    assert not [w for w in out.warnings if w.code == WarningCode.QUANTITY_ANOMALY]
