"""Graph nodes. Every node appends ExecutionEvent(s). Interrupt nodes are read-only (they re-run on resume)."""
from __future__ import annotations

import functools
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.types import interrupt
from pydantic import ValidationError

from app.agent import prompts
from app.agent.state import (
    MAX_CLARIFICATION_ROUNDS,
    MAX_MODEL_TURNS,
    MAX_TOOL_CALLS,
    AgentDeps,
    AgentState,
)
from app.agent.tools import run_tool
from app.domain import pricing
from app.domain.dates import resolve_delivery
from app.domain.matching import normalize
from app.domain.schemas import (
    ApprovalDecision,
    ClarificationTurn,
    ErrorInfo,
    ExecutionEvent,
    ExecutionMetadata,
    ExecutionStatus,
    ExtractedPurchaseRequest,
    OrderWarning,
)
from app.domain.validation import stock_warnings, validate_request
from app.domain.schemas import PolicyHit, WarningCode
from app.services import policy_search
from app.services import order_service
from app.pipeline.steps import _fail, _meta, instrumented, make_steps

log = logging.getLogger("app.agent")


def _usage(msg: Any) -> tuple[int | None, int | None]:
    u = getattr(msg, "usage_metadata", None)
    if not u:
        return None, None
    return u.get("input_tokens"), u.get("output_tokens")


def _is_timeout(e: BaseException) -> bool:
    return isinstance(e, TimeoutError) or "timeout" in type(e).__name__.lower()



