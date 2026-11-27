"""Read-only LangChain tools (PLAN section 13). No tool writes; none is exposed for order creation."""
from __future__ import annotations

import contextvars
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.domain import matching
from app.domain.models import Customer, Product
from app.domain.pricing import cents_to_money
from app.domain.schemas import CustomerLookup, PolicySearchResult, ProductMatch, ProductSearch, StockCheck
from app.services import policy_search
from app.domain.validation import customer_to_record

TOOL_TIMEOUT_SECONDS = 5.0
MAX_MATCHES = 5


class GetCustomerArgs(BaseModel):
    reference: str = Field(min_length=1, max_length=120, description="Customer name or alias as written by the sender")


class SearchProductsArgs(BaseModel):
    term: str = Field(min_length=1, max_length=120, description="Product name or alias, English or Spanish")


class CheckStockArgs(BaseModel):
    product_id: int = Field(description="Product id returned by search_products")
    quantity: int = Field(ge=1, description="Requested quantity in boxes")


class SearchPoliciesArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200, description="What to look up, e.g. 'Friday delivery, partial shipment'")
    k: int = Field(default=3, ge=1, le=3, description="Maximum number of policies (1-3)")


def make_tools(
    session_factory: sessionmaker[Session],
    embeddings: Embeddings | None = None,
    policy_max_distance: float | None = None,
) -> list[BaseTool]:
    def get_customer(reference: str) -> CustomerLookup:
        with session_factory() as s:
            res = matching.match(reference, list(s.scalars(select(Customer))))
            if res.status == "inactive":
                return CustomerLookup(status="not_found", reason="inactive")
            return CustomerLookup(
                status=res.status,  # type: ignore[arg-type]
                matches=[customer_to_record(c.record, c.matched_alias) for c in res.matches[:MAX_MATCHES]],
            )

    def search_products(term: str) -> ProductSearch:
        with session_factory() as s:
            res = matching.match(term, list(s.scalars(select(Product))))
            status = "not_found" if res.status == "inactive" else res.status
            matches = [] if res.status == "inactive" else res.matches[:MAX_MATCHES]
            return ProductSearch(
                status=status,  # type: ignore[arg-type]
                matches=[
                    ProductMatch(
                        product_id=c.record.id,
                        sku=c.record.sku,
                        name=c.record.name,
                        unit_of_measure=c.record.unit_of_measure,
                        unit_price=cents_to_money(c.record.unit_price_cents),
                        currency=c.record.currency,
                        matched_alias=c.matched_alias,
                        match_type=c.match_type,
                    )
                    for c in matches
                ],
            )

    def check_stock(product_id: int, quantity: int) -> StockCheck:
        with session_factory() as s:
            p = s.get(Product, product_id)
            if p is None or not p.active:
                raise ValueError(f"unknown product_id {product_id}")
            fulfillable = min(quantity, p.stock_quantity)
            status = (
                "out_of_stock" if p.stock_quantity == 0 else "in_stock" if fulfillable == quantity else "partial"
            )
            return StockCheck(
                product_id=p.id,
                available=p.stock_quantity,
                requested=quantity,
                fulfillable=fulfillable,
                shortage=quantity - fulfillable,
                status=status,
            )

    def search_policies(query: str, k: int = 3) -> PolicySearchResult:
        """Read-only, informational: policies never change price, stock, discount, status or approval."""
        assert embeddings is not None
        hits = policy_search.search_policies(session_factory, embeddings, query, k, policy_max_distance)
        return PolicySearchResult(query=query, hits=hits)

    tools: list[BaseTool] = [
        StructuredTool.from_function(
            get_customer,
            name="get_customer",
            description="Look up a customer by name or alias. Returns found/ambiguous/not_found with the customer record.",
            args_schema=GetCustomerArgs,
        ),
        StructuredTool.from_function(
            search_products,
            name="search_products",
            description="Search the product catalog by name or alias (English or Spanish). Returns candidate products with SKU and catalog price.",
            args_schema=SearchProductsArgs,
        ),
        StructuredTool.from_function(
            check_stock,
            name="check_stock",
            description="Check how many of a product (by product_id) can be fulfilled for a requested quantity.",
            args_schema=CheckStockArgs,
        ),
    ]
    if embeddings is not None:  # M4: absent when policy search is disabled
        tools.append(
            StructuredTool.from_function(
                search_policies,
                name="search_policies",
                description=(
                    "Semantic search over the company's commercial policies (delivery cut-offs, partial shipments, "
                    "discounts, payment terms). Informational only; it never changes prices, stock or approvals."
                ),
                args_schema=SearchPoliciesArgs,
            )
        )
    return tools


_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool")


def run_tool(tool: BaseTool, args: dict[str, Any], timeout: float = TOOL_TIMEOUT_SECONDS) -> BaseModel:
    """Invoke a tool with a hard timeout. Raises on tool error/timeout (caller makes a ToolMessage).

    The worker thread runs in a copy of the caller's context so the active LangChain/LangGraph run (and with
    it LangSmith's trace tree) is inherited; without it every tool call shows up as a separate root trace.
    """
    ctx = contextvars.copy_context()
    fut = _executor.submit(ctx.run, tool.invoke, args)
    try:
        return fut.result(timeout=timeout)
    except FutureTimeout as e:
        raise TimeoutError(f"tool {tool.name} timed out after {timeout}s") from e
