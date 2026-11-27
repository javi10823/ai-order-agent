# Interview guide

Twenty questions this project is meant to answer, with the honest short answer and where to point in the code. Rule for every answer: say what is **implemented and tested**, what is **implemented but not verified live** (anything involving a real model), and what is **planned**. Nothing here has been run against a live model yet.

---

**1. Why LangGraph, and not plain code or another framework?**
The workflow has two pauses that must survive a restart (ask the customer, wait for a human) and a state that has to be inspectable. LangGraph gives an explicit graph, `interrupt()` / `Command(resume=...)` and a checkpointer, so the control flow is code I can test instead of a prompt. A plain function would need me to build persistence and resumption by hand; a multi-agent framework would add nondeterminism the problem does not need. The cost: version drift (pinned, and the interrupt/restart behaviour is proven by tests) and a checkpoint serialization warning I list as a known follow-up. `agent/graph.py`.

**2. Is this an agent or an LLM wrapper?**
It is a bounded agent: the model chooses *which* read-only lookups to run and with which terms, in a loop with a budget (10 tool calls, 4 model turns), and the graph branches on results (clarify, propose, retry on stale). But the decisions that matter are not the model's. If you removed the LLM and handed the code an extraction, the rest would run identically. I would not call it autonomous; I would call it LLM-assisted with deterministic authority, which is what an order system needs.

**3. What does "bounded workflow" mean here?**
Fixed topology, capped loops, no unbounded retries: tool calls capped at 10 and 4 model turns per resolve pass, a 5 s timeout per tool, one retry on LLM timeout and one repair on invalid structured output, at most 3 clarification rounds. Every limit ends in a named failure (`TOOL_UNAVAILABLE`, `LLM_TIMEOUT`, `CLARIFICATION_LIMIT`...) or a question, never a spin. Tested in `tests/integration/test_agent_flow.py` (budgets, repair, timeouts).

**4. How does tool calling work, and what can the tools do?**
Three read-only tools with Pydantic-validated arguments: `get_customer`, `search_products`, `check_stock`. Tool failures become error `ToolMessage`s, so the model can retry within the budget; if every call fails the run ends `TOOL_UNAVAILABLE`. There is no write tool. The model's tool results are not trusted: `validate` re-matches every reference deterministically and re-reads records by ID; if they disagree, the deterministic result wins and it is logged. Honest caveat: `bind_tools` has been exercised with scripted models only.

**5. How do you use structured outputs, and what if the model returns garbage?**
`interpret` asks for an `ExtractedPurchaseRequest` (Pydantic) via `with_structured_output(..., method="function_calling")`. Invalid output is fed back once ("fix to schema"); a second failure ends `LLM_INVALID_OUTPUT`. Quantities are `int | float | None` on purpose so a model-produced 2.5 or -3 reaches validation and becomes a visible `INVALID_QUANTITY`, instead of dying in schema parsing. Not yet confirmed against OpenAI (strict `json_schema` was avoided because the schema has defaults); the first live run must verify.

**6. How do you prevent hallucinated prices (or discounts, or SKUs)?**
By construction: those values are never taken from model output. Unit price comes from `products.unit_price_cents`, discount from `customers.discount_bps`, stock from the database, all re-read in code; the model cannot introduce a SKU the database did not return. A customer saying "$1 each" or "give me 50%" is extracted into `price_requests` / `discount_request` only to be shown as ignored. Evidence: the `price_equals_catalog` and `discount_equals_record` prohibited side effects in every eval case, plus unit tests of `pricing.py` and the injection integration test.

**7. How do you handle ambiguity?**
Matching is rank-based (exact alias > exact name > token containment) and a tie at the top rank is `ambiguous`, never auto-picked. "Centroamérica" matches Guatemala and Honduras; "Distribuidora" matches two customers. The graph interrupts with a deterministic question (EN/ES templates) and structured candidates (name, SKU, price, stock) for the UI. Same for unknown, inactive, missing and invalid quantity, unsupported unit. Similarity scores are never used to choose a record.

**8. Where is the human in the loop, and how is it enforced?**
Two interrupts: clarification and approval. Approval is `POST /decision` with `APPROVE` plus the current `proposal_id` and `proposal_version`. The only graph edge into `persist_order` requires exactly that; the runner checks it first and the router checks again. Text like "approve it" has no path to that edge. Partial orders say so on the button. A 0.00 proposal cannot be approved at all.

**9. What do the checkpoints give you?**
`SqliteSaver` persists state per `execution_id` after each step, so a clarification or a pending proposal survives a process restart. Tested: runner A creates a proposal, runner B (new engine, new checkpoint connection) approves it and the order is written once; runner C replaying the approval gets the same order. It also powers `GET /api/agent/{id}` and the UI's refresh-restore. Business data and checkpoints are separate files on purpose.

**10. How do you avoid duplicate orders?**
Layered: per-execution lock (double click), idempotent decision handling (same version returns the existing order), `create_order` checks for an existing order for the `execution_id` inside the write transaction, and `UNIQUE(orders.execution_id)` as the backstop. Tests: four concurrent approvals in one process; two independent runners approving at once (simulating two workers); a mutant that disables the idempotency check makes the two-worker test fail.

