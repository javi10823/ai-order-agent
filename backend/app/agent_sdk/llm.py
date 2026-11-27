"""The two LLM steps of the pipeline, implemented with the OpenAI Agents SDK.

* `extract`: an Agent with `output_type=ExtractedPurchaseRequest` (structured output), one repair attempt.
* `resolve`: an Agent with read-only function tools, capped at MAX_MODEL_TURNS turns and MAX_TOOL_CALLS calls.

Both return the same update dicts as the LangGraph nodes, so the rest of the pipeline is shared.
Nothing here can write: no tool creates orders or changes prices, and prices/stock are re-read by code afterwards.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from agents import (
    Agent,
    AgentOutputSchema,
    FunctionTool,
    ModelSettings,
    RunConfig,
    RunContextWrapper,
    RunHooks,
    Runner,
)
from agents.exceptions import MaxTurnsExceeded, ModelBehaviorError
from agents.models.interface import Model
from pydantic import ValidationError

from app.agent import prompts
from app.domain.schemas import ExecutionStatus, ExtractedPurchaseRequest
from app.pipeline.lookups import DESCRIPTIONS
from app.pipeline.state import MAX_MODEL_TURNS, MAX_TOOL_CALLS
from app.pipeline.steps import _fail, _meta

TOOL_TIMEOUT_SECONDS = 5.0
ModelFactory = Callable[[], Model]


class LLMNotConfigured(RuntimeError):
    pass


def _is_timeout(e: BaseException) -> bool:
    return isinstance(e, TimeoutError | asyncio.TimeoutError) or "timeout" in type(e).__name__.lower()


def _run(coro_fn: Callable[[Model], Any], model: Model) -> Any:
    """Run an SDK coroutine in its own event loop and close the model's HTTP client inside that loop.

    Each call gets a fresh loop (the API is synchronous), so a client left open would be torn down after the loop
    is closed and print "Event loop is closed" tracebacks. The factory builds a fresh model for every call.
    """

    async def main() -> Any:
        try:
            return await coro_fn(model)
        finally:
            client = getattr(model, "_client", None)
            close = getattr(client, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # noqa: BLE001 - cleanup must never mask the result
                    pass

    return asyncio.run(main())


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


# ---------------------------------------------------------------------------------------------- extraction
async def _extract_once(model: Model, input: Any, run_config: RunConfig) -> tuple[ExtractedPurchaseRequest, int, int]:
    agent = Agent(
        name="extractor",
        instructions=prompts.INTERPRET_SYSTEM,
        model=model,
        model_settings=ModelSettings(temperature=0),
        output_type=AgentOutputSchema(ExtractedPurchaseRequest, strict_json_schema=False),
    )
    res = await Runner.run(agent, input, max_turns=1, run_config=run_config)
    u = res.context_wrapper.usage
    out = res.final_output
    req = out if isinstance(out, ExtractedPurchaseRequest) else ExtractedPurchaseRequest.model_validate(out)
    return req, u.input_tokens, u.output_tokens


def extract(state: dict[str, Any], model_factory: ModelFactory, run_config: RunConfig) -> dict[str, Any]:
    """Counterpart of the LangGraph `interpret` node (2 attempts, repair prompt after an invalid output)."""
    started0 = datetime.now(UTC)
    try:
        model_factory()  # fail fast and clearly when the LLM is not configured
    except Exception as e:  # noqa: BLE001 - LLMNotConfigured or provider init error
        return {**_fail("LLM_NOT_CONFIGURED", str(e)), "events": [_ev("interpret", "LLM unavailable", str(e), started0, 0)]}
    first = prompts.interpret_user_prompt(state["original_message"], state.get("conversation_context", []))
    image = state.get("image_data_url")
    content: Any = first if not image else [{"type": "input_text", "text": first}, {"type": "input_image", "image_url": image, "detail": "high"}]
    items: list[dict[str, Any]] = [{"role": "user", "content": content}]
    meta = _meta(state).model_copy()
    events: list[Any] = []
    tokens_in = tokens_out = 0
    last_err = ""
    timed_out = False
    for attempt in (1, 2):
        t0 = time.perf_counter()
        started = datetime.now(UTC)
        try:
            req, ti, to = _run(lambda m: _extract_once(m, list(items), run_config), model_factory())
        except Exception as e:  # noqa: BLE001
            timed_out = _is_timeout(e) or _is_timeout(getattr(e, "__cause__", None) or e)
            last_err = f"{type(e).__name__}: {e}"
            events.append(_ev("interpret", f"Interpret attempt {attempt} failed", last_err[:300], started, _ms(t0)))
            if isinstance(e, ValidationError | ModelBehaviorError) and attempt == 1:
                timed_out = False
                items.append({"role": "user", "content": prompts.repair_prompt(str(e))})
            continue
        meta.model_turns += 1
        tokens_in += ti
        tokens_out += to
        events.append(
            _ev(
                "interpret",
                "Extracted purchase request",
                f"customer={req.customer_reference!r}, {len(req.items)} item(s), language={req.language}",
                started,
                _ms(t0),
                ti or None,
                to or None,
            )
        )
        return {
            "extracted_request": req,
            "language": req.language,
            "status": ExecutionStatus.PROCESSING,
            "clarification_question": None,
            "execution_metadata": meta,
            "events": events,
        }
    code = "LLM_TIMEOUT" if timed_out else "LLM_INVALID_OUTPUT"
    return {
        **_fail(code, "The model could not produce a usable interpretation.", last_error=last_err[:300]),
        "execution_metadata": meta,
        "events": events,
    }


def _ev(node: str, title: str, detail: str | None, started: datetime, duration_ms: int, ti: int | None = None, to: int | None = None, kind: str = "ai") -> dict[str, Any]:
    """Raw event; the runner numbers them (seq) when it appends them to the state."""
    return {"node": node, "kind": kind, "title": title, "detail": detail, "started_at": started, "duration_ms": duration_ms, "tokens_in": ti, "tokens_out": to}


# ---------------------------------------------------------------------------------------------- resolution
@dataclass
class ResolveCtx:
    events: list[dict[str, Any]] = field(default_factory=list)
    lookups: list[dict[str, Any]] = field(default_factory=list)
    turns: int = 0
    calls: int = 0
    failures: int = 0
    successes: int = 0
    _t: float = field(default_factory=time.perf_counter)
    _started: datetime = field(default_factory=lambda: datetime.now(UTC))


class _Hooks(RunHooks[ResolveCtx]):
    """Model-turn events with token usage, taken from the SDK's own hooks."""

    async def on_llm_start(self, context: RunContextWrapper[ResolveCtx], agent: Any, system_prompt: Any, input_items: Any) -> None:
        context.context._t = time.perf_counter()
        context.context._started = datetime.now(UTC)

    async def on_llm_end(self, context: RunContextWrapper[ResolveCtx], agent: Any, response: Any) -> None:
        c = context.context
        c.turns += 1
        n_calls = sum(1 for o in response.output if getattr(o, "type", "") == "function_call")
        c.events.append(
            _ev(
                "resolve",
                f"Model turn {c.turns}: {n_calls} tool call(s)" if n_calls else f"Model turn {c.turns}: done",
                None,
                c._started,
                _ms(c._t),
                response.usage.input_tokens or None,
                response.usage.output_tokens or None,
            )
        )


