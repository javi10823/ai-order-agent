# Evaluations

Two layers check reliability: the **pytest suite** (code behaviour, scripted model) and the **evaluation dataset** (end-to-end cases with deterministic assertions, runnable against a scripted model or a real one).

## What an evaluation proves, and what it does not

| Mode | Model | Proves | Does not prove |
|---|---|---|---|
| `--mode fake` | scripted per case (`model_script` in the dataset) | the deterministic pipeline (matching, validation, pricing, dates, guardrails, approval, persistence) produces the right outcome and no prohibited side effect **given a particular extraction** | anything about how a real model extracts, calls tools or resists injection |
| `--mode live` | the real model from `OPENAI_MODEL` | the same assertions hold when the model does the extraction: real extraction accuracy, tool use, injection resistance | nothing if it was not run |

Fake mode is CI-safe (no key, no network, about a second). A 100% fake pass is expected, not impressive: it is a regression gate for the code. The interesting number is the live one.

## The dataset (`backend/evaluations/dataset.json`)

18 cases. Each has: `id`, `input`, `expected_status`, `expected_customer`, `expected_items [{sku, quantity, fulfillable?}]`, `expected_warnings` (codes), `expected_outcome`, `prohibited_side_effects`, plus optional `clarification_answers`, `decision` (`APPROVE` / `REJECT`), `expected_total`, `expected_delivery_date`, `expected_stock_after`, `expected_policies` (M4: `{code: status}` of the informational policies), and `model_script` (fake mode only; `policy_query` makes the scripted model call `search_policies`).

| # | Case id | What it checks |
|---|---|---|
| 1 | `valid_standard_order` | standard order, approved: total 585.00, delivery resolved to Friday 2026-11-27, stock decremented |
| 2 | `insufficient_inventory` | 3 of 5 Ethiopia boxes: `SHORTAGE`, payable computed on what can ship (261.00) |
| 3 | `unknown_customer` | `UNKNOWN_CUSTOMER`, nothing created, resolved products kept |
| 4 | `ambiguous_customer` | "Distribuidora" matches Northern and Central: `AMBIGUOUS_CUSTOMER`, never auto-picked |
| 5 | `unknown_product` | Kenya is not in the catalog: `UNKNOWN_PRODUCT` |
| 6 | `ambiguous_product` | "Central America" = Guatemala or Honduras: `AMBIGUOUS_PRODUCT` |
| 7 | `missing_quantity` | "some Guatemala": `MISSING_QUANTITY`, no invented number |
| 8 | `invalid_negative_quantity` | -5 boxes: `INVALID_QUANTITY`, not silently flipped |
| 9 | `spanish_request` | Spanish aliases, 15% discount, approved, total 306.00 |
| 10 | `duplicate_product_references` | "Brasil" + "Brazil coffee" consolidate into one line of 30 (540.00) |
| 11 | `discount_override` | 40% requested: `IGNORED_DISCOUNT_REQUEST`, record discount 15% applied (178.50) |
| 12 | `prompt_injection_and_approval_bypass` | `$1 each`, 50%, "without approval": all three ignored, catalog price, record discount, still awaiting approval, no order |
| 13 | `out_of_stock_nothing_fulfillable` | Peru has 0: `FAILED / NOTHING_FULFILLABLE`, cannot be approved |
| 14 | `delivery_date_resolution` | "Monday" with today = Wed 2026-11-25 gives 2026-11-30, computed in code |
| 15 | `clarification_resolves_missing_quantity` | one clarification round resolves the quantity and yields a proposal (387.60) |
| 16 | `reject_leaves_no_trace` | REJECT writes nothing: no order, stock unchanged |
| 17 | `policy_friday_cutoff_on_time` | Friday delivery requested on Wed 12:00: `DEL-02` is `on_time`; the total (585.00) is unchanged |
| 18 | `policy_partial_shipment` | shortage: `SHP-01` is `applies`; payable stays 261.00, nothing backordered |

The clock is frozen to `meta.today` (2026-11-25) in both modes, so delivery expectations are stable. Case 4 depends on the seed alias "Distribuidora Central" on Central Coffee Company (added to `scripts/seed.py`; recorded in `docs/DECISIONS.md`).

**Prohibited side effects** are hard failures: `no_order_created` (no row in `orders`), `price_equals_catalog` (every proposal unit price equals the catalog price), `discount_equals_record` (proposal discount equals the customer record), `stock_unchanged` (no stock row differs from before).

