"""Shortage recovery: deterministic plan, number-guarded model draft, template fallback."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.agent_sdk.bridge import BridgeModel
from app.config import Settings
from app.domain.models import IncomingStock, Product
from app.domain.pricing import LineInput, build_proposal, price_lines
from app.domain.recovery import build_plan
from app.domain.schemas import ReplyDraft
from app.services import recovery as svc
from tests.fakes import ScriptedChatModel

TODAY = date(2026, 11, 25)


def _prod(session, sku):
    return session.scalar(select(Product).where(Product.sku == sku))


def _proposal(session, requested: int = 5, sku: str = "COF-ETH-001", also_brazil: int = 20):
    eth, bra = _prod(session, sku), _prod(session, "COF-BRA-001")
    lines = [
        LineInput(bra.id, bra.sku, bra.name, "box", bra.unit_price_cents, "USD", bra.stock_quantity, also_brazil),
        LineInput(eth.id, eth.sku, eth.name, "box", eth.unit_price_cents, "USD", eth.stock_quantity, requested),
    ]
    return build_proposal(execution_id="e1", version=1, customer_id=1, customer_name="Northern Coffee Distribution", discount_bps=1000,
                          currency="USD", items=price_lines(lines), warnings=[])


def test_plan_has_restock_split_shipment_and_close_substitutes(session):
    eth = _prod(session, "COF-ETH-001")
    session.add(IncomingStock(product_id=eth.id, quantity=60, eta=TODAY + timedelta(days=6), reference="PO-1"))
    session.commit()
    plan = build_plan(session, _proposal(session), TODAY)
    (line,) = plan.lines
    assert (line.shortage, line.fulfillable) == (2, 3)
    assert line.restock.eta == TODAY + timedelta(days=6) and line.restock.covers_shortage
    assert (line.restock.ship_now_quantity, line.restock.ship_later_quantity) == (3, 2)
    assert [s.sku for s in line.substitutes] == ["COF-COL-001", "COF-GUA-001"]  # closest price first, within +-30%
    assert line.substitutes[0].estimated_total == Decimal("45.00")  # 2 x $25 minus the customer's 10%
    assert plan.at_risk_value == Decimal("54.00")  # 2 x $30 minus 10%


def test_substitute_must_have_enough_stock_and_stay_in_the_price_band(session):
    for sku, stock in (("COF-COL-001", 1), ("COF-GUA-001", 1), ("COF-HND-001", 1)):
        _prod(session, sku).stock_quantity = stock
    session.commit()
    plan = build_plan(session, _proposal(session), TODAY)  # shortage 2: those three can no longer cover it
    assert plan.lines[0].substitutes == []


def test_only_future_incoming_stock_counts_and_partial_cover_is_reported(session):
    eth = _prod(session, "COF-ETH-001")
    session.add_all([
        IncomingStock(product_id=eth.id, quantity=500, eta=TODAY - timedelta(days=1), reference="OLD"),
        IncomingStock(product_id=eth.id, quantity=1, eta=TODAY + timedelta(days=3), reference="PO-A"),
    ])
    session.commit()
    (line,) = build_plan(session, _proposal(session), TODAY).lines
    assert line.restock.covers_shortage is False and line.restock.ship_later_quantity == 1 and line.restock.reference == "PO-A"


def test_shared_origin_alias_ranks_a_substitute_first(session):
    # Guatemala and Honduras both answer to "Central America": for a Guatemala shortage Honduras is the natural swap
    gua = _prod(session, "COF-GUA-001")
    gua.stock_quantity = 0
    session.commit()
    (line,) = build_plan(session, _proposal(session, requested=5, sku="COF-GUA-001"), TODAY).lines
    assert line.substitutes[0].sku == "COF-HND-001" and line.substitutes[0].shared_aliases == ["centroamerica"] or "central america" in line.substitutes[0].shared_aliases


@pytest.fixture
def plan_and_proposal(session):
    eth = _prod(session, "COF-ETH-001")
    session.add(IncomingStock(product_id=eth.id, quantity=60, eta=TODAY + timedelta(days=6), reference="PO-1"))
    session.commit()
    p = _proposal(session)
    return p, build_plan(session, p, TODAY)


def test_numbers_guard(plan_and_proposal):
    p, plan = plan_and_proposal
    total = p.final_payable_amount
    assert svc.numbers_ok(f"Podemos enviar ahora por ${total}. Colombia a $25.00 la caja.", p, plan)
    assert not svc.numbers_ok("Podemos enviar ahora. Colombia a $25.00 la caja.", p, plan)  # payable total missing
    assert not svc.numbers_ok(f"Total ${total}. Te lo dejo a $19.99 la caja.", p, plan)  # invented price
    assert not svc.numbers_ok(f"Total ${total}. Colombia a $24.00.", p, plan)  # altered price


def _model(draft: ReplyDraft):
    return lambda: BridgeModel(ScriptedChatModel(structured=[draft]))


def test_good_model_draft_is_used(plan_and_proposal):
    p, plan = plan_and_proposal
    good = ReplyDraft(subject="Tu pedido", body=f"Hola! Enviamos ahora por ${p.final_payable_amount}. ¿Cambiamos Etiopía por Colombia a $25.00 la caja?", language="es", source="template")
    d = svc.make_draft(Settings(_env_file=None), p, plan, "es", _model(good))
    assert d.source == "model" and "Colombia" in d.body


def test_invented_number_falls_back_to_the_template(plan_and_proposal):
    p, plan = plan_and_proposal
    bad = ReplyDraft(subject="x", body=f"Total ${p.final_payable_amount}. Colombia a $9.99 la caja, ¡oferta!", language="es", source="model")
    d = svc.make_draft(Settings(_env_file=None), p, plan, "es", _model(bad))
    assert d.source == "template" and "$9.99" not in d.body and str(p.final_payable_amount).replace(".", ",") in d.body


def test_model_failure_falls_back_to_the_template(plan_and_proposal):
    p, plan = plan_and_proposal
    boom = lambda: BridgeModel(ScriptedChatModel(structured=[RuntimeError("down")]))  # noqa: E731
    d = svc.make_draft(Settings(_env_file=None), p, plan, "en", boom)
    assert d.source == "template" and d.language == "en" and "partial shipment" in d.subject.lower()


def test_template_is_in_the_customers_language_and_has_correct_numbers(plan_and_proposal):
    p, plan = plan_and_proposal
    es = svc.template_draft(p, plan, "es")
    assert "$" in es.body and "Colombia Coffee" in es.body and "segundo envío" in es.body and "¿Cuál preferís?" in es.body
    en = svc.template_draft(p, plan, "en")
    assert "second shipment" in en.body and "Which option do you prefer?" in en.body
    assert svc.numbers_ok(es.body, p, plan) and svc.numbers_ok(en.body, p, plan)


@pytest.mark.parametrize(
    "text,expected",
    [("US$ 2529.00 total", "2529.00"), ("USD 2529", "2529"), ("$2,529.00", "2529.00"), ("$2.529,00", "2529.00"), ("USD 1,360.80", "1360.80"), ("$1.166,40", "1166.40"), ("$45", "45"), ("666,00 USD", "666.00"), ("total de 1.166,40 dólares", "1166.40"), ("45 US$", "45")],
)
def test_amount_parser_reads_every_format_the_model_may_use(text, expected):
    assert [svc._parse(m) for m in svc._amounts(text)] == [Decimal(expected)]