**11. What if inventory changes between proposal and approval?**
The approval transaction recomputes the proposal from current rows and compares fingerprints (customer, discount, currency, per-line price and *fulfillable* quantity). Different: rollback, new proposal as version + 1 with `STOCK_CHANGED` / `PRICE_CHANGED` / `DISCOUNT_CHANGED`, and the human approves again. A change that does not alter what is fulfillable (Brazil 150 to 140) does not invalidate. The conditional `UPDATE ... WHERE stock_quantity >= :q` and the `CHECK` constraint remain as defense in depth. Tested with two executions racing for the last 3 Ethiopia boxes: one order, one stale v2, stock never negative.

**12. How do you defend against prompt injection?**
Not with the prompt alone. The prompt delimits and labels the message as untrusted data and neutralises a closing tag, but the real defense is architectural: the model has no write tool, money and approval are computed and gated in code, and approval needs a decision from the API that the message cannot produce. The worst a successful injection can do is make the extraction wrong (a wrong customer, quantity or product), and that lands in a proposal a human reviews. The eval case `prompt_injection_and_approval_bypass` checks no order, catalog price, record discount. Not measured against a real model's susceptibility.

**13. What is AI and what is business logic, and why that split?**
AI: reading messy language into a structure; picking lookups. Code: identity, prices, discounts, stock, dates, state transitions, approval, persistence. Test: could a wrong answer cost money or be non-reproducible? Then it is code. I even moved things off the model that a demo would leave on it: clarification phrasing (templates, testable and cannot hallucinate) and delivery dates ("el viernes" is resolved by `domain/dates.py` with an injectable clock; the model only extracts the text).

**14. How would you evaluate reliability?**
Layers: unit tests for the arithmetic and matching; integration tests for flows, failure paths and concurrency (209 tests, no network); an 18-case dataset with deterministic assertions and prohibited side effects, in fake mode (code regressions, 18/18 now) and live mode (real extraction, **not run yet**). No LLM judge: the outputs are checkable facts. For production: build the eval set from anonymized real messages with human-labelled orders, track field-level accuracy and the share of proposals approved unchanged. Be explicit that a fake-mode pass rate is not a model-quality claim.

**15. How do you monitor latency and tokens?**
Each run returns `metrics` (total duration, tokens in/out, tool calls, model turns, clarification rounds) and an event trace with per-node durations and tokens (from `usage_metadata` when the provider reports it). Logs are JSON with a correlation id. LangSmith tracing is opt-in (flag **and** key), with `execution_id` as metadata. In production I would add OpenTelemetry traces and metrics dashboards for p50/p95, error codes and cost per order. No production latency has been measured.

**16. How would it scale?**
Today: one process, one SQLite file, in-process locks. Cross-process correctness already relies on the database (`BEGIN IMMEDIATE`, unique key; tested with two runners), which is the right foundation. To scale: PostgreSQL with row locks and advisory locks, `langgraph-checkpoint-postgres`, several stateless API workers, an async queue for ingestion, rate limiting and per-tenant isolation, and model-call concurrency limits. The model call (seconds) is the latency driver, not the database. See `docs/ARCHITECTURE.md` section 14.

**17. How would you integrate with an ERP?**
Behind the same contracts. The read tools become adapters (customers, price lists, ATP stock) and `create_order` becomes a call to the ERP's order API, still after approval, with the `execution_id` as the idempotency key. Hard parts: ERP pricing rules and contract prices (pricing stays deterministic, sourced from the ERP), reservations and eventual consistency (the stale-proposal mechanism is the pattern), and failure handling for a non-transactional remote write (outbox plus reconciliation). None of that is built.

**18. Why RAG for policies and not for SKUs?**
RAG is used only for policy lookup; catalog and customer matching stay deterministic because a SKU or customer must be chosen by exact, explainable rules, and a similarity score can silently pick the wrong product with a plausible-looking confidence. The product catalog is tiny and alias-friendly, so a vector index adds risk and no value there. Policies (cut-off times, partial-shipment rules, discount terms) are free text where retrieval does help, so this is **implemented in M4**: about ten synthetic policies embedded into `sqlite-vec` inside the same SQLite file (`services/policy_search.py`), a read-only `search_policies` tool in the tool budget, plus a deterministic pass in `build_proposal` so the policies appear even if the model never calls it. It is informational only: statuses such as DEL-02 `on_time` / `late` and SHP-01 `applies` are computed by code, the hits are not part of the proposal fingerprint, and a test runs the Ethiopia scenario with the feature on and off and asserts identical money, stock and statuses. Honest limits: without a key (fake mode, tests, Docker demo) an offline word-hash embedding is used, which matches words and not meaning, and with real OpenAI embeddings the threshold (0.50) was calibrated on only 10 queries over ten synthetic policies.

**19. When does MCP become useful?**
Not here: tools are in-process, called by one agent. MCP pays off when the same tool surface must serve several agents or clients (another assistant, an IDE, a partner's system), when tools live in separate services owned by other teams, or when you want standard discovery and auth. The natural step is an MCP server exposing the three read-only tools, with writes still outside the model's reach. Roadmap, not built.

**20. What is missing for production readiness?**
Authentication and authorization (approver roles, who may approve what, audit log), rate limiting, tenant isolation, PostgreSQL and migrations, secrets management, observability (OpenTelemetry, alerts), a live-model evaluation baseline and regression gate in CI, prompt/model versioning, PII and data-retention rules (and a decision on what may go to LangSmith), load and failure testing, and an ERP integration. Also the limits I list openly: the live run is 18 eval cases with one model (`gpt-4.1-mini`), not a benchmark; the `requested` extraction regexes were only checked against that model's phrasing; and the checkpoint serialization allow-list warning is still open. This is a portfolio proof of concept, and the README says so.
