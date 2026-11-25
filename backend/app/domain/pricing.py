"""Deterministic pricing. Integer cents + Decimal ROUND_HALF_UP; the LLM never touches money."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.domain.schemas import OrderProposal, OrderWarning, ResolvedOrderItem

CENT = Decimal("0.01")


def cents_to_money(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(CENT)


def money_to_cents(amount: Decimal) -> int:
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def discount_cents(subtotal_cents: int, discount_bps: int) -> int:
    """Discount on a subtotal, rounded half-up to the cent (applied once)."""
    raw = Decimal(subtotal_cents) * Decimal(discount_bps) / Decimal(10000)
    return int(raw.to_integral_value(rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class LineInput:
    product_id: int
    sku: str
    name: str
    unit_of_measure: str
    unit_price_cents: int
    currency: str
    available: int
    requested: int


def consolidate(lines: list[LineInput]) -> list[LineInput]:
    """Merge duplicate products (e.g. "Brasil" + "Brazil coffee") into one line, first-seen order."""
    merged: dict[int, LineInput] = {}
    for ln in lines:
        if ln.product_id in merged:
            prev = merged[ln.product_id]
            merged[ln.product_id] = LineInput(
                **{**prev.__dict__, "requested": prev.requested + ln.requested}
            )
        else:
            merged[ln.product_id] = ln
    return list(merged.values())


def price_lines(lines: list[LineInput]) -> list[ResolvedOrderItem]:
    items: list[ResolvedOrderItem] = []
    for ln in consolidate(lines):
        fulfillable = min(ln.requested, max(ln.available, 0))
        items.append(
            ResolvedOrderItem(
                product_id=ln.product_id,
                sku=ln.sku,
                product_name=ln.name,
                unit_of_measure=ln.unit_of_measure,
                requested_quantity=ln.requested,
                available_quantity=ln.available,
                fulfillable_quantity=fulfillable,
                shortage_quantity=ln.requested - fulfillable,
                unit_price=cents_to_money(ln.unit_price_cents),
                line_total=cents_to_money(ln.unit_price_cents * fulfillable),
                requested_line_total=cents_to_money(ln.unit_price_cents * ln.requested),
                currency=ln.currency,
            )
        )
    return items


def fingerprint(
    customer_id: int, discount_bps: int, currency: str, items: list[ResolvedOrderItem]
) -> str:
    """sha256 over canonical JSON of what the customer would actually receive and pay."""
    payload = {
        "customer_id": customer_id,
        "discount_bps": discount_bps,
        "currency": currency,
        "items": sorted(
            [i.product_id, money_to_cents(i.unit_price), i.fulfillable_quantity] for i in items
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def build_proposal(
    *,
    execution_id: str,
    version: int,
    customer_id: int,
    customer_name: str,
    discount_bps: int,
    currency: str,
    items: list[ResolvedOrderItem],
    warnings: list[OrderWarning],
    requested_delivery_date: date | None = None,
    requested_delivery_text: str | None = None,
    customer_notes: str | None = None,
) -> OrderProposal:
    req_sub = sum(money_to_cents(i.requested_line_total) for i in items)
    ful_sub = sum(money_to_cents(i.line_total) for i in items)
    req_disc = discount_cents(req_sub, discount_bps)
    ful_disc = discount_cents(ful_sub, discount_bps)
    return OrderProposal(
        proposal_id=uuid.uuid4().hex,
        execution_id=execution_id,
        version=version,
        fingerprint=fingerprint(customer_id, discount_bps, currency, items),
        customer_id=customer_id,
        customer_name=customer_name,
        items=items,
        requested_subtotal=cents_to_money(req_sub),
        requested_discount=cents_to_money(req_disc),
        requested_total=cents_to_money(req_sub - req_disc),
        fulfillable_subtotal=cents_to_money(ful_sub),
        discount_percentage=(Decimal(discount_bps) / 100).quantize(CENT),
        discount_amount=cents_to_money(ful_disc),
        final_payable_amount=cents_to_money(ful_sub - ful_disc),
        currency=currency,
        warnings=warnings,
        requested_delivery_date=requested_delivery_date,
        requested_delivery_text=requested_delivery_text,
        customer_notes=customer_notes,
        is_partial=any(i.shortage_quantity > 0 for i in items),
    )
