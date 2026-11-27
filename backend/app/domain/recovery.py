"""Shortage recovery plan (deterministic): substitutes, split-shipment ETA and the value at risk.

The model never picks a substitute or a date: it only writes the reply from the numbers computed here. Nothing in
this plan changes the proposal, prices, stock or approval; it is advice shown next to a partial proposal.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.matching import normalize
from app.domain.models import IncomingStock, Product
from app.domain.pricing import cents_to_money, discount_cents, money_to_cents
from app.domain.schemas import (
    OrderProposal,
    RecoveryLine,
    RecoveryPlan,
    RestockOption,
    SubstituteOption,
)

PRICE_BAND = Decimal("0.30")  # a substitute may cost at most 30% more or less per box
MAX_SUBSTITUTES = 2


def restock_option(session: Session, product_id: int, shortage: int, fulfillable: int, today: date) -> RestockOption | None:
    """The earliest date by which incoming batches cover the shortage (or, failing that, the most that arrives)."""
    rows = list(
        session.scalars(
            select(IncomingStock).where(IncomingStock.product_id == product_id, IncomingStock.eta > today).order_by(IncomingStock.eta, IncomingStock.id)
        )
    )
    if not rows:
        return None
    total = 0
    chosen = rows[0]
    for r in rows:
        total += r.quantity
        chosen = r
        if total >= shortage:
            break
    later = min(total, shortage)
    return RestockOption(
        eta=chosen.eta,
        quantity=total if total < shortage else shortage,
        reference=chosen.reference,
        covers_shortage=total >= shortage,
        ship_now_quantity=fulfillable,
        ship_later_quantity=later,
    )


def _aliases(p: Product) -> set[str]:
    own = {normalize(p.name), normalize(p.sku)}
    return {a for a in (normalize(x) for x in p.aliases) if a and a not in own}


def substitutes(session: Session, item_product: Product, shortage: int, discount_bps: int) -> list[SubstituteOption]:
    base = Decimal(item_product.unit_price_cents)
    cands: list[tuple[tuple[int, int, int], Product, list[str]]] = []
    mine = _aliases(item_product)
    for p in session.scalars(select(Product).where(Product.active.is_(True), Product.id != item_product.id)):
        if p.currency != item_product.currency or p.stock_quantity < shortage:
            continue
        delta = (Decimal(p.unit_price_cents) - base) / base
        if abs(delta) > PRICE_BAND:
            continue
        shared = sorted(mine & _aliases(p))
        cands.append(((-len(shared), abs(p.unit_price_cents - item_product.unit_price_cents), -p.stock_quantity), p, shared))
    cands.sort(key=lambda c: c[0])
    out: list[SubstituteOption] = []
    for _, p, shared in cands[:MAX_SUBSTITUTES]:
        gross = p.unit_price_cents * shortage
        out.append(
            SubstituteOption(
                product_id=p.id,
                sku=p.sku,
                name=p.name,
                unit_price=cents_to_money(p.unit_price_cents),
                currency=p.currency,
                available=p.stock_quantity,
                price_delta_percent=((Decimal(p.unit_price_cents) - base) / base * 100).quantize(Decimal("0.01")),
                shared_aliases=shared,
                quantity=shortage,
                estimated_total=cents_to_money(gross - discount_cents(gross, discount_bps)),
            )
        )
    return out


def build_plan(session: Session, proposal: OrderProposal, today: date) -> RecoveryPlan:
    bps = int(proposal.discount_percentage * 100)
    lines: list[RecoveryLine] = []
    at_risk = 0
    for it in proposal.items:
        if it.shortage_quantity <= 0:
            continue
        product = session.get(Product, it.product_id)
        if product is None:
            continue
        gross = money_to_cents(it.unit_price) * it.shortage_quantity
        at_risk += gross - discount_cents(gross, bps)
        lines.append(
            RecoveryLine(
                product_id=it.product_id,
                sku=it.sku,
                product_name=it.product_name,
                requested=it.requested_quantity,
                fulfillable=it.fulfillable_quantity,
                shortage=it.shortage_quantity,
                restock=restock_option(session, it.product_id, it.shortage_quantity, it.fulfillable_quantity, today),
                substitutes=substitutes(session, product, it.shortage_quantity, bps),
            )
        )
    return RecoveryPlan(
        execution_id=proposal.execution_id,
        proposal_id=proposal.proposal_id,
        proposal_version=proposal.version,
        currency=proposal.currency,
        lines=lines,
        at_risk_value=cents_to_money(at_risk),
    )
