"""Order persistence: the ONLY writer of orders and stock.

`create_order` runs in a single `BEGIN IMMEDIATE` transaction (SQLite write lock taken up front):
  1. idempotency: an order for this execution_id already exists -> return it, write nothing
  2. recompute the proposal from the DB (current stock, price, discount) and compare fingerprints
  3. mismatch -> rollback + StaleProposal (the graph builds version+1 and asks for approval again)
  4. conditional stock decrement per line (`stock_quantity >= :q`, rowcount checked)
  5. insert order + items, commit

It is called only by the graph's `persist_order` node, which is reachable only after an APPROVE
resume whose proposal version matches the current proposal.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session, sessionmaker

from app.domain import pricing
from app.domain.pricing import LineInput, cents_to_money, money_to_cents
from app.domain.schemas import (
    ApprovalDecision,
    CustomerRecord,
    OrderItemOut,
    OrderOut,
    OrderProposal,
    OrderWarning,
    ResolvedOrderItem,
    WarningCode,
)

log = logging.getLogger("app.orders")

ORDER_STATUS = "CONFIRMED"


class OrderNotFound(Exception):
    pass


@dataclass
class FreshState:
    """The proposal inputs as they are in the DB right now."""

    customer: CustomerRecord
    lines: list[LineInput]
    items: list[ResolvedOrderItem]
    fingerprint: str


class StaleProposal(Exception):
    def __init__(self, fresh: FreshState, changes: list[OrderWarning]):
        super().__init__("proposal no longer matches the database")
        self.fresh = fresh
        self.changes = changes


class CustomerUnavailable(Exception):
    pass


# ------------------------------------------------------------------------------------------------
# Reads (plain sessions)
# ------------------------------------------------------------------------------------------------
def _rows_to_out(order_row, items_rows, customer_name: str) -> OrderOut:
    return OrderOut(
        id=order_row["id"],
        execution_id=order_row["execution_id"],
        customer_id=order_row["customer_id"],
        customer_name=customer_name,
        subtotal=cents_to_money(order_row["subtotal_cents"]),
        discount_percentage=cents_to_money(order_row["discount_bps"]),
        discount_amount=cents_to_money(order_row["discount_cents"]),
        total=cents_to_money(order_row["total_cents"]),
        currency=order_row["currency"],
        status=order_row["status"],
        requested_delivery_date=_to_date(order_row["requested_delivery_date"]),
        notes=order_row["notes"],
        approved_by=order_row["approved_by"] if "approved_by" in order_row.keys() else "operator",
        created_at=_to_dt(order_row["created_at"]),
        items=[
            OrderItemOut(
                product_id=i["product_id"],
                sku=i["sku"],
                product_name=i["name"],
                requested_quantity=i["requested_quantity"],
                fulfilled_quantity=i["fulfilled_quantity"],
                shortage_quantity=i["shortage_quantity"],
                unit_price=cents_to_money(i["unit_price_cents"]),
                line_total=cents_to_money(i["line_total_cents"]),
            )
            for i in items_rows
        ],
    )


def _to_dt(v) -> datetime:
    dt = datetime.fromisoformat(v) if isinstance(v, str) else v
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _to_date(v):
    if v is None:
        return None
    from datetime import date

    return date.fromisoformat(v) if isinstance(v, str) else v


_ORDER_SQL = (
    "SELECT o.*, c.name AS customer_name FROM orders o JOIN customers c ON c.id = o.customer_id"
)
_ITEMS_SQL = (
    "SELECT oi.*, p.sku AS sku, p.name AS name FROM order_items oi JOIN products p ON p.id = oi.product_id "
    "WHERE oi.order_id = :oid ORDER BY oi.id"
)


def _load(conn: Connection | Session, where: str, params: dict, *, many: bool = False):
    rows = conn.execute(text(f"{_ORDER_SQL} {where}"), params).mappings().all()
    outs = []
    for r in rows:
        items = conn.execute(text(_ITEMS_SQL), {"oid": r["id"]}).mappings().all()
        outs.append(_rows_to_out(r, items, r["customer_name"]))
    return outs if many else (outs[0] if outs else None)


def get_order(session_factory: sessionmaker[Session], order_id: int) -> OrderOut:
    with session_factory() as s:
        out = _load(s, "WHERE o.id = :id", {"id": order_id})
    if out is None:
        raise OrderNotFound(order_id)
    return out


def get_order_by_execution(session_factory: sessionmaker[Session], execution_id: str) -> OrderOut | None:
    with session_factory() as s:
        return _load(s, "WHERE o.execution_id = :e", {"e": execution_id})


def list_orders(session_factory: sessionmaker[Session]) -> list[OrderOut]:
    with session_factory() as s:
        return _load(s, "ORDER BY o.created_at DESC, o.id DESC", {}, many=True)


# ------------------------------------------------------------------------------------------------
# Recompute from the DB (inside the transaction)
# ------------------------------------------------------------------------------------------------
def _fresh_state(conn: Connection, proposal: OrderProposal) -> FreshState:
    c = conn.execute(
        text("SELECT id, name, discount_bps, currency, active FROM customers WHERE id = :id"),
        {"id": proposal.customer_id},
    ).mappings().first()
    if c is None or not c["active"]:
        raise CustomerUnavailable(proposal.customer_name)
    customer = CustomerRecord(
        id=c["id"], name=c["name"], discount_bps=c["discount_bps"], currency=c["currency"], active=True
    )
    lines: list[LineInput] = []
    for it in proposal.items:
        p = conn.execute(
            text(
                "SELECT id, sku, name, unit_of_measure, unit_price_cents, currency, stock_quantity, active "
                "FROM products WHERE id = :id"
            ),
            {"id": it.product_id},
        ).mappings().first()
        if p is None:
            raise CustomerUnavailable(f"product {it.product_id} no longer exists")
        lines.append(
            LineInput(
                product_id=p["id"],
                sku=p["sku"],
                name=p["name"],
                unit_of_measure=p["unit_of_measure"],
                unit_price_cents=p["unit_price_cents"],
                currency=p["currency"],
                available=p["stock_quantity"] if p["active"] else 0,
                requested=it.requested_quantity,
            )
        )
    items = pricing.price_lines(lines)
    fp = pricing.fingerprint(customer.id, customer.discount_bps, customer.currency, items)
    return FreshState(customer=customer, lines=lines, items=items, fingerprint=fp)


def describe_changes(proposal: OrderProposal, fresh: FreshState) -> list[OrderWarning]:
    changes: list[OrderWarning] = []
    old = {i.product_id: i for i in proposal.items}
    for it in fresh.items:
        o = old.get(it.product_id)
        if o is None:
            continue
        if o.fulfillable_quantity != it.fulfillable_quantity:
            changes.append(
                OrderWarning(
                    code=WarningCode.STOCK_CHANGED,
                    message=(
                        f"Stock changed for {it.product_name}: you could receive {o.fulfillable_quantity} "
                        f"boxes in the previous proposal, now {it.fulfillable_quantity} "
                        f"(only {it.available_quantity} in stock)."
                    ),
                    item_ref=it.sku,
                    params={
                        "name": it.product_name,
                        "before": o.fulfillable_quantity,
                        "after": it.fulfillable_quantity,
                        "stock": it.available_quantity,
                    },
                    module="order_service.py",
                )
            )
        if o.unit_price != it.unit_price:
            changes.append(
                OrderWarning(
                    code=WarningCode.PRICE_CHANGED,
                    message=f"Price changed for {it.product_name}: {o.unit_price} -> {it.unit_price}.",
                    item_ref=it.sku,
                    params={"name": it.product_name, "before": str(o.unit_price), "after": str(it.unit_price)},
                    module="order_service.py",
                )
            )
    old_bps = int(proposal.discount_percentage * 100)
    if old_bps != fresh.customer.discount_bps:
        changes.append(
            OrderWarning(
                code=WarningCode.DISCOUNT_CHANGED,
                message=(
                    f"Customer discount changed: {cents_to_money(old_bps)}% -> "
                    f"{cents_to_money(fresh.customer.discount_bps)}%."
                ),
                params={
                    "before": str(cents_to_money(old_bps)),
                    "after": str(cents_to_money(fresh.customer.discount_bps)),
                },
                module="order_service.py",
            )
        )
    return changes


def refreshed_state(session_factory: sessionmaker[Session], proposal: OrderProposal) -> FreshState:
    """Read-only recompute (used when stale is detected outside create_order's own transaction)."""
    engine = session_factory.kw["bind"]
    with engine.connect() as conn:
        return _fresh_state(conn, proposal)


# ------------------------------------------------------------------------------------------------
# Write path
# ------------------------------------------------------------------------------------------------
def _after_recheck(conn: Connection) -> None:  # noqa: ARG001
    """Test seam: runs after the fingerprint check, before the stock UPDATEs (inside the lock)."""


def _decrement_stock(conn: Connection, fresh: FreshState) -> int | None:
    """Conditional decrement per line. Returns the product_id that could not be decremented, or None."""
    for it in fresh.items:
        if it.fulfillable_quantity <= 0:
            continue
        res = conn.execute(
            text(
                "UPDATE products SET stock_quantity = stock_quantity - :q "
                "WHERE id = :id AND stock_quantity >= :q"
            ),
            {"q": it.fulfillable_quantity, "id": it.product_id},
        )
        if res.rowcount != 1:
            return it.product_id
    return None


def _insert_order(conn: Connection, proposal: OrderProposal, fresh: FreshState, approved_by: str = "operator") -> int:
    sub = sum(money_to_cents(i.line_total) for i in fresh.items)
    disc = pricing.discount_cents(sub, fresh.customer.discount_bps)
    res = conn.execute(
        text(
            "INSERT INTO orders (execution_id, proposal_fingerprint, proposal_version, customer_id, "
            "subtotal_cents, discount_bps, discount_cents, total_cents, currency, status, "
            "requested_delivery_date, notes, approved_by, created_at) VALUES (:e, :fp, :v, :cid, :sub, :bps, :disc, :tot, "
            ":cur, :st, :d, :n, :by, :ts)"
        ),
        {
            "e": proposal.execution_id,
            "fp": fresh.fingerprint,
            "v": proposal.version,
            "cid": fresh.customer.id,
            "sub": sub,
            "bps": fresh.customer.discount_bps,
            "disc": disc,
            "tot": sub - disc,
            "cur": fresh.customer.currency,
            "st": ORDER_STATUS,
            "d": proposal.requested_delivery_date.isoformat() if proposal.requested_delivery_date else None,
            "n": proposal.customer_notes,
            "by": approved_by,
            "ts": datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" "),
        },
    )
    return int(res.lastrowid)


