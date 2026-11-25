from __future__ import annotations

from decimal import Decimal

from app.domain import pricing
from app.domain.pricing import LineInput, consolidate, discount_cents, price_lines


def line(pid, sku, price_cents, available, requested):
    return LineInput(pid, sku, sku, "box", price_cents, "USD", available, requested)


def northern_lines():
    return [
        line(1, "BRA", 2000, 150, 20),
        line(2, "COL", 2500, 80, 10),
        line(3, "ETH", 3000, 3, 5),
    ]


def make(items, bps=1000, version=1):
    return pricing.build_proposal(
        execution_id="e1", version=version, customer_id=1, customer_name="Northern", discount_bps=bps,
        currency="USD", items=items, warnings=[],
    )


def test_worked_example_666():
    p = make(price_lines(northern_lines()))
    assert p.requested_subtotal == Decimal("800.00")
    assert p.requested_discount == Decimal("80.00")
    assert p.requested_total == Decimal("720.00")
    assert p.fulfillable_subtotal == Decimal("740.00")
    assert p.discount_amount == Decimal("74.00")
    assert p.final_payable_amount == Decimal("666.00")
    assert p.discount_percentage == Decimal("10.00")
    eth = next(i for i in p.items if i.sku == "ETH")
    assert (eth.fulfillable_quantity, eth.shortage_quantity, eth.line_total) == (3, 2, Decimal("90.00"))
    assert p.is_partial and p.requires_approval is True


def test_money_serialized_as_two_decimal_strings():
    d = make(price_lines(northern_lines())).model_dump(mode="json")
    assert d["final_payable_amount"] == "666.00"
    assert d["items"][0]["unit_price"] == "20.00"


def test_rounding_half_up():
    assert discount_cents(1005, 1000) == 101  # 100.5 -> 101 (half up, not banker's rounding)
    assert discount_cents(1015, 1000) == 102  # 101.5 -> 102
    assert discount_cents(999, 1500) == 150  # 149.85 -> 150
    assert discount_cents(1234, 0) == 0
    assert discount_cents(1234, 10000) == 1234


def test_discount_comes_only_from_bps_argument():
    items = price_lines([line(1, "BLD", 1800, 200, 10)])
    assert make(items, bps=1500).final_payable_amount == Decimal("153.00")
    assert make(items, bps=0).final_payable_amount == Decimal("180.00")


def test_duplicate_consolidation_brasil_plus_brazil_coffee():
    merged = consolidate([line(1, "BRA", 2000, 150, 20), line(1, "BRA", 2000, 150, 10)])
    assert len(merged) == 1 and merged[0].requested == 30
    items = price_lines([line(1, "BRA", 2000, 150, 20), line(1, "BRA", 2000, 150, 10)])
    assert len(items) == 1
    assert items[0].requested_quantity == 30 and items[0].line_total == Decimal("600.00")


def test_out_of_stock_line_has_zero_total():
    (i,) = price_lines([line(5, "PER", 1900, 0, 4)])
    assert (i.fulfillable_quantity, i.shortage_quantity, i.line_total) == (0, 4, Decimal("0.00"))
    assert i.requested_line_total == Decimal("76.00")


def test_fingerprint_stable_and_order_independent():
    a = make(price_lines(northern_lines()))
    b = make(price_lines(list(reversed(northern_lines()))), version=7)
    assert a.fingerprint == b.fingerprint  # version/proposal_id are not part of the fingerprint
    assert len(a.fingerprint) == 64


def test_fingerprint_ignores_stock_change_that_keeps_fulfillable():
    base = make(price_lines(northern_lines()))
    more_brazil = northern_lines()
    more_brazil[0] = line(1, "BRA", 2000, 140, 20)  # 150 -> 140, still >= 20
    assert make(price_lines(more_brazil)).fingerprint == base.fingerprint


def test_fingerprint_changes_when_fulfillable_price_or_discount_changes():
    base = make(price_lines(northern_lines())).fingerprint
    less_eth = northern_lines()
    less_eth[2] = line(3, "ETH", 3000, 2, 5)  # 3 -> 2 fulfillable
    assert make(price_lines(less_eth)).fingerprint != base
    pricier = northern_lines()
    pricier[0] = line(1, "BRA", 2100, 150, 20)
    assert make(price_lines(pricier)).fingerprint != base
    assert make(price_lines(northern_lines()), bps=1500).fingerprint != base