def _tool(name: str, fn: Callable[..., Any], schema: type) -> FunctionTool:
    async def invoke(ctx: RunContextWrapper[ResolveCtx], arguments: str) -> str:
        c = ctx.context
        if c.calls >= MAX_TOOL_CALLS:
            return "error: tool call budget exhausted"
        c.calls += 1
        t0 = time.perf_counter()
        started = datetime.now(UTC)
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        title = f"{name}({json.dumps(args, ensure_ascii=False)})"
        try:
            parsed = schema.model_validate(args).model_dump()
            result = await asyncio.wait_for(asyncio.to_thread(fn, **parsed), timeout=TOOL_TIMEOUT_SECONDS)
        except Exception as e:  # noqa: BLE001 - becomes a tool error the model may retry within budget
            c.failures += 1
            c.events.append(_ev("resolve", title, f"error: {e}"[:300], started, _ms(t0), kind="tool"))
            return f"error: {type(e).__name__}: {e}"
        c.successes += 1
        c.lookups.append({"tool": name, "args": args, "result": result.model_dump(mode="json")})
        if name == "search_policies":
            c.events.append(
                _ev("resolve", "Policies retrieved", f'search_policies({json.dumps(args.get("query", ""), ensure_ascii=False)}) · {len(result.hits)} hit(s)', started, _ms(t0), kind="tool")
            )
        else:
            c.events.append(_ev("resolve", title, f"status={getattr(result, 'status', None)}", started, _ms(t0), kind="tool"))
        return result.model_dump_json()

    return FunctionTool(
        name=name,
        description=DESCRIPTIONS[name],
        params_json_schema=schema.model_json_schema(),
        on_invoke_tool=invoke,
        strict_json_schema=False,
    )


def resolve(
    state: dict[str, Any],
    model_factory: ModelFactory,
    lookups: dict[str, tuple[Callable[..., Any], type]],
    run_config: RunConfig,
) -> dict[str, Any]:
    """Counterpart of the LangGraph `resolve` node: read-only lookups, advisory only (validation re-resolves from the DB)."""
    req = state["extracted_request"]
    meta = _meta(state).model_copy()
    started0 = datetime.now(UTC)
    try:
        model = model_factory()
    except Exception as e:  # noqa: BLE001
        return {**_fail("LLM_NOT_CONFIGURED", str(e)), "events": [_ev("resolve", "LLM unavailable", str(e), started0, 0)]}
    agent = Agent(
        name="resolver",
        instructions=prompts.RESOLVE_SYSTEM,
        model=model,
        model_settings=ModelSettings(temperature=0),
        tools=[_tool(n, fn, schema) for n, (fn, schema) in lookups.items()],
    )
    ctx = ResolveCtx()
    t0 = time.perf_counter()
    started = datetime.now(UTC)
    try:
        _run(lambda m: Runner.run(agent, prompts.resolve_user_prompt(req), context=ctx, hooks=_Hooks(), max_turns=MAX_MODEL_TURNS, run_config=run_config), model)
    except MaxTurnsExceeded:
        pass  # the turn cap ends the lookups; whatever was collected is used
    except Exception as e:  # noqa: BLE001 - lookups are advisory; validation re-resolves from the DB
        ctx.events.append(_ev("resolve", "Model turn failed during resolve", f"{type(e).__name__}: {e}"[:300], started, _ms(t0)))
    meta.model_turns += ctx.turns
    meta.tool_calls += ctx.calls
    meta.tool_failures += ctx.failures
    meta.tool_successes += ctx.successes
    update: dict[str, Any] = {
        "tool_lookups": ctx.lookups,
        "execution_metadata": meta,
        "events": ctx.events or [_ev("resolve", "No lookups performed", None, started, _ms(t0))],
    }
    if ctx.failures >= 3 and ctx.successes == 0:
        update.update(_fail("TOOL_UNAVAILABLE", "Lookup tools are failing; cannot continue."))
    return update
