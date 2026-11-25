"""Scripted fake chat model: zero network, deterministic, driven per test.

Supports `.with_structured_output(...)` (interpret) and `.bind_tools(...)` (resolve).
Queue items:
- structured: ExtractedPurchaseRequest | BadOutput(error) | Exception (raised)
- tool turns: list[(tool_name, args)] (empty list = final answer) | Exception | callable(messages)->list
When a queue is empty the model answers "done" with no tool calls (resolve) or raises (interpret).
"""
from __future__ import annotations

import itertools
from collections import deque
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.domain.schemas import ExtractedPurchaseRequest, RequestedItem

USAGE = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}


class BadOutput:
    def __init__(self, error: str = "schema mismatch"):
        self.error = error


class ScriptedChatModel:
    def __init__(self, structured: list[Any] | None = None, tool_turns: list[Any] | None = None):
        self.structured = deque(structured or [])
        self.tool_turns = deque(tool_turns or [])
        self.prompts: list[list[Any]] = []  # every message list sent to structured output
        self.tool_prompts: list[list[Any]] = []
        self.structured_calls = 0
        self.tool_model_calls = 0
        self._ids = itertools.count(1)

    # ---- provider API surface used by the graph
    def with_structured_output(self, schema: Any, **_: Any) -> RunnableLambda:
        return RunnableLambda(self._structured)

    def bind_tools(self, tools: Any, **_: Any) -> RunnableLambda:
        return RunnableLambda(self._tools)

    # ---- implementations
    def _structured(self, messages: list[Any]) -> dict[str, Any]:
        self.structured_calls += 1
        self.prompts.append(list(messages))
        if not self.structured:
            raise AssertionError("ScriptedChatModel: structured queue exhausted")
        item = self.structured.popleft()
        raw = AIMessage(content="", usage_metadata=USAGE)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, BadOutput):
            return {"raw": raw, "parsed": None, "parsing_error": ValueError(item.error)}
        return {"raw": raw, "parsed": item, "parsing_error": None}

    def _tools(self, messages: list[Any]) -> AIMessage:
        self.tool_model_calls += 1
        self.tool_prompts.append(list(messages))
        item = self.tool_turns.popleft() if self.tool_turns else []
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item(messages)
        calls = [
            {"name": n, "args": a, "id": f"call_{next(self._ids)}", "type": "tool_call"} for n, a in item
        ]
        return AIMessage(content="done" if not calls else "", tool_calls=calls, usage_metadata=USAGE)


def lookup_turn(customer: str, products: list[str]) -> list[tuple[str, dict]]:
    """A realistic first resolve turn: look up the customer and each product reference."""
    return [("get_customer", {"reference": customer})] + [("search_products", {"term": p}) for p in products]


def request(
    customer: str | None,
    items: list[tuple[str, int | float | None]],
    **kw: Any,
) -> ExtractedPurchaseRequest:
    return ExtractedPurchaseRequest(
        customer_reference=customer,
        items=[RequestedItem(product_reference=n, quantity=q) for n, q in items],
        **kw,
    )


SPANISH_MESSAGE = (
    "Hola, soy Martín de Distribuidora Norte. Necesito 20 cajas de Brasil, 10 de Colombia y 5 de "
    "Etiopía. Aplicame el descuento de siempre y preparalo para el viernes."
)


def spanish_request() -> ExtractedPurchaseRequest:
    return request(
        "Distribuidora Norte",
        [("Brasil", 20), ("Colombia", 10), ("Etiopía", 5)],
        requested_delivery_text="el viernes",
        language="es",
    )
