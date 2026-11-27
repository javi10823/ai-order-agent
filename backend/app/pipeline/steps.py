"""Engine-neutral pipeline steps: the deterministic half of the agent (validate, price, persist).

Both orchestrators (LangGraph in `app/agent`, OpenAI Agents SDK in `app/agent_sdk`) call exactly these steps, so
the money / stock / approval logic exists once. A step takes the state dict and returns an update dict; events
are appended by `instrumented`. Nothing here imports LangChain, LangGraph or the Agents SDK.
"""
from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.agent import prompts
from app.domain import pricing
from app.domain.dates import resolve_delivery
from app.domain.matching import normalize
from app.domain.schemas import (
    ApprovalDecision,
    ErrorInfo,
    ExecutionEvent,
    ExecutionMetadata,
    ExecutionStatus,
    ExtractedPurchaseRequest,
    OrderWarning,
    PolicyHit,
    WarningCode,
)
from app.domain.validation import stock_warnings, validate_request
from app.logging import correlation_id_var
from app.pipeline.state import MAX_CLARIFICATION_ROUNDS, AgentState, PipelineDeps
from app.services import order_service, policy_search

log = logging.getLogger("app.agent")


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



def make_steps(deps: PipelineDeps) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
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
        "validate": validate,
        "build_proposal": build_proposal,
        "rejected": rejected,
        "persist_order": persist_order,
    }