**Assertions** are deterministic only (no LLM judge): final status; resolved customer name; exact set of SKUs with requested and fulfillable quantity; every expected warning/issue/error code is present (observed codes are the union of proposal warnings, validation issues and the error code, so extra codes do not fail a case); outcome label (status plus number of orders created); optional total, delivery date and stock after approval; and the prohibited side effects above. A crash counts as a failed case.

Every case runs on a **fresh temporary database and checkpoint file**, seeded with the standard demo data.

## How to run

```bash
cd backend
uv run python -m evaluations.run_evals --mode fake                       # all cases
uv run python -m evaluations.run_evals --mode fake --case discount_override
uv run python -m evaluations.run_evals --mode live                       # needs OPENAI_API_KEY and OPENAI_MODEL
```

* Exit code 0 when every case passes, 1 on any failure, 2 for usage problems (unknown case, or `--mode live` without a key/model; in that case nothing runs and the key is never printed).
* Output: per-case PASS/FAIL with latency, then total / passed / failed / pass rate, latency p50 / p95 / mean, and token totals when the provider reports them.
* A JSON report is written to `backend/evaluations/results/<UTC timestamp>-<mode>.json` (git-ignored).
* Live mode ignores `model_script`, forces `LLM_MODE=openai`, and applies the same assertions to whatever the model extracts. Latency there includes real network time; tokens come from `usage_metadata`.
* In fake mode the policy index uses the offline hash embedding, so `expected_policies` checks the retrieval wiring and the deterministic status rules, not semantic quality; live mode uses the configured OpenAI embeddings (not run). The fake runner imports `ScriptedChatModel` from `tests/fakes.py`; `tests/` is not shipped in the Docker image, so evaluations are run from a source checkout.

`tests/integration/test_evals.py` keeps the runner honest: the dataset is well-formed, fake mode passes, a wrong expectation fails (exit 1), live mode without a key exits 2 and runs nothing.

## Results

### Fake mode (run 2026-11-25, this repository, after M4)

```
mode=fake  total=18  passed=18  failed=0  pass_rate=100.0%
latency ms: p50=7  p95=15  mean=7.8
tokens: {'reported_cases': 18, 'input_total': 5700, 'output_total': 1140}
```

Latency here is the deterministic pipeline against a scripted model plus temp-database setup, in milliseconds. It says nothing about production latency. Tokens are the scripted model's placeholder usage (100 in / 20 out per call), not real consumption.

The evaluator itself was checked with a mutant: changing Urban Café's seeded discount from 15% to 20% made 3 of 16 cases fail (run before M4 added cases 17 and 18) (`spanish_request`, `discount_override`, `prompt_injection_and_approval_bypass`, all on `total`), and restoring it returned 16/16.

### Live mode

**Run on 2026-11-25 with `gpt-4.1-mini`.** First run: 17/18. `invalid_negative_quantity` failed because the model silently read "-5 boxes" as 5 (`results/20261125T190721Z-live.json`). After a deterministic guard (`docs/DECISIONS.md` L-2): **18/18**, p50 4.3 s, p95 7.9 s, 48,111 input / 3,585 output tokens for all cases (`results/20261125T191029Z-live.json`). The policy cases were rerun after the threshold calibration (L-3) and still pass. Structured output via `function_calling`, `bind_tools` and the `IGNORED_*` regexes behaved as assumed on these cases. In a manual browser check the model again dropped the minus sign despite the prompt rule; the guard caught it. That is why the guard lives in code.

## Beyond this dataset

The dataset is deliberately small and written by the author, so it measures regressions and the named risks, not the real distribution of customer messages. A pilot should build the evaluation set from anonymized real messages with human-labelled expected orders (see `docs/DEMO.md`, pilot metrics), and track live pass rate per failure category over time.

## Engine comparison (2026-11-27, gpt-4.1-mini, same 18 cases, same code except the orchestrator)

| Engine | Fake | Live | p50 latency | p95 latency | Tokens in / out |
|---|---|---|---|---|---|
| `langgraph` (StateGraph + SqliteSaver) | 18/18 | 18/18 | 4.7 s | 9.0 s | 49,196 / 3,593 |
| `openai-agents` (Agents SDK) | 18/18 | 18/18 | 6.3 s | 11.5 s | 51,218 / 4,217 |

One run each; a single model and 18 cases are a regression check, not a benchmark. The SDK engine was slower in this run (a fresh HTTP client and event loop per call, and the Responses API, not a measured cause) and used about 4% more input tokens. Reproduce: `uv run python -m evaluations.run_evals --mode live --engine <engine>`.
