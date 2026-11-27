"""Reply draft for a shortage: a model writes it, code owns every number in it.

The draft is produced from the deterministic `RecoveryPlan`. Before it is shown, `numbers_ok` checks that every
money amount it mentions is one the plan/proposal actually contains and that the payable total is present; if the
model invents or changes a number, the deterministic template is used instead (`source="template"`). Nothing is sent.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from app.config import Settings
from pydantic import BaseModel

from app.domain.schemas import OrderProposal, RecoveryPlan, ReplyDraft

log = logging.getLogger("app.recovery")

class DraftText(BaseModel):
    """What the model writes: only text. Language/source are set by code, never by the model."""

    subject: str
    body: str


SYSTEM = """You draft a short, friendly reply from a coffee distributor to a customer whose order has a stock shortage.
Rules:
- Write in the language given in `language`. es: warm Rioplatense Spanish using "vos" (no "Estimado", no "Le informamos"); en: friendly and plain. First-name basis, short sentences.
- Use ONLY the facts and numbers in the JSON. Never invent, round, convert or change a price, quantity, date or total.
- Say what ships now and what the payable total is for that part. Write every amount with a $ sign and copy it exactly as it appears in the JSON.
- For each short product offer the options that exist in the JSON (a substitute product, and/or waiting for the restock date with a split shipment) and ask which they prefer.
- Do not promise anything not in the JSON. No discounts beyond the ones shown. Keep it under 160 words.
Return subject and body."""


def _money_values(*amounts: Any) -> set[Decimal]:
    return {Decimal(str(a)).quantize(Decimal("0.01")) for a in amounts if a is not None}


def allowed_amounts(proposal: OrderProposal, plan: RecoveryPlan) -> set[Decimal]:
    vals = _money_values(
        proposal.final_payable_amount, proposal.fulfillable_subtotal, proposal.discount_amount,
        proposal.requested_total, proposal.requested_subtotal, plan.at_risk_value,
    )
    for it in proposal.items:
        vals |= _money_values(it.unit_price, it.line_total, it.requested_line_total)
    for ln in plan.lines:
        for s in ln.substitutes:
            vals |= _money_values(s.unit_price, s.estimated_total)
    return vals


_NUM = r"\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?"
# an amount is a number next to a currency marker, before ("$45", "USD 45") or after ("45 USD", "45 dólares")
_AMOUNT = re.compile(rf"(?:US\$|\$|USD)\s?({_NUM})|({_NUM})\s?(?:USD\b|US\$|\$|d[oó]lares\b)", re.I)


def _amounts(text: str) -> list[str]:
    return [a or b for a, b in _AMOUNT.findall(text)]


def _parse(s: str) -> Decimal | None:
    s = s.strip()
    if re.search(r"[.,]\d{1,2}$", s):
        head, dec = re.split(r"[.,](?=\d{1,2}$)", s)
        return Decimal(re.sub(r"[.,]", "", head) + "." + dec)
    try:
        return Decimal(re.sub(r"[.,]", "", s))
    except Exception:  # noqa: BLE001
        return None


def numbers_issues(body: str, proposal: OrderProposal, plan: RecoveryPlan) -> list[str]:
    """Why a draft fails the numbers check (empty = it passes). Amounts only, never the text itself."""
    allowed = allowed_amounts(proposal, plan)
    found = [_parse(m) for m in _amounts(body)]
    if not found or any(v is None for v in found):
        return ["no amounts found"]  # the payable total must be stated
    issues = [f"amount not in the plan: {v}" for v in found if v is not None and v.quantize(Decimal("0.01")) not in allowed]
    if proposal.final_payable_amount.quantize(Decimal("0.01")) not in {v.quantize(Decimal("0.01")) for v in found if v is not None}:
        issues.append("payable total missing")
    return issues


def numbers_ok(body: str, proposal: OrderProposal, plan: RecoveryPlan) -> bool:
    return not numbers_issues(body, proposal, plan)


# ------------------------------------------------------------------------------------------ template (fallback)
def _fmt(v: Decimal | str, lang: str, currency: str = "USD") -> str:
    d = Decimal(str(v)).quantize(Decimal("0.01"))
    s = f"{d:,.2f}"
    if lang == "es":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"${s}"


def _day(d: date, lang: str) -> str:
    months = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    return f"{d.day} de {months[d.month - 1]}" if lang == "es" else d.strftime("%B %d").replace(" 0", " ")


def template_draft(proposal: OrderProposal, plan: RecoveryPlan, lang: str) -> ReplyDraft:
    es = lang == "es"
    ship = [i for i in proposal.items if i.fulfillable_quantity > 0]
    now_txt = ", ".join(f"{i.fulfillable_quantity} {i.product_name}" for i in ship) or ("nada por ahora" if es else "nothing for now")
    total = _fmt(proposal.final_payable_amount, lang)
    lines: list[str] = []
    for ln in plan.lines:
        opts: list[str] = []
        if ln.restock:
            r = ln.restock
            if es:
                opts.append(f"esperar al {_day(r.eta, lang)} y enviarte {r.ship_later_quantity} {ln.product_name} en un segundo envío")
            else:
                opts.append(f"wait until {_day(r.eta, lang)} and receive {r.ship_later_quantity} {ln.product_name} in a second shipment")
        for s in ln.substitutes:
            if es:
                opts.append(f"cambiar por {s.name} a {_fmt(s.unit_price, lang)} la caja ({s.quantity} cajas: {_fmt(s.estimated_total, lang)} con tu descuento)")
            else:
                opts.append(f"switch to {s.name} at {_fmt(s.unit_price, lang)} per box ({s.quantity} boxes: {_fmt(s.estimated_total, lang)} with your discount)")
        if es:
            lines.append(f"- {ln.product_name}: nos faltan {ln.shortage} de {ln.requested} cajas. Opciones: " + ("; ".join(opts) if opts else "te avisamos apenas ingrese stock") + ".")
        else:
            lines.append(f"- {ln.product_name}: we are short {ln.shortage} of {ln.requested} boxes. Options: " + ("; ".join(opts) if opts else "we will let you know as soon as stock arrives") + ".")
    if es:
        body = f"Hola, gracias por tu pedido. Podemos enviarte ahora: {now_txt}. El total a pagar por esa parte es {total}.\n\n" + "\n".join(lines) + "\n\n¿Cuál preferís?"
        subject = f"Tu pedido: envío parcial y opciones para completarlo ({proposal.customer_name})"
    else:
        body = f"Hi, thanks for your order. We can ship now: {now_txt}. The payable total for that part is {total}.\n\n" + "\n".join(lines) + "\n\nWhich option do you prefer?"
        subject = f"Your order: partial shipment and options to complete it ({proposal.customer_name})"
    return ReplyDraft(subject=subject, body=body, language="es" if es else "en", source="template")


# ------------------------------------------------------------------------------------------ model draft
def _facts(proposal: OrderProposal, plan: RecoveryPlan, lang: str) -> dict[str, Any]:
    return {
        "language": lang,
        "customer": proposal.customer_name,
        "currency": proposal.currency,
        "ship_now": [{"product": i.product_name, "boxes": i.fulfillable_quantity, "unit_price": str(i.unit_price)} for i in proposal.items if i.fulfillable_quantity > 0],
        "payable_total_for_ship_now": str(proposal.final_payable_amount),
        "discount_percent": str(proposal.discount_percentage),
        "short": [
            {
                "product": ln.product_name, "requested": ln.requested, "short_boxes": ln.shortage,
                "restock": ln.restock.model_dump(mode="json") if ln.restock else None,
                "substitutes": [{"product": s.name, "unit_price": str(s.unit_price), "boxes": s.quantity, "estimated_total_with_discount": str(s.estimated_total)} for s in ln.substitutes],
            }
            for ln in plan.lines
        ],
    }


async def _draft_with_model(model: Any, facts: dict[str, Any]) -> ReplyDraft:
    from agents import Agent, AgentOutputSchema, ModelSettings, RunConfig, Runner  # noqa: PLC0415

    agent = Agent(
        name="shortage_replier", instructions=SYSTEM, model=model, model_settings=ModelSettings(temperature=0.2),
        output_type=AgentOutputSchema(DraftText, strict_json_schema=False),
    )
    res = await Runner.run(agent, json.dumps(facts, ensure_ascii=False), max_turns=1, run_config=RunConfig(workflow_name="shortage-reply", tracing_disabled=True))
    out = res.final_output
    d = out if isinstance(out, DraftText) else DraftText.model_validate(out)
    return ReplyDraft(subject=d.subject.strip(), body=d.body.strip(), language=facts["language"], source="model")


def make_draft(
    settings: Settings,
    proposal: OrderProposal,
    plan: RecoveryPlan,
    language: str | None,
    model_factory: Callable[[], Any] | None = None,
) -> ReplyDraft:
    lang = language if language in ("en", "es") else "en"
    if model_factory is None:
        if settings.llm_mode == "fake" or not settings.llm_configured:
            return template_draft(proposal, plan, lang)  # no model available: deterministic template
        from app.agent_sdk.runner import default_model_factory  # noqa: PLC0415

        model_factory = default_model_factory(settings)
    model = model_factory()

    async def go() -> ReplyDraft:
        try:
            return await _draft_with_model(model, _facts(proposal, plan, lang))
        finally:
            close = getattr(getattr(model, "_client", None), "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # noqa: BLE001
                    pass

    try:
        draft = asyncio.run(go())
    except Exception:  # noqa: BLE001 - a failed draft must never block the page: fall back to the template
        log.warning("reply draft failed; using template", exc_info=True)
        return template_draft(proposal, plan, lang)
    issues = numbers_issues(draft.body, proposal, plan)
    if issues:
        log.warning("reply draft failed the numbers check; using template: %s", "; ".join(issues), extra={"execution_id": proposal.execution_id})
        return template_draft(proposal, plan, lang)
    return draft
