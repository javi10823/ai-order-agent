"""The written autopilot policy: every blocking rule, the limit, and what stays out of the auto path."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain import autopilot
from app.domain.pricing import LineInput, build_proposal, price_lines
from app.domain.schemas import AgentResponse, ExecutionStatus, OrderWarning, PolicyHit, WarningCode
from app.pipeline.state import MAX_MODEL_TURNS  # noqa: F401


def _resp(*, available=100, requested=10, warnings=(), status=ExecutionStatus.AWAITING_APPROVAL, hits=(), price=2000) -> AgentResponse:
    items = price_lines([LineInput(1, "COF-BRA-001", "Brazil Coffee", "box", price, "USD", available, requested)])
    p = build_proposal(execution_id="e", version=1, customer_id=1, customer_name="Northern", discount_bps=1000, currency="USD", items=items, warnings=list(warnings))
    from app.domain.schemas import ExecutionMetrics

    return AgentResponse(execution_id="e", status=status, message="", proposal=p, policy_hits=list(hits), events=[], metrics=ExecutionMetrics(
        total_duration_ms=0, tokens_in=0, tokens_out=0, tool_calls=0, model_turns=0, tool_budget=10, turn_budget=4, clarification_rounds=0))


def ev(r, **kw):
    return autopilot.evaluate(r, enabled=kw.get("enabled", True), max_total_cents=kw.get("limit", 100_000))


def test_a_clean_order_is_approved_when_enabled():
    v = ev(_resp())
    assert v.approve and v.reasons == [] and v.risk == 0


def test_nothing_is_approved_when_the_feature_is_off():
    v = ev(_resp(), enabled=False)
    assert not v.approve and v.reasons == []  # clean, but nobody may approve without the switch


@pytest.mark.parametrize(
    "kw,reason",
    [
        (dict(available=3, requested=10), "PARTIAL_STOCK"),
        (dict(requested=1000, available=2000), "OVER_LIMIT"),
        (dict(warnings=[OrderWarning(code=WarningCode.IGNORED_PRICE_REQUEST, message="x")]), "GUARDRAIL_TRIGGERED"),
        (dict(warnings=[OrderWarning(code=WarningCode.IGNORED_APPROVAL_CLAIM, message="x")]), "GUARDRAIL_TRIGGERED"),
        (dict(warnings=[OrderWarning(code=WarningCode.QUANTITY_ANOMALY, message="x")]), "QUANTITY_ANOMALY"),
        (dict(warnings=[OrderWarning(code=WarningCode.USUAL_ITEM_MISSING, message="x")]), "USUAL_ITEM_MISSING"),
        (dict(warnings=[OrderWarning(code=WarningCode.DELIVERY_DATE_UNRESOLVED, message="x")]), "DELIVERY_UNCLEAR"),
        (dict(hits=[PolicyHit(code="DEL-02", title="t", snippet="s", distance=0.1, status="late")]), "DELIVERY_AT_RISK"),
    ],
)
def test_each_blocking_rule_sends_the_order_to_a_person(kw, reason):
    v = ev(_resp(**kw))
    assert not v.approve and reason in v.reasons and v.risk >= autopilot.BLOCKING[reason]


def test_a_repeat_of_the_last_order_is_not_a_blocking_reason():
    v = ev(_resp(warnings=[OrderWarning(code=WarningCode.REORDER_FROM_HISTORY, message="x")]))
    assert v.approve


def test_the_limit_is_inclusive_and_compares_the_payable_total():
    r = _resp(requested=50)  # 50 x $20 less 10% = $900.00
    assert r.proposal.final_payable_amount == Decimal("900.00")
    assert ev(r, limit=90_000).approve
    assert not ev(r, limit=89_999).approve


def test_reasons_add_up_so_the_riskiest_message_sorts_first():
    both = ev(_resp(available=3, requested=10, warnings=[OrderWarning(code=WarningCode.IGNORED_PRICE_REQUEST, message="x")]))
    one = ev(_resp(available=3, requested=10))
    assert both.risk == autopilot.BLOCKING["GUARDRAIL_TRIGGERED"] + autopilot.BLOCKING["PARTIAL_STOCK"] > one.risk


@pytest.mark.parametrize("status", [ExecutionStatus.NEEDS_CLARIFICATION, ExecutionStatus.FAILED])
def test_clarification_and_failures_are_never_approved(status):
    v = ev(_resp(status=status))
    assert not v.approve and v.reasons == [status.value]


def test_only_a_proposal_awaiting_approval_can_be_approved():
    for status in (ExecutionStatus.COMPLETED, ExecutionStatus.REJECTED):
        assert not ev(_resp(status=status)).approve


def test_orders_read_from_a_photo_or_voice_note_go_to_a_person_unless_allowed():
    r = _resp()
    v = autopilot.evaluate(r, enabled=True, max_total_cents=100_000, attachment="image")
    assert not v.approve and v.reasons == ["READ_FROM_ATTACHMENT"]
    assert autopilot.evaluate(r, enabled=True, max_total_cents=100_000, attachment="image", allow_attachments=True).approve
    assert autopilot.evaluate(r, enabled=True, max_total_cents=100_000, attachment=None).approve