def _insert_items(conn: Connection, order_id: int, fresh: FreshState) -> None:
    for it in fresh.items:
        conn.execute(
            text(
                "INSERT INTO order_items (order_id, product_id, requested_quantity, fulfilled_quantity, "
                "shortage_quantity, unit_price_cents, line_total_cents) VALUES (:o, :p, :rq, :fq, :sq, :up, :lt)"
            ),
            {
                "o": order_id,
                "p": it.product_id,
                "rq": it.requested_quantity,
                "fq": it.fulfillable_quantity,
                "sq": it.requested_quantity - it.fulfillable_quantity,
                "up": money_to_cents(it.unit_price),
                "lt": money_to_cents(it.line_total),
            },
        )


def create_order(
    session_factory: sessionmaker[Session], proposal: OrderProposal, decision: ApprovalDecision
) -> OrderOut:
    """Create the order for an approved proposal. Raises StaleProposal / CustomerUnavailable / DB errors."""
    if (
        decision.decision != "APPROVE"
        or decision.proposal_version != proposal.version
        or decision.proposal_id != proposal.proposal_id
        or decision.execution_id != proposal.execution_id
    ):
        raise ValueError("decision does not approve this exact proposal")

    engine = session_factory.kw["bind"]
    # AUTOCOMMIT makes pysqlite stop issuing its own implicit BEGIN, so the explicit
    # `BEGIN IMMEDIATE` below is the real transaction start (write lock taken here, before any read).
    with engine.connect() as conn:
        conn = conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            existing = conn.execute(
                text("SELECT id FROM orders WHERE execution_id = :e"), {"e": proposal.execution_id}
            ).first()
            if existing is not None:  # idempotent replay: no write
                conn.exec_driver_sql("ROLLBACK")
                return get_order(session_factory, existing[0])

            fresh = _fresh_state(conn, proposal)
            if fresh.fingerprint != proposal.fingerprint:
                changes = describe_changes(proposal, fresh)
                conn.exec_driver_sql("ROLLBACK")
                raise StaleProposal(fresh, changes)

            _after_recheck(conn)

            failed_product = _decrement_stock(conn, fresh)
            if failed_product is not None:  # defense in depth: should be unreachable under the lock
                fresh = _fresh_state(conn, proposal)
                changes = describe_changes(proposal, fresh)
                conn.exec_driver_sql("ROLLBACK")
                raise StaleProposal(fresh, changes)

            order_id = _insert_order(conn, proposal, fresh, decision.actor)
            _insert_items(conn, order_id, fresh)
            conn.exec_driver_sql("COMMIT")
        except StaleProposal:
            raise
        except BaseException:
            _safe_rollback(conn)
            raise
    log.info("order created", extra={"execution_id": proposal.execution_id, "order_id": order_id})
    return get_order(session_factory, order_id)


def _safe_rollback(conn: Connection) -> None:
    try:
        conn.exec_driver_sql("ROLLBACK")
    except Exception:  # noqa: BLE001 - no transaction active (already rolled back)
        pass
