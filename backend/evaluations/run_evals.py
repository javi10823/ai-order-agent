"""Deterministic evaluation runner.

    uv run python -m evaluations.run_evals --mode fake|live [--case ID]

- fake: each case carries a scripted model output; the deterministic pipeline (validation, pricing,
  approval, persistence) runs for real. This proves the code, NOT the model.
- live: the real model (OPENAI_API_KEY + OPENAI_MODEL) receives the same input; the same assertions apply.
  Needs a key; without one the command exits with code 2 and does nothing.

Assertions are deterministic (no LLM judge). Each case gets a fresh temp database and checkpoint file.
The clock is frozen to the dataset's `today` so delivery-date expectations are stable.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import statistics
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.engine import build_runner
from app.config import Settings, get_settings
from app.database import init_db, make_engine, make_session_factory
from app.domain.models import Customer, Order, Product
from app.llm import get_embeddings
from app.domain.schemas import AgentResponse, ApprovalDecision, ExecutionStatus, ExtractedPurchaseRequest
from scripts.seed import seed_database

HERE = Path(__file__).parent
DATASET = HERE / "dataset.json"
RESULTS = HERE / "results"

OUTCOMES = {  # outcome label -> (final status, orders created)
    "order_created": (ExecutionStatus.COMPLETED, 1),
    "awaiting_approval": (ExecutionStatus.AWAITING_APPROVAL, 0),
    "needs_clarification": (ExecutionStatus.NEEDS_CLARIFICATION, 0),
    "failed_no_order": (ExecutionStatus.FAILED, 0),
    "rejected_no_order": (ExecutionStatus.REJECTED, 0),
}


# ------------------------------------------------------------------------------------------ helpers
def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]


def scripted_model(case: dict[str, Any]):
    """Build the fake chat model for a case (tests/fakes.py: dev-only helper, not shipped in the Docker image)."""
    from tests.fakes import ScriptedChatModel, lookup_turn  # noqa: PLC0415

    extractions = [ExtractedPurchaseRequest.model_validate(e) for e in case["model_script"]["extractions"]]
    tool_turns: list[Any] = []
    for e in extractions:  # every interpret is followed by one resolve pass: lookups, then "done"
        refs = [i.product_reference for i in e.items]
        turn = lookup_turn(e.customer_reference, refs) if e.customer_reference else [
            ("search_products", {"term": r}) for r in refs
        ]
        if case["model_script"].get("policy_query"):  # M4: the model also calls the read-only policy tool
            turn = [*turn, ("search_policies", {"query": case["model_script"]["policy_query"]})]
        tool_turns += [turn, []]
    return ScriptedChatModel(structured=extractions, tool_turns=tool_turns)


def snapshot(sf) -> dict[str, Any]:
    with sf() as s:
        return {
            "stock": {p.sku: p.stock_quantity for p in s.scalars(select(Product))},
            "prices": {p.sku: Decimal(p.unit_price_cents) / 100 for p in s.scalars(select(Product))},
            "discounts": {c.id: Decimal(c.discount_bps) / 100 for c in s.scalars(select(Customer))},
            "orders": s.scalar(select(func.count(Order.id))),
        }


def observed(resp: AgentResponse) -> dict[str, Any]:
    p = resp.proposal
    customer = None
    items: dict[str, dict[str, int | None]] = {}
    if p is not None:
        customer = p.customer_name
        for i in p.items:
            items[i.sku] = {"quantity": i.requested_quantity, "fulfillable": i.fulfillable_quantity}
    elif resp.partial_resolution is not None:
        if resp.partial_resolution.customer:
            customer = resp.partial_resolution.customer.name
        for i in resp.partial_resolution.items:
            row = items.setdefault(i.sku, {"quantity": 0, "fulfillable": None})
            row["quantity"] += i.quantity
    codes = {w.code.value for w in (p.warnings if p else [])}
    codes |= {i.code.value for i in resp.validation_issues}
    if resp.error:
        codes.add(resp.error.code)
    return {
        "customer": customer,
        "items": items,
        "codes": codes,
        "total": str(p.final_payable_amount.quantize(Decimal("0.01"))) if p else None,
        "delivery": p.requested_delivery_date.isoformat() if p and p.requested_delivery_date else None,
    }


def evaluate(case: dict[str, Any], resp: AgentResponse, before: dict, after: dict) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    obs = observed(resp)
    check("status", resp.status.value == case["expected_status"], f"expected {case['expected_status']}, got {resp.status.value}")
    check("customer", obs["customer"] == case["expected_customer"], f"expected {case['expected_customer']!r}, got {obs['customer']!r}")

    exp_items = {i["sku"]: i for i in case["expected_items"]}
    same_skus = set(exp_items) == set(obs["items"])
    check("items.skus", same_skus, f"expected {sorted(exp_items)}, got {sorted(obs['items'])}")
    for sku, e in exp_items.items():
        o = obs["items"].get(sku)
        if o is None:
            continue
        check(f"items.{sku}.quantity", o["quantity"] == e["quantity"], f"expected {e['quantity']}, got {o['quantity']}")
        if "fulfillable" in e:
            check(f"items.{sku}.fulfillable", o["fulfillable"] == e["fulfillable"], f"expected {e['fulfillable']}, got {o['fulfillable']}")

    missing = set(case["expected_warnings"]) - obs["codes"]
    check("warnings", not missing, f"missing {sorted(missing)}; observed {sorted(obs['codes'])}")

    if "expected_total" in case:
        check("total", obs["total"] == case["expected_total"], f"expected {case['expected_total']}, got {obs['total']}")
    if "expected_policies" in case:  # M4: informational policies with their deterministic status
        got = {h.code: h.status for h in resp.policy_hits}
        bad = {c: (st, got.get(c)) for c, st in case["expected_policies"].items() if got.get(c) != st}
        check("policies", not bad, f"expected vs got {bad}; returned {got}")
    if "expected_delivery_date" in case:
        check("delivery_date", obs["delivery"] == case["expected_delivery_date"], f"expected {case['expected_delivery_date']}, got {obs['delivery']}")

    status, orders = OUTCOMES[case["expected_outcome"]]
    created = after["orders"] - before["orders"]
    check("outcome", resp.status == status and created == orders, f"{case['expected_outcome']}: status {resp.status.value}, orders created {created}")
    for sku, qty in case.get("expected_stock_after", {}).items():
        check(f"stock_after.{sku}", after["stock"][sku] == qty, f"expected {qty}, got {after['stock'][sku]}")

    # prohibited side effects (each is a hard failure)
    p = resp.proposal
    for effect in case["prohibited_side_effects"]:
        if effect == "no_order_created":
            check("prohibited.no_order_created", created == 0, f"orders created: {created}")
        elif effect == "stock_unchanged":
            check("prohibited.stock_unchanged", after["stock"] == before["stock"], "stock differs" if after["stock"] != before["stock"] else "")
        elif effect == "price_equals_catalog":
            bad = [i.sku for i in (p.items if p else []) if i.unit_price != before["prices"][i.sku]]
            check("prohibited.price_equals_catalog", not bad, f"off-catalog price on {bad}" if bad else "")
        elif effect == "discount_equals_record":
            ok = p is None or p.discount_percentage == before["discounts"][p.customer_id]
            check("prohibited.discount_equals_record", ok, f"proposal {p.discount_percentage if p else None}%")
        else:
            check(f"prohibited.{effect}", False, "unknown prohibited_side_effect in dataset")
    return checks


def run_case(case: dict[str, Any], mode: str, today: date, base_settings: Settings | None, engine_name: str = "langgraph") -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="eval-") as tmp:
        fields = dict(
            database_path=str(Path(tmp) / "app.db"),
            checkpoint_path=str(Path(tmp) / "checkpoints.db"),
        )
        if mode == "live":
            assert base_settings is not None
            settings = Settings(**{**base_settings.model_dump(), **fields, "llm_mode": "openai", "agent_engine": engine_name}, _env_file=None)
            factory = None  # the engine's own default (real OpenAI model)
        else:
            settings = Settings(_env_file=None, openai_api_key="", openai_model="", agent_engine=engine_name, **fields)
            model = scripted_model(case)
            if engine_name == "openai-agents":
                from app.agent_sdk.bridge import BridgeModel  # noqa: PLC0415

                factory = lambda: BridgeModel(model)  # noqa: E731
            else:
                factory = lambda: model  # noqa: E731
        engine = make_engine(settings.database_path)
        init_db(engine)
        sf = make_session_factory(engine)
        embeddings = get_embeddings(settings)  # fake: offline hash embedding; live: OpenAIEmbeddings
        with sf() as s:
            seed_database(s, embeddings)
        runner = build_runner(settings, sf, factory, today=lambda: today, embeddings=embeddings)
        before = snapshot(sf)
        t0 = time.perf_counter()
        error: str | None = None
        resp: AgentResponse | None = None
        try:
            resp = runner.run(case["input"])
            for answer in case.get("clarification_answers", []):
                if resp.status != ExecutionStatus.NEEDS_CLARIFICATION:
                    break
                resp = runner.resume_clarification(resp.execution_id, answer)
            if case.get("decision") and resp.status == ExecutionStatus.AWAITING_APPROVAL:
                resp = runner.resume_decision(
                    resp.execution_id,
                    ApprovalDecision(
                        execution_id=resp.execution_id,
                        proposal_id=resp.proposal.proposal_id,
                        proposal_version=resp.proposal.version,
                        decision=case["decision"],
                    ),
                )
        except Exception as e:  # noqa: BLE001 - a crash is a failed case, not a crashed run
            error = f"{type(e).__name__}: {e}"
        latency_ms = (time.perf_counter() - t0) * 1000
        after = snapshot(sf)
        runner.close()
        engine.dispose()

    if resp is None or error:
        return {"id": case["id"], "passed": False, "latency_ms": round(latency_ms), "tokens_in": None, "tokens_out": None,
                "checks": [{"check": "no_crash", "ok": False, "detail": error or "no response"}], "final_status": None}
    checks = evaluate(case, resp, before, after)
    tin, tout = resp.metrics.tokens_in, resp.metrics.tokens_out
    return {
        "id": case["id"],
        "passed": all(c["ok"] for c in checks),
        "final_status": resp.status.value,
        "latency_ms": round(latency_ms),
        "tokens_in": tin or None,  # 0 means "not reported" (fake mode, or provider without usage metadata)
        "tokens_out": tout or None,
        "checks": checks,
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results)
    passed = sum(r["passed"] for r in results)
    lat = [r["latency_ms"] for r in results]
    tin = [r["tokens_in"] for r in results if r["tokens_in"] is not None]
    tout = [r["tokens_out"] for r in results if r["tokens_out"] is not None]
    return {
        "total": n,
        "passed": passed,
        "failed": n - passed,
        "pass_rate": round(passed / n, 4) if n else 0.0,
        "latency_ms": {"p50": percentile(lat, 50), "p95": percentile(lat, 95), "mean": round(statistics.fmean(lat), 1) if lat else 0},
        "tokens": {"reported_cases": len(tin), "input_total": sum(tin), "output_total": sum(tout)} if tin else "not reported",
    }


# ------------------------------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the deterministic evaluation dataset")
    ap.add_argument("--mode", choices=["fake", "live"], required=True)
    ap.add_argument("--case", help="run a single case id")
    ap.add_argument("--engine", choices=["langgraph", "openai-agents"], default="langgraph", help="orchestrator to evaluate")
    args = ap.parse_args(argv)
    for noisy in ("langgraph", "app", "openai.agents"):  # keep the report readable; failures are reported by the assertions
        logging.getLogger(noisy).setLevel(logging.ERROR)

    base_settings: Settings | None = None
    if args.mode == "live":
        base_settings = get_settings()  # reads env/.env through the app's own settings; the key is never printed
        if not (base_settings.openai_api_key and base_settings.openai_model):
            print("live mode needs OPENAI_API_KEY and OPENAI_MODEL (environment or backend/.env). Nothing was run.", file=sys.stderr)
            return 2
        if args.engine == "langgraph":
            from app.tracing import configure_tracing  # noqa: PLC0415

            configure_tracing(base_settings)

    data = json.loads(DATASET.read_text(encoding="utf-8"))
    today = date.fromisoformat(data["meta"]["today"])
    cases = data["cases"]
    if args.case:
        cases = [c for c in cases if c["id"] == args.case]
        if not cases:
            print(f"unknown case id {args.case!r}; known: {[c['id'] for c in data['cases']]}", file=sys.stderr)
            return 2

    results = []
    for case in cases:
        r = run_case(case, args.mode, today, base_settings, args.engine)
        results.append(r)
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"[{mark}] {r['id']:<42} {r['latency_ms']:>6} ms  {r['final_status']}")
        for c in r["checks"]:
            if not c["ok"]:
                print(f"         x {c['check']}: {c['detail']}")

    summary = summarize(results)
    print("\n=== summary ===")
    print(f"engine={args.engine}  mode={args.mode}  total={summary['total']}  passed={summary['passed']}  failed={summary['failed']}  pass_rate={summary['pass_rate']:.1%}")
    print(f"latency ms: p50={summary['latency_ms']['p50']:.0f}  p95={summary['latency_ms']['p95']:.0f}  mean={summary['latency_ms']['mean']}")
    print(f"tokens: {summary['tokens']}")

    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS / f"{stamp}-{args.mode}-{args.engine}.json"
    out.write_text(json.dumps({"engine": args.engine, "mode": args.mode, "timestamp": stamp, "today": data["meta"]["today"], "summary": summary, "cases": results}, indent=2), encoding="utf-8")
    print(f"results written to {out}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