def make_nodes(deps: AgentDeps) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    tools_by_name = {t.name: t for t in deps.tools}
    steps = make_steps(deps)  # the engine-neutral deterministic steps (app/pipeline/steps.py)

    # ------------------------------------------------------------------ interpret
    @instrumented("interpret", "ai")
    def interpret(state: AgentState) -> dict[str, Any]:
        try:
            model = deps.chat_model_factory()
        except Exception as e:  # LLMNotConfigured or provider init error
            return {**_fail("LLM_NOT_CONFIGURED", str(e)), "_events": [{"title": "LLM unavailable", "detail": str(e)}]}
        structured = model.with_structured_output(ExtractedPurchaseRequest, method="function_calling", include_raw=True)
        messages: list[Any] = [
            SystemMessage(prompts.INTERPRET_SYSTEM),
            HumanMessage(
                prompts.interpret_user_prompt(
                    state["original_message"], state.get("conversation_context", [])
                )
            ),
        ]
        meta = _meta(state).model_copy()
        events: list[dict[str, Any]] = []
        tokens_in = tokens_out = 0
        last_err = ""
        timed_out = False
        for attempt in (1, 2):
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            try:
                out = structured.invoke(messages)
            except Exception as e:  # noqa: BLE001
                timed_out = _is_timeout(e)
                last_err = f"{type(e).__name__}: {e}"
                events.append(
                    {
                        "title": f"Interpret attempt {attempt} failed",
                        "detail": last_err[:300],
                        "started_at": started,
                        "duration_ms": int((time.perf_counter() - t0) * 1000),
                    }
                )
                if isinstance(e, ValidationError) and attempt == 1:
                    messages.append(HumanMessage(prompts.repair_prompt(str(e))))
                continue
            meta.model_turns += 1
            raw = out.get("raw") if isinstance(out, dict) else None
            ti, to = _usage(raw)
            tokens_in += ti or 0
            tokens_out += to or 0
            parsed = out.get("parsed") if isinstance(out, dict) else out
            perr = out.get("parsing_error") if isinstance(out, dict) else None
            if parsed is not None and perr is None:
                timed_out = False
                req = parsed if isinstance(parsed, ExtractedPurchaseRequest) else ExtractedPurchaseRequest.model_validate(parsed)
                events.append(
                    {
                        "title": "Extracted purchase request",
                        "detail": f"customer={req.customer_reference!r}, {len(req.items)} item(s), language={req.language}",
                        "started_at": started,
                        "duration_ms": int((time.perf_counter() - t0) * 1000),
                        "tokens_in": ti,
                        "tokens_out": to,
                    }
                )
                return {
                    "extracted_request": req,
                    "language": req.language,
                    "status": ExecutionStatus.PROCESSING,
                    "clarification_question": None,
                    "execution_metadata": meta,
                    "_events": events,
                }
            timed_out = False
            last_err = f"invalid structured output: {perr}"
            events.append(
                {
                    "title": f"Interpret attempt {attempt}: invalid structured output",
                    "detail": str(perr)[:300],
                    "started_at": started,
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "tokens_in": ti,
                    "tokens_out": to,
                }
            )
            if attempt == 1:
                messages.append(HumanMessage(prompts.repair_prompt(str(perr))))
        code = "LLM_TIMEOUT" if timed_out else "LLM_INVALID_OUTPUT"
        return {
            **_fail(code, "The model could not produce a usable interpretation.", last_error=last_err[:300]),
            "execution_metadata": meta,
            "_events": events,
        }

    # ------------------------------------------------------------------ resolve
    @instrumented("resolve", "ai")
    def resolve(state: AgentState) -> dict[str, Any]:
        req = state["extracted_request"]
        assert req is not None
        meta = _meta(state).model_copy()
        events: list[dict[str, Any]] = []
        lookups: list[dict[str, Any]] = []
        try:
            model = deps.chat_model_factory().bind_tools(deps.tools)
        except Exception as e:  # noqa: BLE001
            return {**_fail("LLM_NOT_CONFIGURED", str(e)), "_events": [{"title": "LLM unavailable", "detail": str(e)}]}
        msgs: list[Any] = [SystemMessage(prompts.RESOLVE_SYSTEM), HumanMessage(prompts.resolve_user_prompt(req))]
        turns = calls = failures = successes = 0
        while turns < MAX_MODEL_TURNS and calls < MAX_TOOL_CALLS:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            try:
                ai = model.invoke(msgs)
            except Exception as e:  # noqa: BLE001 - lookups are advisory, validation re-resolves from DB
                events.append(
                    {
                        "title": "Model turn failed during resolve",
                        "detail": f"{type(e).__name__}: {e}"[:300],
                        "started_at": started,
                        "duration_ms": int((time.perf_counter() - t0) * 1000),
                    }
                )
                break
            turns += 1
            ti, to = _usage(ai)
            n_calls = len(getattr(ai, "tool_calls", None) or [])
            events.append(
                {
                    "title": f"Model turn {turns}: {n_calls} tool call(s)" if n_calls else f"Model turn {turns}: done",
                    "started_at": started,
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "tokens_in": ti,
                    "tokens_out": to,
                }
            )
            msgs.append(ai)
            if not n_calls:
                break
            for tc in ai.tool_calls:
                tt0 = time.perf_counter()
                tstart = datetime.now(UTC)
                tool = tools_by_name.get(tc["name"])
                if calls >= MAX_TOOL_CALLS:
                    msgs.append(ToolMessage("error: tool call budget exhausted", tool_call_id=tc["id"], status="error"))
                    continue
                calls += 1
                title = f"{tc['name']}({json.dumps(tc['args'], ensure_ascii=False)})"
                if tool is None:
                    failures += 1
                    msgs.append(ToolMessage(f"error: unknown tool {tc['name']}", tool_call_id=tc["id"], status="error"))
                    events.append({"kind": "tool", "title": title, "detail": "unknown tool", "started_at": tstart,
                                   "duration_ms": int((time.perf_counter() - tt0) * 1000)})
                    continue
                try:
                    result = run_tool(tool, tc["args"])
                    successes += 1
                    msgs.append(ToolMessage(result.model_dump_json(), tool_call_id=tc["id"]))
                    lookups.append(
                        {"tool": tc["name"], "args": tc["args"], "result": result.model_dump(mode="json")}
                    )
                    if tc["name"] == "search_policies":
                        events.append({"kind": "tool", "title": "Policies retrieved",
                                       "detail": f'search_policies({json.dumps(tc["args"].get("query", ""), ensure_ascii=False)}) · {len(result.hits)} hit(s)',
                                       "started_at": tstart, "duration_ms": int((time.perf_counter() - tt0) * 1000)})
                        continue
                    detail = getattr(result, "status", None)
                    events.append({"kind": "tool", "title": title, "detail": f"status={detail}", "started_at": tstart,
                                   "duration_ms": int((time.perf_counter() - tt0) * 1000)})
                except Exception as e:  # noqa: BLE001 - becomes a ToolMessage error, model may retry in budget
                    failures += 1
                    msgs.append(ToolMessage(f"error: {type(e).__name__}: {e}", tool_call_id=tc["id"], status="error"))
                    events.append({"kind": "tool", "title": title, "detail": f"error: {e}"[:300], "started_at": tstart,
                                   "duration_ms": int((time.perf_counter() - tt0) * 1000)})
        meta.model_turns += turns
        meta.tool_calls += calls
        meta.tool_failures += failures
        meta.tool_successes += successes
        update: dict[str, Any] = {
            "messages": msgs,
            "tool_lookups": lookups,
            "execution_metadata": meta,
            "_events": events or [{"title": "No lookups performed"}],
        }
        if failures >= 3 and successes == 0:
            update.update(_fail("TOOL_UNAVAILABLE", "Lookup tools are failing; cannot continue."))
        return update

    # ------------------------------------------------------------------ clarify (interrupt #1)
    @instrumented("clarify", "human")
    def clarify(state: AgentState) -> dict[str, Any]:
        question = state.get("clarification_question") or ""
        # Read-only before interrupt(): this node re-runs from the top on resume.
        answer = interrupt({"type": "clarification", "execution_id": state["execution_id"], "question": question})
        answer = str(answer).strip()[: deps.settings.max_input_chars]
        meta = _meta(state).model_copy()
        meta.clarification_rounds += 1
        return {
            "conversation_context": [*state.get("conversation_context", []), ClarificationTurn(question=question, answer=answer)],
            "execution_metadata": meta,
            "clarification_question": None,
            "status": ExecutionStatus.PROCESSING,
            "_events": [{"title": "Customer answered clarification", "detail": f"round {meta.clarification_rounds}"}],
        }

    # ------------------------------------------------------------------ await_approval (interrupt #2)
    @instrumented("await_approval", "human")
    def await_approval(state: AgentState) -> dict[str, Any]:
        p = state["order_proposal"]
        assert p is not None
        # Read-only before interrupt(). Only the API's /decision endpoint can resume this.
        raw = interrupt(
            {"type": "approval", "execution_id": state["execution_id"], "proposal_id": p.proposal_id, "proposal_version": p.version}
        )
        decision = ApprovalDecision.model_validate(raw)
        return {
            "approval_decision": decision,
            "_events": [
                {"title": f"Policy decision: {decision.decision}", "detail": f"autopilot policy; proposal v{decision.proposal_version}", "kind": "deterministic"}
                if decision.actor == "autopilot"
                else {"title": f"Human decision: {decision.decision}", "detail": f"proposal v{decision.proposal_version}"}
            ],
        }

    return {
        "validate_input": steps["validate_input"],
        "interpret": interpret,
        "resolve": resolve,
        "validate": steps["validate"],
        "clarify": clarify,
        "build_proposal": steps["build_proposal"],
        "await_approval": await_approval,
        "rejected": steps["rejected"],
        "persist_order": steps["persist_order"],
    }
