from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.agent.tools import make_tools, run_tool


@pytest.fixture
def tools(session_factory):
    return {t.name: t for t in make_tools(session_factory)}


def test_get_customer_contract(tools):
    r = run_tool(tools["get_customer"], {"reference": "Distribuidora Norte"})
    assert r.status == "found" and r.matches[0].discount_bps == 1000 and r.matches[0].matched_alias == "Distribuidora Norte"
    assert run_tool(tools["get_customer"], {"reference": "Nobody Inc"}).status == "not_found"


def test_search_products_contract(tools):
    r = run_tool(tools["search_products"], {"term": "Etiopía"})
    assert r.status == "found"
    m = r.matches[0]
    assert (m.sku, str(m.unit_price), m.match_type) == ("COF-ETH-001", "30.00", "alias")
    amb = run_tool(tools["search_products"], {"term": "centroamérica"})
    assert amb.status == "ambiguous" and len(amb.matches) == 2


def test_check_stock_contract(tools):
    eth = run_tool(tools["search_products"], {"term": "Ethiopia"}).matches[0].product_id
    s = run_tool(tools["check_stock"], {"product_id": eth, "quantity": 5})
    assert (s.available, s.fulfillable, s.shortage, s.status) == (3, 3, 2, "partial")
    per = run_tool(tools["search_products"], {"term": "Peru"}).matches[0].product_id
    assert run_tool(tools["check_stock"], {"product_id": per, "quantity": 1}).status == "out_of_stock"


def test_check_stock_unknown_id_raises(tools):
    with pytest.raises(ValueError):
        run_tool(tools["check_stock"], {"product_id": 9999, "quantity": 1})


def test_tool_args_validated(tools):
    with pytest.raises(ValidationError):
        run_tool(tools["check_stock"], {"product_id": 1, "quantity": 0})
    with pytest.raises(ValidationError):
        run_tool(tools["get_customer"], {"reference": ""})


def test_tools_are_read_only(session_factory, tools):
    from sqlalchemy import select

    from app.domain.models import Product

    run_tool(tools["search_products"], {"term": "Ethiopia"})
    with session_factory() as s:
        assert s.scalar(select(Product.stock_quantity).where(Product.sku == "COF-ETH-001")) == 3
    assert set(tools) == {"get_customer", "search_products", "check_stock"}
