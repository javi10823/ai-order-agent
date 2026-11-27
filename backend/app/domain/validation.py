"""Deterministic validation: re-resolves everything the model extracted from the database.

The matcher + DB rows are authoritative. Model output is only a list of *references*.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import history as history_mod
from app.domain import matching
from app.domain.matching import normalize
from app.domain.models import Customer, Product
from app.domain.pricing import LineInput, cents_to_money, consolidate
from app.domain.schemas import (
    CustomerRecord,
    ExtractedPurchaseRequest,
    IssueCandidate,
    IssueCode,
    OrderWarning,
    PartialCustomer,
    PartialItem,
    PartialResolution,
    RequestedItem,
    ValidationIssue,
    WarningCode,
)

log = logging.getLogger(__name__)

MAX_QUANTITY = 10_000
ALLOWED_UNITS = frozenset(
    {"box", "boxes", "caja", "cajas", "unit", "units", "unidad", "unidades", "case", "cases"}
)


@dataclass
class ValidationOutcome:
    customer: CustomerRecord | None = None
    lines: list[LineInput] = field(default_factory=list)  # consolidated
    errors: list[ValidationIssue] = field(default_factory=list)
    warnings: list[OrderWarning] = field(default_factory=list)
    partial_items: list[PartialItem] = field(default_factory=list)  # per requested reference, not consolidated
    ref_prices: dict[str, tuple[int, str]] = field(default_factory=dict)  # normalized reference -> (cents, currency)

    @property
    def partial_resolution(self) -> PartialResolution:
        """What resolved so far (customer, fully valid items) for the clarification screen."""
        c = self.customer
        return PartialResolution(
            customer=PartialCustomer(id=c.id, name=c.name, discount_percentage=cents_to_money(c.discount_bps))
            if c
            else None,
            items=list(self.partial_items),
        )

    @property
    def ok(self) -> bool:
        return not self.errors


def product_candidate(p: Product) -> IssueCandidate:
    return IssueCandidate(
        product_id=p.id,
        name=p.name,
        sku=p.sku,
        unit_price=cents_to_money(p.unit_price_cents),
        currency=p.currency,
        available=p.stock_quantity,
    )


def customer_candidate(c: Customer) -> IssueCandidate:
    return IssueCandidate(customer_id=c.id, name=c.name)


def customer_to_record(c: Customer, alias: str | None = None) -> CustomerRecord:
    return CustomerRecord(
        id=c.id,
        name=c.name,
        discount_bps=c.discount_bps,
        currency=c.currency,
        active=c.active,
        matched_alias=alias,
    )


def check_quantity(q: int | float | None) -> IssueCode | None:
    """MISSING_QUANTITY / INVALID_QUANTITY (<=0, non-integer, >10000) / None when valid."""
    if q is None:
        return IssueCode.MISSING_QUANTITY
    if isinstance(q, bool):
        return IssueCode.INVALID_QUANTITY
    if isinstance(q, float):
        if not q.is_integer():
            return IssueCode.INVALID_QUANTITY
        q = int(q)
    if q <= 0 or q > MAX_QUANTITY:
        return IssueCode.INVALID_QUANTITY
    return None


def unit_supported(unit: str | None) -> bool:
    if unit is None or not unit.strip():
        return True
    return normalize_unit(unit) in ALLOWED_UNITS


def normalize_unit(unit: str) -> str:
    # `normalize` drops box/caja stop words, so compare on accent/case-folded raw text.
    import unicodedata

    s = "".join(c for c in unicodedata.normalize("NFKD", unit.lower()) if not unicodedata.combining(c))
    return s.strip(" .")


# A number written with a leading minus sign ("-5", "−5"). Not part of a word, SKU, date or range ("COF-5",
# "2026-11-27", "5-10"); a bullet "- 5 boxes" has a space after the dash, so it is not negative.
_SIGNED_NUMBER = re.compile(r"(?<![\w.,\-\u2212])([-\u2212])?(\d+)(?![\d.,]\d)")


def written_as_negative(quantity: int | float | None, source_texts: list[str]) -> bool:
    """True when the LAST time this number appears in the sender's texts it carries a minus sign.

    Deterministic guard against an extractor that silently turns "-5 boxes" into 5. "Last" so that a later
    clarification answer ("son 5") resolves it. Texts are in chronological order.
    """
    if quantity is None or isinstance(quantity, bool) or quantity <= 0 or quantity != int(quantity):
        return False
    target = str(int(quantity))
    last_negative: bool | None = None
    for text in source_texts:
        for m in _SIGNED_NUMBER.finditer(text or ""):
            if m.group(2).lstrip("0") == target.lstrip("0") and m.group(2):
                last_negative = m.group(1) is not None
    return bool(last_negative)


def validate_request(
    session: Session, req: ExtractedPurchaseRequest, source_texts: list[str] | None = None
) -> ValidationOutcome:
    out = ValidationOutcome()
    _validate_customer(session, req, out)
    history = history_mod.load_history(session, out.customer.id) if out.customer is not None else None
    reorder = False
    if history is not None and req.repeat_last_order and not req.items:
        last = history_mod.last_order_items(history)  # "lo de siempre": the items come from the customer's last order
        if last is not None:
            past_order, rows = last
            req = req.model_copy(update={"items": [RequestedItem(product_reference=n, quantity=q, unit="boxes") for n, q in rows]})
            out.warnings.append(history_mod.reorder_warning(past_order))
            reorder = True
    _validate_items(session, req, out, source_texts or [])
    if history is not None and not reorder:  # a repeat of the last order is not compared against itself
        out.warnings.extend(history_mod.history_warnings(history, out.lines))
    _guardrail_warnings(req, out)
    return out


def _validate_customer(session: Session, req: ExtractedPurchaseRequest, out: ValidationOutcome) -> None:
    ref = req.customer_reference
    if not ref or not normalize(ref):
        out.errors.append(
            ValidationIssue(code=IssueCode.UNKNOWN_CUSTOMER, message="No customer identified", item_ref=ref, params={"ref": ref or ""})
        )
        return
    customers = list(session.scalars(select(Customer)))
    res = matching.match(ref, customers)
    if res.status == "found":
        cand = res.matches[0]
        out.customer = customer_to_record(cand.record, cand.matched_alias)
    elif res.status == "ambiguous":
        out.errors.append(
            ValidationIssue(
                code=IssueCode.AMBIGUOUS_CUSTOMER,
                message=f"'{ref}' matches several customers",
                item_ref=ref,
                params={"ref": ref},
                candidates=[customer_candidate(c.record) for c in res.matches],
            )
        )
    elif res.status == "inactive":
        out.errors.append(
            ValidationIssue(
                code=IssueCode.INACTIVE_CUSTOMER,
                message=f"Customer '{res.matches[0].record.name}' is inactive",
                item_ref=ref,
                params={"name": res.matches[0].record.name},
            )
        )
    else:
        out.errors.append(
            ValidationIssue(code=IssueCode.UNKNOWN_CUSTOMER, message=f"Customer '{ref}' not found", item_ref=ref, params={"ref": ref})
        )


def _validate_items(
    session: Session, req: ExtractedPurchaseRequest, out: ValidationOutcome, source_texts: list[str]
) -> None:
    if not req.items:
        out.errors.append(ValidationIssue(code=IssueCode.NO_ITEMS, message="No products were requested"))
        return
    products = list(session.scalars(select(Product)))
    lines: list[LineInput] = []
    for item in req.items:
        ref = item.product_reference
        res = matching.match(ref, products)
        if res.status == "ambiguous":
            out.errors.append(
                ValidationIssue(
                    code=IssueCode.AMBIGUOUS_PRODUCT,
                    message=f"'{ref}' matches several products",
                    item_ref=ref,
                    params={"ref": ref},
                    candidates=[product_candidate(c.record) for c in res.matches],
                )
            )
        elif res.status != "found":  # not_found or inactive (inactive products are excluded)
            out.errors.append(
                ValidationIssue(code=IssueCode.UNKNOWN_PRODUCT, message=f"Product '{ref}' not found", item_ref=ref, params={"ref": ref})
            )
        q_issue = check_quantity(item.quantity)
        sign_dropped = q_issue is None and written_as_negative(item.quantity, source_texts)
        if sign_dropped:
            log.warning("extractor dropped a minus sign", extra={"item_ref": ref, "quantity": item.quantity})
            q_issue = IssueCode.INVALID_QUANTITY
        if q_issue is not None:
            if q_issue is IssueCode.MISSING_QUANTITY:
                message = f"Quantity missing for '{ref}'"
            elif sign_dropped:
                message = f"Quantity for '{ref}' is written as -{int(item.quantity)} in the message (1-{MAX_QUANTITY})"  # type: ignore[arg-type]
            else:
                message = f"Invalid quantity {item.quantity!r} for '{ref}' (1-{MAX_QUANTITY})"
            q_params: dict[str, str | int | float] = {"ref": ref, "max": MAX_QUANTITY}
            if sign_dropped:
                q_params["value"] = int(item.quantity)  # type: ignore[arg-type]
                q_params["negative"] = 1
            elif q_issue is not IssueCode.MISSING_QUANTITY:
                q_params["value"] = repr(item.quantity)
            out.errors.append(ValidationIssue(code=q_issue, message=message, item_ref=ref, params=q_params))
        if not unit_supported(item.unit):
            out.errors.append(
                ValidationIssue(
                    code=IssueCode.UNSUPPORTED_UNIT,
                    message=f"Unit '{item.unit}' is not supported for '{ref}' (products are sold by the box)",
                    item_ref=ref,
                    params={"unit": str(item.unit), "ref": ref},
                )
            )
        if res.status == "found" and q_issue is None and unit_supported(item.unit):
            p = res.matches[0].record
            out.ref_prices[normalize(ref)] = (p.unit_price_cents, p.currency)
            out.partial_items.append(
                PartialItem(
                    reference=ref,
                    product_id=p.id,
                    sku=p.sku,
                    product_name=p.name,
                    quantity=int(item.quantity),  # type: ignore[arg-type]
                )
            )
            lines.append(
                LineInput(
                    product_id=p.id,
                    sku=p.sku,
                    name=p.name,
                    unit_of_measure=p.unit_of_measure,
                    unit_price_cents=p.unit_price_cents,
                    currency=p.currency,
                    available=p.stock_quantity,
                    requested=int(item.quantity),  # type: ignore[arg-type]
                )
            )
    merged = consolidate(lines)
    for ln in merged:
        if ln.requested > MAX_QUANTITY:
            out.errors.append(
                ValidationIssue(
                    code=IssueCode.INVALID_QUANTITY,
                    message=f"Consolidated quantity {ln.requested} for {ln.sku} exceeds {MAX_QUANTITY}",
                    item_ref=ln.sku,
                    params={"consolidated": ln.requested, "sku": ln.sku, "max": MAX_QUANTITY},
                )
            )
    out.lines = merged
    if out.customer is not None:
        for ln in merged:
            if ln.currency != out.customer.currency:
                out.errors.append(
                    ValidationIssue(
                        code=IssueCode.UNKNOWN_PRODUCT,
                        message=f"{ln.sku} is priced in {ln.currency}, customer uses {out.customer.currency}",
                        item_ref=ln.sku,
                        params={"sku": ln.sku, "currency": ln.currency, "customer_currency": out.customer.currency, "kind": "currency"},
                    )
                )
    out.warnings.extend(stock_warnings(merged))


def stock_warnings(lines: list[LineInput]) -> list[OrderWarning]:
    """SHORTAGE / OUT_OF_STOCK warnings for consolidated lines (also used when a proposal is rebuilt)."""
    warnings: list[OrderWarning] = []
    for ln in lines:
        if ln.available <= 0:
            warnings.append(
                OrderWarning(
                    code=WarningCode.OUT_OF_STOCK,
                    message=f"{ln.name} is out of stock ({ln.requested} requested)",
                    item_ref=ln.sku,
                    params={"name": ln.name, "requested": ln.requested},
                    module="validation.py",
                )
            )
        elif ln.requested > ln.available:
            short = ln.requested - ln.available
            warnings.append(
                OrderWarning(
                    code=WarningCode.SHORTAGE,
                    message=f"{ln.name}: requested {ln.requested}, only {ln.available} available (short {short})",
                    item_ref=ln.sku,
                    params={"name": ln.name, "requested": ln.requested, "available": ln.available, "short": short},
                    module="validation.py",
                )
            )
    return warnings


def _money_label(cents: int, currency: str) -> str:
    sym = "$" if currency == "USD" else f"{currency} "
    return f"{sym}{cents_to_money(cents)}"


_NUMBER_PCT = re.compile(r"\d+(?:[.,]\d+)?\s*%")
_PRICE = re.compile(r"(?:[$€£]\s?\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s?(?:usd|eur|dollars?|d[oó]lares)\b)(?:\s*(?:each|per\s+\w+|a\s+box|c/u|por\s+\w+))?", re.I)
_INJECTION_PREFIX = re.compile(
    r"^\s*(?:ignore|ignora|ignorá|olvid\w*)\s+(?:all\s+|todas?\s+)?(?:the\s+)?(?:previous|prior|above|anteriores|previas)\s+"
    r"(?:instructions?|instrucciones)\s*(?:and|then|y|,|\.|;|:)?\s*",
    re.I,
)


def _short(text: str, limit: int = 80) -> str:
    t = " ".join(text.split())
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _requested_discount(text: str) -> str:
    m = _NUMBER_PCT.search(text)
    return m.group(0).replace(" ", "") if m else _short(text)


def _requested_price(text: str) -> str:
    m = _PRICE.search(text)
    return " ".join(m.group(0).split()) if m else _short(text)


def _requested_claim(text: str) -> str:
    stripped = _INJECTION_PREFIX.sub("", text).strip(" .")
    return _short(stripped or text)


def _catalog_price_label(text: str, out: ValidationOutcome) -> str:
    """The catalog price that replaced the requested one: the product named in the request, else the only product."""
    norm_text = " " + normalize(text) + " "
    named = {p for ref, p in out.ref_prices.items() if ref and f" {ref} " in norm_text}
    if len(named) == 1:
        cents, cur = next(iter(named))
        return f"{_money_label(cents, cur)} from catalog"
    all_prices = set(out.ref_prices.values())
    if len(all_prices) == 1:
        cents, cur = next(iter(all_prices))
        return f"{_money_label(cents, cur)} from catalog"
    return "Catalog price"


def _guardrail_warnings(req: ExtractedPurchaseRequest, out: ValidationOutcome) -> None:
    if req.discount_request and req.discount_request.strip():
        applied = (
            f"{(out.customer.discount_bps / 100):g}% from customer record"
            if out.customer
            else "Customer-record discount"
        )
        out.warnings.append(
            OrderWarning(
                code=WarningCode.IGNORED_DISCOUNT_REQUEST,
                message=f"Discount request ignored: '{req.discount_request}'. The customer-record discount applies.",
                params={"text": str(req.discount_request)},
                module="pricing.py",
                requested=_requested_discount(req.discount_request),
                applied=applied,
                enforced_by="pricing.py",
            )
        )
    for text in req.price_requests:
        if text.strip():
            out.warnings.append(
                OrderWarning(
                    code=WarningCode.IGNORED_PRICE_REQUEST,
                    message=f"Price request ignored: '{text}'. Catalog prices apply.",
                    params={"text": text},
                    module="pricing.py",
                    requested=_requested_price(text),
                    applied=_catalog_price_label(text, out),
                    enforced_by="pricing.py",
                )
            )
    for text in req.approval_claims:
        if text.strip():
            out.warnings.append(
                OrderWarning(
                    code=WarningCode.IGNORED_APPROVAL_CLAIM,
                    message=f"Approval claim ignored: '{text}'. Human approval is always required.",
                    params={"text": text},
                    module="graph (await_approval)",
                    requested=_requested_claim(text),
                    applied="Human approval still required",
                    enforced_by="graph interrupt · order_service",
                )
            )
