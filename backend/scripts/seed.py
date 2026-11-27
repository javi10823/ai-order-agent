"""Seed / reset CLI: `uv run python -m scripts.seed [--reset [--keep-checkpoints]] [--reembed]`."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

from app.embeddings import Embeddings

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import init_db, make_engine, make_session_factory
from app.domain.models import Base, Customer, IncomingStock, Order, OrderItem, Policy, Product
from app.llm import embedding_id, get_embeddings
from app.services.policy_search import rebuild_index

CUSTOMERS = [
    dict(name="Northern Coffee Distribution", aliases=["Distribuidora Norte", "Northern"], discount_bps=1000, email="orders@northern-coffee.example"),
    dict(name="Central Coffee Company", aliases=["Central Coffee", "Distribuidora Central"], discount_bps=500, email="orders@central-coffee.example"),
    dict(name="Urban Café Group", aliases=["Urban Café", "Urban Cafe"], discount_bps=1500, email="orders@urban-cafe.example"),
    dict(name="Independent Coffee Shop", aliases=["Independent"], discount_bps=0, email="hello@independent-shop.example"),
]

PRODUCTS = [
    dict(sku="COF-BRA-001", name="Brazil Coffee", aliases=["Brasil", "Brazil", "Brazil Coffee", "Brazilian"], price=2000, stock=150),
    dict(sku="COF-COL-001", name="Colombia Coffee", aliases=["Colombia", "Colombian", "Café de Colombia"], price=2500, stock=80),
    dict(sku="COF-ETH-001", name="Ethiopia Coffee", aliases=["Etiopía", "Etiopia", "Ethiopia", "Ethiopian"], price=3000, stock=3),
    dict(sku="COF-GUA-001", name="Guatemala Coffee", aliases=["Guatemala", "Central America", "Centroamérica"], price=2200, stock=50),
    dict(sku="COF-PER-001", name="Peru Coffee", aliases=["Perú", "Peru", "Peruvian"], price=1900, stock=0),
    dict(sku="COF-HND-001", name="Honduras Coffee", aliases=["Honduras", "Central America", "Centroamérica"], price=2100, stock=100),
    dict(sku="COF-BLD-001", name="House Blend", aliases=["Blend", "House Blend", "Mezcla de la casa", "House Coffee", "Mezcla"], price=1800, stock=200),
]


def seed_database(session: Session, embeddings: Embeddings | None = None) -> None:
    """Insert seed rows (idempotent: only when the tables are empty).

    `embeddings` (M4): when given, also load the policies and build the vector index. Callers pass it explicitly so
    tests never reach a real embedding API.
    """
    if embeddings is not None and not _has_policies(session):
        rebuild_index(session, embeddings, reload_policies=True)
    if session.scalar(select(Customer.id).limit(1)) is not None:
        return
    for c in CUSTOMERS:
        session.add(Customer(currency="USD", active=True, **c))
    for p in PRODUCTS:
        session.add(
            Product(
                sku=p["sku"], name=p["name"], aliases=p["aliases"], unit_of_measure="box",
                unit_price_cents=p["price"], currency="USD", stock_quantity=p["stock"], active=True,
            )
        )
    session.commit()


# Demo-only extras (CLI paths, not `seed_database`, so tests and evals keep an empty order history):
# past orders so the agent can show customer memory, and stock on its way so it can propose a split shipment.
DEMO_HISTORY: dict[str, list[dict[str, int]]] = {
    "Northern Coffee Distribution": [
        {"Brazil Coffee": 20, "Colombia Coffee": 10}, {"Brazil Coffee": 20, "Colombia Coffee": 10},
        {"Brazil Coffee": 25, "Colombia Coffee": 10}, {"Brazil Coffee": 20, "Colombia Coffee": 12},
        {"Brazil Coffee": 20, "Colombia Coffee": 10}, {"Brazil Coffee": 22, "Colombia Coffee": 10},
    ],
    "Urban Café Group": [{"House Blend": 10, "Honduras Coffee": 8}] * 4,
    "Central Coffee Company": [{"Guatemala Coffee": 12, "House Blend": 8}] * 3,
}
DEMO_INCOMING = [("COF-ETH-001", 60, 6, "PO-2291"), ("COF-PER-001", 80, 10, "PO-2304"), ("COF-COL-001", 100, 14, "PO-2310")]


def seed_demo_extras(session: Session, today: date | None = None) -> None:
    """Idempotent: adds demo history and incoming stock only when there are none."""
    today = today or date.today()
    prods = {p.name: p for p in session.scalars(select(Product))}
    if session.scalar(select(Order.id).limit(1)) is None:
        for cname, orders in DEMO_HISTORY.items():
            cust = session.scalar(select(Customer).where(Customer.name == cname))
            if cust is None:
                continue
            for i, items in enumerate(orders):
                created = datetime.combine(today - timedelta(days=7 * (len(orders) - i)), datetime.min.time()).replace(hour=9)
                sub = sum(prods[n].unit_price_cents * q for n, q in items.items())
                disc = round(sub * cust.discount_bps / 10000)
                o = Order(
                    execution_id=f"demo-history-{cust.id}-{i}", proposal_fingerprint="demo", proposal_version=1, customer_id=cust.id,
                    subtotal_cents=sub, discount_bps=cust.discount_bps, discount_cents=disc, total_cents=sub - disc,
                    currency="USD", status="CONFIRMED", created_at=created,
                )
                session.add(o)
                session.flush()
                for n, q in items.items():
                    session.add(OrderItem(order_id=o.id, product_id=prods[n].id, requested_quantity=q, fulfilled_quantity=q,
                                          shortage_quantity=0, unit_price_cents=prods[n].unit_price_cents,
                                          line_total_cents=prods[n].unit_price_cents * q))
    if session.scalar(select(IncomingStock.id).limit(1)) is None:
        by_sku = {p.sku: p for p in prods.values()}
        for sku, qty, days, ref in DEMO_INCOMING:
            session.add(IncomingStock(product_id=by_sku[sku].id, quantity=qty, eta=today + timedelta(days=days), reference=ref))
    session.commit()


def _has_policies(session: Session) -> bool:
    return session.scalar(select(Policy.id).limit(1)) is not None


def reset(db_path: str, checkpoint_path: str, keep_checkpoints: bool, embeddings: Embeddings | None = None) -> None:
    engine = make_engine(db_path)
    with engine.begin() as c:
        c.exec_driver_sql("drop table if exists policy_vec")
    Base.metadata.drop_all(engine)
    init_db(engine)
    with make_session_factory(engine)() as s:
        seed_database(s, embeddings)
        seed_demo_extras(s)
    engine.dispose()
    if not keep_checkpoints:
        for suffix in ("", "-wal", "-shm"):
            Path(checkpoint_path + suffix).unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Seed the AI Order Agent database")
    ap.add_argument("--reset", action="store_true", help="drop and recreate all tables, then seed")
    ap.add_argument("--keep-checkpoints", action="store_true", help="with --reset: keep checkpoints.db")
    ap.add_argument("--reembed", action="store_true", help="rebuild ONLY the policy vectors with the active embedder")
    args = ap.parse_args()
    s = get_settings()
    emb = get_embeddings(s)
    mode = f"embeddings: {embedding_id(emb)}" + (" (OFFLINE TEST MODE, not semantic)" if getattr(emb, "is_offline", False) else "")
    if args.reembed:
        engine = make_engine(s.database_path)
        init_db(engine)
        with make_session_factory(engine)() as sess:
            n = rebuild_index(sess, emb, reload_policies=not _has_policies(sess))
        print(f"Re-embedded {n} policies in {s.database_path} ({mode})")
    elif args.reset:
        reset(s.database_path, s.checkpoint_path, args.keep_checkpoints, emb)
        print(f"Reset and seeded {s.database_path}" + ("" if args.keep_checkpoints else f"; cleared {s.checkpoint_path}") + f" ({mode})")
    else:
        engine = make_engine(s.database_path)
        init_db(engine)
        with make_session_factory(engine)() as sess:
            seed_database(sess, emb)
            seed_demo_extras(sess)
        print(f"Seeded {s.database_path} (if empty) ({mode})")


if __name__ == "__main__":
    main()
