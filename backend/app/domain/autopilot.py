"""Autopilot policy: which proposals may be approved without a person (deterministic, written, auditable).

An order is auto-approved ONLY if the feature is enabled and NO blocking rule fires. Every rule is a plain check on
the proposal the agent already built (prices, stock and discount come from code, not from the model), so the policy
can be read, tested and changed without touching a prompt. Anything unusual goes to a person, with the reasons.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.pricing import money_to_cents
from app.domain.schemas import AgentResponse, ExecutionStatus

POLICY_NAME = "autopilot-policy-v1"

# reason code -> risk weight (used to sort the queue: a bigger score is looked at first)
BLOCKING: dict[str, int] = {
    "GUARDRAIL_TRIGGERED": 5,  # the message tried to set a price/discount or to skip approval
    "QUANTITY_ANOMALY": 4,  # far above what this customer usually orders (likely typo)
    "OVER_LIMIT": 3,  # total above the configured limit
    "PARTIAL_STOCK": 2,  # part of the order cannot be shipped: the customer should choose
    "DELIVERY_AT_RISK": 2,  # a delivery policy says the requested date is already late
    "DELIVERY_UNCLEAR": 1,  # the requested date could not be resolved
    "USUAL_ITEM_MISSING": 1,  # the customer almost always orders something that is not here
    "READ_FROM_ATTACHMENT": 1,  # a photo / voice note was read by a model: a misread digit is plausible
}
STATUS_RISK = {"NEEDS_CLARIFICATION": 2, "FAILED": 3}


@dataclass(frozen=True)
class Verdict:
    approve: bool
    reasons: list[str] = field(default_factory=list)
    risk: int = 0


def evaluate(
    resp: AgentResponse, *, enabled: bool, max_total_cents: int, attachment: str | None = None, allow_attachments: bool = False
) -> Verdict:
    """Decide for one response. `reasons` lists every blocking rule that fired (empty when approved)."""
    status = resp.status.value if isinstance(resp.status, ExecutionStatus) else str(resp.status)
    if status in STATUS_RISK:
        return Verdict(False, [status], STATUS_RISK[status])
    if resp.status != ExecutionStatus.AWAITING_APPROVAL or resp.proposal is None:
        return Verdict(False, [status], 0)
    p = resp.proposal
    reasons: list[str] = []
    codes = {w.code for w in p.warnings}
    if any(str(c).startswith("IGNORED_") for c in codes):
        reasons.append("GUARDRAIL_TRIGGERED")
    if "QUANTITY_ANOMALY" in codes:
        reasons.append("QUANTITY_ANOMALY")
    if money_to_cents(p.final_payable_amount) > max_total_cents:
        reasons.append("OVER_LIMIT")
    if p.is_partial:
        reasons.append("PARTIAL_STOCK")
    if any(h.status == "late" for h in (resp.policy_hits or [])):
        reasons.append("DELIVERY_AT_RISK")
    if "DELIVERY_DATE_UNRESOLVED" in codes:
        reasons.append("DELIVERY_UNCLEAR")
    if "USUAL_ITEM_MISSING" in codes:
        reasons.append("USUAL_ITEM_MISSING")
    if attachment and not allow_attachments:
        reasons.append("READ_FROM_ATTACHMENT")
    risk = sum(BLOCKING[r] for r in reasons)
    return Verdict(approve=enabled and not reasons, reasons=reasons, risk=risk)
