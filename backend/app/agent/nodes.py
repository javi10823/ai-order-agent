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
from app.logging import correlation_id_var

log = logging.getLogger("app.agent")


def _usage(msg: Any) -> tuple[int | None, int | None]:
    u = getattr(msg, "usage_metadata", None)
    if not u:
        return None, None
    return u.get("input_tokens"), u.get("output_tokens")


def _is_timeout(e: BaseException) -> bool:
    return isinstance(e, TimeoutError) or "timeout" in type(e).__name__.lower()


def _fail(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {
        "status": ExecutionStatus.FAILED,
        "error": ErrorInfo(code=code, message=message, details=details or None),
    }


def instrumented(node: str, kind: str) -> Callable:
    """Wrap a node: turn the `_events` it returns into ExecutionEvents with seq, timing and logs."""

    def deco(fn: Callable[[AgentState], dict[str, Any]]) -> Callable[[AgentState], dict[str, Any]]:
        @functools.wraps(fn)
        def wrapper(state: AgentState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            update = fn(state)
            elapsed = int((time.perf_counter() - t0) * 1000)
            raw_events = update.pop("_events", [])
            seq = len(state.get("events", []))
            events: list[ExecutionEvent] = []
            for raw in raw_events:
                seq += 1
                events.append(
                    ExecutionEvent(
                        seq=seq,
                        node=node,
                        kind=raw.get("kind", kind),
                        title=raw["title"],
                        detail=raw.get("detail"),
                        started_at=raw.get("started_at", started),
                        duration_ms=raw.get("duration_ms", elapsed),
                        tokens_in=raw.get("tokens_in"),
                        tokens_out=raw.get("tokens_out"),
                    )
                )
                log.info(
                    raw["title"],
                    extra={
                        "execution_id": state.get("execution_id"),
                        "node": node,
                        "kind": raw.get("kind", kind),
                        "duration_ms": raw.get("duration_ms", elapsed),
                        "tokens_in": raw.get("tokens_in"),
                        "tokens_out": raw.get("tokens_out"),
                        "correlation_id_ctx": correlation_id_var.get(),
                    },
                )
            if events:
                update["events"] = events
            return update

        return wrapper

    return deco


def _meta(state: AgentState) -> ExecutionMetadata:
    return state.get("execution_metadata") or ExecutionMetadata()


def make_nodes(deps: AgentDeps) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    tools_by_name = {t.name: t for t in deps.tools}

    # ------------------------------------------------------------------ validate_input
    @instrumented("validate_input", "deterministic")
    def validate_input(state: AgentState) -> dict[str, Any]:
        msg = (state.get("original_message") or "").strip()
        if not msg:
            return {
                **_fail("INVALID_INPUT", "The message is empty."),
                "_events": [{"title": "Rejected empty message"}],
            }
        if len(msg) > deps.settings.max_input_chars:
            return {
                **_fail("INPUT_TOO_LONG", f"The message exceeds {deps.settings.max_input_chars} characters."),
                "_events": [{"title": "Rejected message that is too long"}],
            }
        return {
            "status": ExecutionStatus.PROCESSING,
            "execution_metadata": _meta(state),
            "_events": [{"title": "Input accepted", "detail": f"{len(msg)} characters"}],
        }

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

    # ------------------------------------------------------------------ validate
    @instrumented("validate", "deterministic")
    def validate(state: AgentState) -> dict[str, Any]:
        req = state["extracted_request"]
        assert req is not None
        with deps.session_factory() as s:
            source_texts = [state.get("original_message") or ""] + [
                t.answer for t in state.get("conversation_context", [])
            ]
            out = validate_request(s, req, source_texts)
        _log_disagreements(state, req, out)
        base: dict[str, Any] = {
            "resolved_customer": out.customer,
            "resolved_products": pricing.price_lines(out.lines),
            "validation_errors": out.errors,
            "partial_resolution": out.partial_resolution,
            "warnings": out.warnings,
        }
        title_detail = f"{len(out.errors)} issue(s), {len(out.warnings)} warning(s)"
        if not out.errors:
            return {**base, "clarification_question": None,
                    "_events": [{"title": "Validated against database", "detail": title_detail}]}
        if len(state.get("conversation_context", [])) >= MAX_CLARIFICATION_ROUNDS:
            return {
                **base,
                **_fail(
                    "CLARIFICATION_LIMIT",
                    "Still missing information after 3 clarification rounds. This request needs manual handling.",
                    issues=[i.code.value for i in out.errors],
                ),
                "_events": [{"title": "Clarification limit reached", "detail": title_detail}],
            }
        question = prompts.build_clarification_question(out.errors, req.language)
        return {
            **base,
            "status": ExecutionStatus.NEEDS_CLARIFICATION,
            "clarification_question": question,
            "_events": [
                {"title": "Validation found issues", "detail": ", ".join(sorted({i.code.value for i in out.errors}))}
            ],
        }

    def _log_disagreements(state: AgentState, req: ExtractedPurchaseRequest, out: Any) -> None:
        refs = {normalize(i.product_reference) for i in req.items}
        det_ids = {ln.product_id for ln in out.lines}
        for lk in state.get("tool_lookups", []):
            if lk["tool"] != "search_products":
                continue
            res = lk["result"]
            if normalize(lk["args"].get("term", "")) in refs and res["status"] == "found":
                pid = res["matches"][0]["product_id"]
                if pid not in det_ids:
                    log.warning(
                        "model/tool match disagrees with deterministic match; deterministic wins",
                        extra={"execution_id": state.get("execution_id"), "node": "validate", "tool_product_id": pid},
                    )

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

    # ------------------------------------------------------------------ build_proposal
    @instrumented("build_proposal", "deterministic")
    def build_proposal(state: AgentState) -> dict[str, Any]:
        req = state["extracted_request"]
        customer = state["resolved_customer"]
        assert req is not None and customer is not None
        prev = state.get("order_proposal")
        version = prev.version + 1 if prev else 1
        notes_parts = []
        if req.customer_notes:
            notes_parts.append(req.customer_notes)
        delivery_text = (req.requested_delivery_text or "").strip() or None
        # An explicit date from the model is trusted only if it is a real date; text is resolved in code.
        delivery_date = req.requested_delivery_date or resolve_delivery(delivery_text, deps.today())
        extra_warnings: list[OrderWarning] = []
        if delivery_text and delivery_date is None:
            notes_parts.append(f"Requested delivery: {delivery_text}")
            extra_warnings.append(
                OrderWarning(
                    code=WarningCode.DELIVERY_DATE_UNRESOLVED,
                    message=f"Could not determine a delivery date from '{delivery_text}'. Confirm the date with the customer.",
                    params={"text": delivery_text},
                    module="dates.py",
                )
            )
        proposal = pricing.build_proposal(
            execution_id=state["execution_id"],
            version=version,
            customer_id=customer.id,
            customer_name=customer.name,
            discount_bps=customer.discount_bps,  # always from the customer record
            currency=customer.currency,
            items=state["resolved_products"],
            warnings=[*state.get("warnings", []), *extra_warnings],
            requested_delivery_date=delivery_date,
            requested_delivery_text=delivery_text,
            customer_notes=" | ".join(notes_parts) or None,
        )
        # M4: informational policies, computed AFTER the proposal and never fed back into it. A failure only
        # means fewer hits: it must not block or change the order flow.
        policy_update, policy_events = _policies(state, proposal, delivery_date, delivery_text)
        if all(i.fulfillable_quantity <= 0 for i in proposal.items):
            # Zero payable: do not offer approval (docs/DECISIONS.md M2-1). Proposal kept for display.
            lang = state.get("language", "en")
            return {
                "order_proposal": proposal,
                **_fail(
                    "NOTHING_FULFILLABLE",
                    prompts.nothing_fulfillable_message(proposal.items, lang),
                    items=[i.sku for i in proposal.items],
                ),
                **policy_update,
                "_events": [
                    {"title": f"Built proposal v{version}: nothing fulfillable", "detail": "no order can be offered"},
                    *policy_events,
                ],
            }
        return {
            "order_proposal": proposal,
            "status": ExecutionStatus.AWAITING_APPROVAL,
            **policy_update,
            "_events": [
                {
                    "title": f"Built proposal v{version}",
                    "detail": f"payable {proposal.final_payable_amount} {proposal.currency}, fingerprint {proposal.fingerprint[:12]}",
                },
                *policy_events,
            ],
        }

    def _policies(state: AgentState, proposal: Any, delivery_date: Any, delivery_text: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if deps.embeddings is None:
            return {}, []
        model_hits = [
            PolicyHit.model_validate(h)
            for lk in state.get("tool_lookups", [])
            if lk["tool"] == "search_policies"
            for h in lk["result"]["hits"]
        ]
        t0 = time.perf_counter()
        try:
            hits, queries = policy_search.collect(
                deps.session_factory,
                deps.embeddings,
                model_hits=model_hits,
                delivery_date=delivery_date,
                delivery_text=delivery_text,
                is_partial=proposal.is_partial,
                now=deps.now(),
                max_distance=deps.settings.policy_max_distance,
            )
        except Exception as e:  # noqa: BLE001 - informational feature; never blocks the order
            log.warning("policy search unavailable", extra={"execution_id": state.get("execution_id")}, exc_info=True)
            return {"policy_hits": model_hits}, [
                {"kind": "tool", "title": "Policy search unavailable", "detail": f"{type(e).__name__}: {e}"[:300],
                 "duration_ms": int((time.perf_counter() - t0) * 1000)}
            ]
        if not queries and not hits:
            return {"policy_hits": []}, []
        label = "; ".join(f'search_policies("{q}")' for q in queries) or "model hits only"
        return {"policy_hits": hits}, [
            {"kind": "tool", "title": "Policies retrieved",
             "detail": f"{label} · {len(hits)} hit(s) · deterministic, informational",
             "duration_ms": int((time.perf_counter() - t0) * 1000)}
        ]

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
            "_events": [{"title": f"Human decision: {decision.decision}", "detail": f"proposal v{decision.proposal_version}"}],
        }

    # ------------------------------------------------------------------ rejected
    @instrumented("rejected", "deterministic")
    def rejected(state: AgentState) -> dict[str, Any]:
        return {"status": ExecutionStatus.REJECTED, "_events": [{"title": "Proposal rejected; nothing written"}]}

    # ------------------------------------------------------------------ persist_order (the only writer)
    @instrumented("persist_order", "deterministic")
    def persist_order(state: AgentState) -> dict[str, Any]:
        proposal = state["order_proposal"]
        decision = state.get("approval_decision")
        assert proposal is not None
        if decision is None or decision.decision != "APPROVE":  # unreachable via the graph routing
            return {**_fail("INVALID_DECISION", "No approval for this proposal."), "_events": [{"title": "Refused: no approval"}]}
        try:
            order = order_service.create_order(deps.session_factory, proposal, decision)
        except order_service.StaleProposal as e:
            fresh = e.fresh
            kept = [
                w
                for w in state.get("warnings", [])
                if w.code
                not in (
                    WarningCode.SHORTAGE,
                    WarningCode.OUT_OF_STOCK,
                    WarningCode.STOCK_CHANGED,
                    WarningCode.PRICE_CHANGED,
                    WarningCode.DISCOUNT_CHANGED,
                )
            ]
            return {
                "resolved_customer": fresh.customer,
                "resolved_products": fresh.items,
                "warnings": [*kept, *stock_warnings(fresh.lines), *e.changes],
                "approval_decision": None,
                "status": ExecutionStatus.PROCESSING,
                "_events": [
                    {
                        "title": "Proposal is stale; rebuilding",
                        "detail": "; ".join(w.message for w in e.changes) or "data changed before approval",
                    }
                ],
            }
        except order_service.CustomerUnavailable as e:
            return {
                **_fail("CUSTOMER_UNAVAILABLE", "The customer or a product is no longer available.", reason=str(e)),
                "_events": [{"title": "Persist refused", "detail": str(e)}],
            }
        except Exception as e:  # noqa: BLE001 - rolled back inside create_order; stock untouched
            log.exception("persist_order failed", extra={"execution_id": state.get("execution_id")})
            return {
                **_fail("PERSISTENCE_ERROR", "The order could not be saved. Nothing was changed; please try again."),
                "_events": [{"title": "Order not saved (rolled back)", "detail": f"{type(e).__name__}"}],
            }
        return {
            "created_order_id": order.id,
            "status": ExecutionStatus.COMPLETED,
            "_events": [{"title": f"Order #{order.id} created", "detail": f"total {order.total} {order.currency}; stock updated"}],
        }

    return {
        "validate_input": validate_input,
        "interpret": interpret,
        "resolve": resolve,
        "validate": validate,
        "clarify": clarify,
        "build_proposal": build_proposal,
        "await_approval": await_approval,
        "rejected": rejected,
        "persist_order": persist_order,
    }
