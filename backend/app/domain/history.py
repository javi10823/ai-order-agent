"""Customer memory: what each customer usually orders, read from past orders (deterministic, no LLM).

Used for three things, all advisory except the "usual order" shortcut, which still needs human approval:
  * "lo de siempre" / "same as last time": the items of the customer's last order;
  * QUANTITY_ANOMALY: this line is far above what the customer normally orders (a likely typo);
  * USUAL_ITEM_MISSING: a product the customer almost always orders is not in this order.
Past orders are read with their REQUESTED quantities (what the customer asked for, not what was in stock).
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import Order, OrderItem, Product
from app.domain.pricing import LineInput
from app.domain.schemas import OrderWarning, WarningCode

HISTORY_WINDOW = 12  # most recent orders considered
MIN_ORDERS_FOR_PATTERNS = 3  # fewer past orders: no claims about "usual"
ANOMALY_RATIO = 4.0  # at least this many times the usual quantity ...
ANOMALY_MIN_EXTRA = 20  # ... and at least this many boxes more (so 2 -> 9 is not flagged)
USUAL_SHARE = 0.7  # a product in >= 70% of recent orders is "usual"
MAX_MISSING_REPORTED = 2


@dataclass(frozen=True)
class PastOrder:
    id: int
    created_at: datetime
    items: dict[int, int]  # product_id -> requested quantity


@dataclass(frozen=True)
class CustomerHistory:
    orders: list[PastOrder]  # most recent first
    product_names: dict[int, str]

    @property
    def count(self) -> int:
        return len(self.orders)

    def quantities(self, product_id: int) -> list[int]:
        return [o.items[product_id] for o in self.orders if product_id in o.items]

    def usual_products(self) -> list[int]:
        if self.count < MIN_ORDERS_FOR_PATTERNS:
            return []
        ids = {p for o in self.orders for p in o.items}
        return sorted(p for p in ids if len(self.quantities(p)) / self.count >= USUAL_SHARE)


def load_history(session: Session, customer_id: int) -> CustomerHistory:
    orders = list(
        session.scalars(
            select(Order).where(Order.customer_id == customer_id).order_by(Order.created_at.desc(), Order.id.desc()).limit(HISTORY_WINDOW)
        )
    )
    past: list[PastOrder] = []
    for o in orders:
        rows = session.execute(select(OrderItem.product_id, OrderItem.requested_quantity).where(OrderItem.order_id == o.id)).all()
        past.append(PastOrder(id=o.id, created_at=o.created_at, items={pid: qty for pid, qty in rows}))
    names = {p.id: p.name for p in session.scalars(select(Product))}
    return CustomerHistory(orders=past, product_names=names)


def last_order_items(h: CustomerHistory) -> tuple[PastOrder, list[tuple[str, int]]] | None:
    """(last order, [(product name, quantity)]) or None when the customer has no history."""
    if not h.orders:
        return None
    last = h.orders[0]
    return last, [(h.product_names[pid], qty) for pid, qty in sorted(last.items.items()) if pid in h.product_names]


def reorder_warning(order: PastOrder) -> OrderWarning:
    day = order.created_at.date().isoformat()
    return OrderWarning(
        code=WarningCode.REORDER_FROM_HISTORY,
        message=f"Built from the customer's last order (#{order.id}, {day}). Check it is what they want.",
        params={"order_id": order.id, "date": day},
        module="history.py",
    )


def history_warnings(h: CustomerHistory, lines: list[LineInput]) -> list[OrderWarning]:
    """QUANTITY_ANOMALY and USUAL_ITEM_MISSING. Silent until the customer has enough history."""
    if h.count < MIN_ORDERS_FOR_PATTERNS:
        return []
    out: list[OrderWarning] = []
    for ln in lines:
        past = h.quantities(ln.product_id)
        if len(past) < MIN_ORDERS_FOR_PATTERNS:
            continue
        usual = int(statistics.median(past))
        if usual > 0 and ln.requested >= ANOMALY_RATIO * usual and ln.requested - usual >= ANOMALY_MIN_EXTRA:
            out.append(
                OrderWarning(
                    code=WarningCode.QUANTITY_ANOMALY,
                    message=f"{ln.name}: {ln.requested} requested, usually {usual}. Possible typo.",
                    item_ref=ln.sku,
                    params={"name": ln.name, "requested": ln.requested, "usual": usual, "orders": len(past)},
                    module="history.py",
                )
            )
    present = {ln.product_id for ln in lines}
    missing = [p for p in h.usual_products() if p not in present][:MAX_MISSING_REPORTED]
    for pid in missing:
        name = h.product_names.get(pid, str(pid))
        share = len(h.quantities(pid))
        out.append(
            OrderWarning(
                code=WarningCode.USUAL_ITEM_MISSING,
                message=f"{name} is in {share} of the customer's last {h.count} orders but not in this one.",
                params={"name": name, "in_orders": share, "of_orders": h.count},
                module="history.py",
            )
        )
    return out
