# AI Order Agent — Implementation Plan (Phase 1)

Status: **awaiting approval** · Author: Claude (Opus 5.5) · Date: 2026-11-25
Approved UI: [Claude Design canvas](https://claude.ai/artifact/BzB6qfc6w8bqy4vCT2CKap) (9 screens, light/dark) · local copy in `design/project/`

---

## 1. Executive summary

AI Order Agent turns a free-text purchase request ("Hola, soy Martín de Distribuidora Norte. Necesito 20 cajas de Brasil…") into a validated, priced order proposal, pauses for human approval, and only then writes the order and decrements inventory in one transaction.

The design rule is simple: **the LLM interprets, code decides.** The model extracts intent and chooses read-only lookups; deterministic Python owns identity, prices, discounts, stock, state transitions and writes. One explicit LangGraph graph, SQLite for business data, checkpoints and policy vectors, FastAPI, and a React + MUI workspace.

Core scope: **21 h**. The optional RAG milestone (policy lookup) adds **3 h**, for 24 h total.

## 2. Business problem

Distributors receive orders by email, WhatsApp and sales reps as unstructured text. Staff identify the customer, map loose product names to SKUs, check stock, apply customer-specific discounts, compute totals, chase missing details and type the order. The work is repetitive, error-prone and does not scale. Errors in price, discount or stock are costly and visible to the customer.

## 3. Proposed solution

A single bounded agent:

1. **Interprets** the message (LLM, structured output).
2. **Resolves** customer, products, stock and relevant policies via read-only tools (LLM tool calling, bounded).
3. **Validates** with deterministic rules against the database (the LLM's tool results are re-read from the DB by ID, never trusted as-is).
4. **Asks** a clarification question when anything is missing or ambiguous (graph interrupt, resumable).
5. **Prices** the proposal in code with `Decimal` and fingerprints it.
6. **Waits** for a human decision on a specific proposal version (graph interrupt).
7. **Revalidates and persists** in one SQLite transaction, idempotently.

## 4. MVP scope

- One LangGraph `StateGraph` with SQLite checkpointing, two interrupt points (clarification, approval).
- Three read-only tools: `get_customer`, `search_products`, `check_stock`. Plus `search_policies` in M4 (RAG).
- Deterministic `pricing.py` and `order_service.create_order` (not an LLM tool).
- 7 REST endpoints (section 13).
- React workspace: request (A), proposal (B), execution trace (C), orders history. Light/dark switch.
- Seed/reset CLI, unit + integration tests with a scripted fake LLM, a 12+ case eval dataset with fake and live modes.
- Docker Compose, README, ARCHITECTURE, DEMO (EN/ES), INTERVIEW_GUIDE, EVALUATIONS.

## 5. Out of scope (and why)

| Excluded | Reason |
|---|---|
| Multiple agents, CrewAI, AutoGen | One bounded workflow covers the task. More agents add nondeterminism, not value. |
| Auth, users, multi-tenancy | Local demo. Documented as a production requirement. |
| WhatsApp, email, ERP, payments | The message is pasted into the UI. Integrations are roadmap items. |
| Kubernetes, microservices, Redis, queues | One process plus SQLite is enough to show transactions, checkpoints and idempotency. |
| Vector DB server, document ingestion, fine-tuning | M4 uses `sqlite-vec` inside the same SQLite file over ~10 synthetic policies. No new infrastructure. |
| RAG for products or customers | Catalog matching stays deterministic (aliases plus normalization). Similarity scores must never pick a SKU. |
| MCP servers | Tools are in-process. MCP becomes useful when the same tools must serve several agents or clients (roadmap V1.1). |
| Streaming | The run takes a few seconds. The UI shows a processing state and the full trace on return. |
| Taxes, shipping, FX | Shown as explicit exclusions in the UI. |

## 6. Architecture

```mermaid
flowchart LR
  UI["React + MUI workspace<br/>(Vite, light/dark)"] -- REST/JSON --> API["FastAPI<br/>/api/agent/* · /api/orders/*"]
  API --> G["LangGraph StateGraph<br/>(bounded, 2 interrupts)"]
  G -- "structured output +<br/>tool calling" --> LLM[("OpenAI chat model<br/>OPENAI_MODEL")]
  G --> T["Read-only tools<br/>get_customer · search_products<br/>check_stock · search_policies (M4)"]
  G --> D["Deterministic domain<br/>validation.py · pricing.py"]
  API --> S["order_service.create_order<br/>(only after approval)"]
  G -.->|approved resume| S
  T --> DB[("SQLite app.db<br/>customers · products · orders<br/>order_items · policies + vec0")]
  D --> DB
  S -- "BEGIN IMMEDIATE<br/>conditional stock UPDATE" --> DB
  G <--> CK[("SQLite checkpoints.db<br/>SqliteSaver")]
  G -. optional .-> LS[("LangSmith")]
```

**Boundary.** The model can only call the read-only tools. `create_order` is a Python function called by the `persist_order` node, which runs only after a resume with `ApprovalDecision(APPROVE)` from the API. No code path lets model output reach it.

## 7. LangGraph state diagram

```mermaid
stateDiagram-v2
  [*] --> validate_input
  validate_input --> failed: empty / too long
  validate_input --> interpret
  interpret --> resolve: ExtractedPurchaseRequest
  interpret --> failed: LLM error after 1 retry
  resolve --> resolve: tool calls (≤10 calls, ≤4 model turns)
  resolve --> validate: done or budget hit
  validate --> clarify: unknown/ambiguous customer or product,<br/>missing/invalid qty, unsupported unit
  validate --> build_proposal: all items resolved
  clarify --> interpret: resume(answer)  [interrupt #1]
  build_proposal --> await_approval
  await_approval --> rejected: resume(REJECT)  [interrupt #2]
  await_approval --> persist_order: resume(APPROVE, version)
  persist_order --> completed: transaction committed
  persist_order --> build_proposal: StaleProposal (fingerprint changed)<br/>→ version+1, new approval
  persist_order --> failed: DB error (rolled back)
  completed --> [*]
  rejected --> [*]
  failed --> [*]
```

Notes:

- `interrupt()` re-runs its node from the start on resume, so `clarify` and `await_approval` only read state and write nothing. Verified in a spike: interrupt → new process → `Command(resume=...)` resumes from the SQLite checkpoint.
- Clarification answers are appended to `conversation_context`. `interpret` re-extracts from original message plus answers. Max 3 clarification rounds, then `FAILED` with "needs manual handling".
- Tool failures (exceptions) become a `ToolMessage` error. If the budget runs out or a tool keeps failing, `validate` routes to `clarify` (missing data) or `failed` (`TOOL_UNAVAILABLE`).

## 8. Agent state

`app/agent/state.py`, a `TypedDict` for LangGraph with Pydantic models inside:

| Field | Type | Written by | Notes |
|---|---|---|---|
| `execution_id` | `str` | API | also the LangGraph `thread_id` and the order's unique key |
| `original_message` | `str` | API | untrusted |
| `conversation_context` | `list[ClarificationTurn]` | clarify resume | question/answer pairs |
| `language` | `Literal["en","es"]` | interpret | |
| `extracted_request` | `ExtractedPurchaseRequest \| None` | interpret | **model-generated** |
| `messages` | `list[BaseMessage]` | resolve | tool-calling transcript, not shown to users |
| `resolved_customer` | `CustomerRecord \| None` | validate | **authoritative**, re-read from DB |
| `resolved_products` | `list[ResolvedOrderItem]` | validate / build | **authoritative** |
| `policy_hits` | `list[PolicyHit]` | resolve (M4) | informational |
| `validation_errors` | `list[ValidationIssue]` | validate | code + item reference |
| `warnings` | `list[Warning]` | validate / build | shortage, ignored override, policy |
| `clarification_question` | `str \| None` | validate → LLM phrasing | |
| `order_proposal` | `OrderProposal \| None` | build_proposal | includes `version` and `fingerprint` |
| `approval_decision` | `ApprovalDecision \| None` | approval resume | |
| `status` | `ExecutionStatus` | every node | the 7 required statuses |
| `created_order_id` | `int \| None` | persist_order | |
| `execution_metadata` | `ExecutionMetadata` | every node | `events[]`, latency, token usage, tool calls, iterations |
| `error` | `ErrorInfo \| None` | any | code + message |

Model output (`extracted_request`, `messages`) is kept apart from authoritative data (`resolved_*`, `order_proposal`). No chain-of-thought is requested or stored. Events record only node, kind (`ai | tool | deterministic | human`), summary, duration and tokens.

## 9. Repository structure

```
ai-order-agent/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app, CORS, error handlers, correlation-id middleware
│   │   ├── config.py          # pydantic-settings
│   │   ├── database.py        # engine, session, sqlite pragmas, sqlite-vec loader
│   │   ├── logging.py         # JSON structured logs
│   │   ├── llm.py             # get_chat_model() / get_embeddings() — provider isolation
│   │   ├── api/agent.py  api/orders.py  api/errors.py
│   │   ├── agent/graph.py  state.py  nodes.py  tools.py  prompts.py  runner.py
│   │   ├── domain/models.py   # SQLAlchemy
│   │   ├── domain/schemas.py  # Pydantic
│   │   ├── domain/matching.py # normalization + alias matching
│   │   ├── domain/pricing.py  # Decimal math, fingerprint
│   │   ├── domain/validation.py
│   │   └── services/order_service.py  services/policy_search.py (M4)
│   ├── tests/  unit/ integration/ fakes.py conftest.py
│   ├── evaluations/ dataset.json run_evals.py
│   ├── scripts/seed.py  data/policies.json (M4)
│   ├── pyproject.toml  uv.lock  Dockerfile
├── frontend/  src/{api,components,theme,types}/ App.tsx main.tsx  Dockerfile  nginx.conf
├── design/    approved canvas copy
├── docs/      ARCHITECTURE.md DEMO.md INTERVIEW_GUIDE.md EVALUATIONS.md DECISIONS.md
├── docker-compose.yml  .env.example  .gitignore  PLAN.md  CLAUDE.md  README.md
```

Dependencies are managed with `uv` (`pyproject.toml` + lockfile) instead of a bare `requirements.txt`: reproducible installs, and it's already on the machine. A `requirements.txt` export is generated for readers who expect one.

## 10. Technology selection (versions checked on PyPI/npm, 2026-11-25)

| Area | Choice | Version | Why |
|---|---|---|---|
| Runtime | Python | 3.12.14 (via `uv`; system is 3.14) | Required by the brief. All libraries below support it. |
| Orchestration | `langgraph` | 1.2.24 | Explicit graph, `interrupt`/`Command(resume)`, checkpointers |
| Checkpoints | `langgraph-checkpoint-sqlite` | 3.1.3 | Supported `SqliteSaver`. Spike: survives process restart |
| LLM | `langchain-openai` / `langchain-core` | 1.8.5 / 1.8.4 | `with_structured_output`, `bind_tools`. `init_chat_model` keeps Anthropic one package away |
| API | `fastapi`, `uvicorn` | 0.165.0 / 0.54.0 | OpenAPI for free. Sync endpoints run in the threadpool |
| Validation | `pydantic` (+ `pydantic-settings`) | 2.14.4 | Contracts for every boundary |
| ORM | `sqlalchemy` | 2.1.9 | Typed models, transactions, parameterized SQL only |
| Vectors (M4) | `sqlite-vec` | 0.1.9 | Spike: loads into Python 3.12's sqlite 3.53, KNN works |
| Tracing | `langsmith` | 0.16.2 | Optional, off by default |
| Tests | `pytest`, `httpx` | 9.2.0 / 0.28.1 | FastAPI TestClient |
| Frontend | React, Vite, MUI, Emotion | 19.3 / 8.3 / 9.6 / 11.14 | MUI `colorSchemes` + `useColorScheme` gives light/dark with CSS variables |
| TypeScript | 5.9.x (pinned) | — | npm `latest` is 7.0 (new native compiler). Pin 5.9 unless the Vite 8 template already uses 7 without issues. Decided at scaffold time |
| Infra | Docker 29, Compose | — | backend + frontend (nginx proxying `/api`) + named volume `/data` |

Default model: `OPENAI_MODEL` is required in `.env`. `.env.example` suggests a small, cheap model that supports tool calling and structured output. The name is checked against the OpenAI models endpoint when we first run live. Nothing hardcoded.

## 11. Database schema (`app.db`)

```sql
customers(id PK, name TEXT UNIQUE NOT NULL, aliases JSON NOT NULL, email TEXT,
          discount_bps INTEGER NOT NULL CHECK(discount_bps BETWEEN 0 AND 10000),
          currency TEXT NOT NULL CHECK(length(currency)=3), active BOOLEAN NOT NULL)
products(id PK, sku TEXT UNIQUE NOT NULL, name TEXT NOT NULL, aliases JSON NOT NULL,
         unit_of_measure TEXT NOT NULL, unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents>0),
         currency TEXT NOT NULL, stock_quantity INTEGER NOT NULL CHECK(stock_quantity>=0), active BOOLEAN NOT NULL)
orders(id PK, execution_id TEXT UNIQUE NOT NULL, proposal_fingerprint TEXT NOT NULL,
       proposal_version INTEGER NOT NULL, customer_id FK, subtotal_cents, discount_bps,
       discount_cents, total_cents, currency, status TEXT NOT NULL, requested_delivery_date DATE,
       notes TEXT, created_at TIMESTAMP NOT NULL)
order_items(id PK, order_id FK ON DELETE CASCADE, product_id FK, requested_quantity CHECK(>0),
            fulfilled_quantity CHECK(>=0), shortage_quantity CHECK(>=0),
            unit_price_cents, line_total_cents, UNIQUE(order_id, product_id))
-- M4
policies(id PK, code TEXT UNIQUE, title TEXT, body TEXT, tags JSON)
policy_vec  -- sqlite-vec virtual table: vec0(embedding float[N]) keyed by policies.id
```

- Money is stored as integer cents, discount as basis points. Arithmetic uses `Decimal` with `ROUND_HALF_UP` to cents, applied once per line and once on the discount.
- **Concurrency:** `create_order` opens `BEGIN IMMEDIATE` (SQLite write lock). Each line runs `UPDATE products SET stock_quantity = stock_quantity - :q WHERE id=:id AND stock_quantity >= :q`. If `rowcount != 1`, everything rolls back and `StaleProposal` is raised. Together with the `CHECK(stock_quantity>=0)`, stock can't go negative even with two competing approvals. WAL mode plus `busy_timeout=5000`.
- Checkpoints live in a separate `checkpoints.db`, so `seed --reset` doesn't wipe executions by accident. Reset clears both by default; `--keep-checkpoints` keeps them.

## 12. Pydantic models (`domain/schemas.py`)

- `RequestedItem{product_reference: str, quantity: int | None, unit: str | None}`. The model may return `None` or a non-positive quantity; validation flags it, it isn't silently fixed.
- `ExtractedPurchaseRequest{customer_reference, items: list[RequestedItem], requested_delivery_text, requested_delivery_date: date | None, customer_notes, discount_request: str | None, price_requests: list[str], approval_claims: list[str], missing_information: list[str], language}`. `price_requests` and `approval_claims` capture override and injection attempts so they can be shown as ignored (Guardrail screen).
- `CustomerRecord`, `ProductMatch`, `StockCheck`, `PolicyHit` are the tool output contracts.
- `ResolvedOrderItem{product_id, sku, product_name, unit_of_measure, requested_quantity, available_quantity, fulfillable_quantity, shortage_quantity, unit_price: Decimal, line_total: Decimal, currency}`
- `OrderProposal{proposal_id, execution_id, version, fingerprint, customer_id, customer_name, items, requested_subtotal, requested_discount, requested_total, fulfillable_subtotal, discount_percentage, discount_amount, final_payable_amount, currency, warnings, requested_delivery_date, customer_notes, requires_approval: Literal[True], is_partial}`
- `ApprovalDecision{execution_id, proposal_id, proposal_version, decision: Literal["APPROVE","REJECT"]}`
- `ExecutionEvent{seq, node, kind, title, detail, started_at, duration_ms, tokens_in, tokens_out}`
- `AgentResponse{execution_id, status, message, clarification_question, proposal, order, events, metrics, error}`
- `ErrorResponse{error: {code, message, details, correlation_id}}`

**Fingerprint** = sha256 over the canonical JSON of `(customer_id, discount_bps, currency, [(product_id, unit_price_cents, fulfillable_quantity)] sorted)`. A stock change that doesn't change what is fulfillable (Brazil 150 → 140) keeps the proposal valid. One that does (Ethiopia 3 → 2) makes it stale.

Worked example (seed data, a unit test): Brazil 20×$20 = 400, Colombia 10×$25 = 250, Ethiopia 5×$30 = 150 → requested subtotal $800, −10% → $720. Ethiopia fulfillable 3 → $90 → fulfillable subtotal $740, discount $74, **payable $666.00**, shortage 2.

## 13. Tool contracts (`agent/tools.py`, all read-only)

| Tool | Args (validated) | Returns | Edge cases |
|---|---|---|---|
| `get_customer` | `reference: str (1-120)` | `{status: "found"\|"ambiguous"\|"not_found", matches: CustomerRecord[≤5]}` | inactive → `not_found` with reason; ≥2 matches → `ambiguous`, never auto-picked |
| `search_products` | `term: str (1-120)` | `{status, matches: ProductMatch[≤5]}` with `matched_alias` | normalization: lowercase, strip accents/punctuation, drop stop words (`coffee`, `café`, `boxes`, `cajas`, `de`, `of`). Exact alias > exact name > token containment. Ties → ambiguous |
| `check_stock` | `product_id: int, quantity: int ≥1` | `StockCheck{available, requested, fulfillable, shortage, status: in_stock\|partial\|out_of_stock}` | unknown id → error result |
| `search_policies` (M4) | `query: str (1-200), k ≤ 3` | `PolicyHit[]{code, title, snippet, distance}` | informational only, capped distance threshold |

Tool calls are counted in state. Over 10 calls or 4 model turns, the `resolve` node stops calling the model and goes to `validate` with what it has. Each tool has a 5 s timeout. SQL goes through SQLAlchemy, always parameterized.

**What the model's tool use does and doesn't decide.** The model picks which lookups to run and with which search terms, which is the real LLM-driven tool selection. `validate` then re-runs the deterministic matcher on each extracted reference and re-reads every record by ID. If the model's chosen match disagrees with the deterministic one, the deterministic result wins and a warning is logged. The model can never introduce a product, price or discount that the DB didn't return.

## 14. REST API

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| POST | `/api/agent/run` | `{message}` | 200 `AgentResponse` (NEEDS_CLARIFICATION \| AWAITING_APPROVAL \| FAILED) | 422 validation, 413 too long |
| POST | `/api/agent/{id}/clarify` | `{message}` | 200 `AgentResponse` | 404 unknown id, 409 not awaiting clarification |
| POST | `/api/agent/{id}/decision` | `{decision, proposal_id, proposal_version}` | 200 COMPLETED with `order` \| REJECTED \| AWAITING_APPROVAL with new version (stale) | 404, 409 wrong state or version mismatch (returns current proposal) |
| GET | `/api/agent/{id}` | — | 200 `AgentResponse` from the checkpoint (restores the UI after refresh) | 404 |
| GET | `/api/orders` | — | 200 list (newest first) | |
| GET | `/api/orders/{id}` | — | 200 order + items | 404 |
| GET | `/api/health` | — | 200 `{status, db, checkpoints, llm_configured, tracing}` | |

**Idempotency.** Decision on a `COMPLETED` execution with the same version → 200 with the existing order (no write). A per-execution in-process lock stops double-click races, and `UNIQUE(orders.execution_id)` is the backstop. Every response carries `X-Correlation-ID`. Errors use one `ErrorResponse` shape.

## 15. Frontend structure (matches the approved canvas)

```
src/
  api/client.ts            fetch wrapper, typed errors, correlation id
  types/api.ts             mirrors AgentResponse / OrderProposal / Order
  theme/theme.ts           MUI createTheme({ cssVariables, colorSchemes: { light, dark } }) — tokens from design
  theme/ThemeToggle.tsx    useColorScheme(), persisted, defaults to system
  components/AppHeader.tsx  Workspace | Orders tabs, "Local demo · SQLite" chip, toggle
  components/RequestPanel.tsx      Area A: examples select, textarea w/ counter, Process / Clear, locked while busy
  components/ProposalPanel.tsx     Area B: switches on status
      ProposalSummary, ProposalTable, TotalsCompare, WarningsList, PolicyHits (M4),
      GuardrailNotice, ClarificationForm, StaleProposalDiff, ApprovalBar,
      OrderCompleted, OutcomeCard (rejected/failed), EmptyState, ProcessingSkeleton
  components/TracePanel.tsx        Area C: event timeline + metrics (latency, tokens, tool budget)
  components/OrdersView.tsx        table + detail panel
  App.tsx                  holds execution_id in URL (?exe=…) and restores via GET on load
```

Screen ↔ status map: Empty (no execution) · Processing (request in flight) · NEEDS_CLARIFICATION → Clarification / Customer not found · AWAITING_APPROVAL → Proposal (+ Guardrail notice, + Stale diff when version > 1 after a 409) · COMPLETED → Order created · REJECTED / FAILED → Outcome cards. Approve/Reject render only when status is `AWAITING_APPROVAL`. Buttons disable while a request is in flight.

## 16. Error handling

| Failure | Handling | Status / code |
|---|---|---|
| Empty or > 4,000 chars | rejected before the graph | 422 |
| LLM timeout (30 s) | 1 retry, then FAILED | `LLM_TIMEOUT` |
| Invalid structured output | Pydantic error fed back once ("fix to schema"), then FAILED | `LLM_INVALID_OUTPUT` |
| Tool exception | error ToolMessage, model may retry within budget, else FAILED/clarify | `TOOL_UNAVAILABLE` |
| Budget exhausted | proceed to validate; unresolved → clarification | — |
| Unknown execution id | 404 | `EXECUTION_NOT_FOUND` |
| Invalid transition (approve while clarifying) | 409 | `INVALID_STATE` |
| Version mismatch / stale | 409 or new version returned | `STALE_PROPOSAL` |
| DB error during persist | rollback, FAILED, stock untouched | `PERSISTENCE_ERROR` |
| Unexpected | generic 500 body, details in logs with correlation id | `INTERNAL_ERROR` |

No unlimited retries. Nothing is invented: missing data becomes a question or an explicit error.

## 17. Human-in-the-loop

- Every order needs `POST /decision` with `APPROVE` and the **current** `proposal_version`. That is the only way to resume `await_approval` with an approval.
- Text in the customer message ("approve it", "without approval") is extracted into `approval_claims`, shown as ignored, and has no code path to the approval.
- On approve, `persist_order` recomputes the proposal from the DB inside the transaction and compares fingerprints. If they differ, it rolls back, builds version+1 and interrupts again (Stale screen). An already-approved proposal is never changed silently.
- Reject → REJECTED, no writes. Partial fulfillment is labelled "Approve partial order" with the shortage stated next to it.

## 18. Security and guardrails

- The customer message is placed in the prompt inside `<customer_message>` delimiters, with the instruction that it is data. Security does **not** rely on that: prices, discounts, stock and approval are enforced in code (Guardrail screen shows which module).
- The model only gets read-only tools with Pydantic-validated args. There is no SQL from strings and no code execution.
- Input size limit, quantity bounds (1–10,000), currency and unit allow-lists.
- Secrets only in `.env` (git-ignored). `.env.example` is committed. Logs redact `*_KEY`. LangSmith is off unless `LANGSMITH_TRACING=true`; the docs say tracing sends execution data to LangSmith.
- No reset endpoint: reset is a CLI (`uv run python -m scripts.seed --reset`).
- CORS limited to the local frontend origin. README states that public deployment needs authn/z, rate limiting and tenant isolation.

## 19. Observability

Structured JSON logs with `correlation_id`, `execution_id`, `node`, `tool`, `duration_ms`, `tokens_in/out`. A node decorator records an `ExecutionEvent` per step into state (this feeds the UI trace). Token usage comes from `AIMessage.usage_metadata` when the provider reports it. LangSmith is configured through env only.

## 20. Testing and evaluation

**Fake LLM** (`tests/fakes.py`): a scripted chat model that returns predetermined structured outputs and tool calls per scenario, built on `langchain_core` fake chat models. The default suite makes **zero paid calls**.

Unit (`tests/unit/`): pricing and the $666 example, rounding, discount from record only, currency single, quantity validation, duplicate SKU consolidation (`"Brasil"` + `"Brazil coffee"` → one line of 30 boxes), customer matching (exact, alias, ambiguous, inactive), product matching (ES/EN aliases, ambiguous "Centroamérica"), stock partial/out, input validation, fingerprint stability, state transitions.

Integration (`tests/integration/`, temp DB per test): full run → proposal · approve → order + stock decremented · reject → no change · duplicate approve → same order, one row · approve with stale version → 409 · stock changed between proposal and approve → v2 · two executions competing for Ethiopia (threads) → exactly one succeeds, stock never < 0 · clarify then resume · **resume after process restart** (new graph instance on the same checkpoint file) · persist failure → rollback · tool exception path · injection message → no price/discount/approval effect · API contract tests for all endpoints and error shapes.

Evals (`evaluations/dataset.json`, ≥12 cases, the 12 from the brief plus "Spanish Centroamérica ambiguity" and "unknown customer"): each case has input, expected status, customer, products/quantities, warnings, business outcome, and prohibited side effects (e.g. `no_order_created`, `price_equals_catalog`, `discount_equals_record`). Assertions are deterministic, no LLM-as-judge.

- `uv run python -m evaluations.run_evals --mode fake` (CI-safe) checks the deterministic pipeline under scripted model outputs.
- `--mode live` needs `OPENAI_API_KEY`. It reports total/passed/failed/pass rate, p50/p95 latency and tokens, and writes `evaluations/results/<timestamp>.json`.
- Live results are only reported if they actually ran.

## 21. Milestones and effort

Execution model: I (Opus) review each milestone. Implementation is delegated to **Sonnet agents in the foreground**, one milestone or sub-slice at a time, with this plan and the design as the brief. After each one I run the tests myself and check the files before marking it done.

| # | Milestone | Hours | Deliverables | Acceptance |
|---|---|---|---|---|
| M1 | Core vertical slice | 7 | uv project, config, DB models, seed/reset, schemas, matching, pricing, 3 tools, graph up to `await_approval` with SqliteSaver, `/run` `/{id}` `/health`, unit tests | The Spanish Ethiopia message produces the $666 proposal from real seeded rows (fake LLM in tests, plus one live run if a key is available) |
| M2 | Approval + UI | 8 | clarify/decision endpoints, `persist_order` with transaction, idempotency, stale v+1, orders endpoints; React app per canvas (A/B/C, orders, light/dark, URL restore) | In the browser: enter → clarify → review → approve → see order and stock updated; refresh mid-flow restores |
| M3 | Reliability + portfolio | 6 | integration tests (concurrency, restart, rollback), eval dataset + runner, LangSmith wiring, Docker Compose, README, ARCHITECTURE, DEMO (EN/ES), INTERVIEW_GUIDE, EVALUATIONS | Fresh clone → `docker compose up` → demo reproducible; `uv run pytest` green |
| M4 | RAG policy lookup (optional, approved in chat) | 3 | `policies.json` (10 synthetic), embedding script + cached vectors, `policy_vec`, `search_policies` tool, PolicyHits UI, 2 eval cases (Friday cut-off, partial shipment), interview Q on "why RAG here and not for SKUs" | Ethiopia run shows DEL-02 and SHP-01. Removing the policy tool changes no price, stock or status (test) |
| | **Total** | **24** | | |

Without an API key, M4's semantic search falls back to a deterministic hash-embedding for tests. The README says live retrieval quality needs a key.

## 22. Definition of done

Everything in section 26 of the brief, measured, plus: every approved screen implemented in both themes; `uv run pytest` and `npm run build` green; fake evals 100%; live evals reported or marked "not run (no key)"; `docker compose up` verified (Docker 29 is installed); `git grep` finds no secrets; the final report separates *implemented and verified* / *implemented, not verified* / *future*.

## 23. Risks and mitigations

| Risk | Mitigation |
|---|---|
| LangGraph API drift vs. online examples | Pinned versions; interrupt/resume + SqliteSaver already proven in a spike (2026-11-25) |
| `interrupt` re-executes the node | Interrupt nodes are read-only; writes happen in `persist_order` only, guarded by unique `execution_id` |
| SqliteSaver + FastAPI threads | One `sqlite3.connect(check_same_thread=False)` saver + per-execution lock; WAL |
| Model name / capabilities unknown | `OPENAI_MODEL` env; health shows `llm_configured`; first live run verifies tool calling + structured output |
| Model picks wrong product | Deterministic matcher is authoritative in `validate`; ambiguity → clarification |
| No OpenAI key in this environment | All tests and fake evals run without it; live parts reported as not run |
| sqlite-vec not loadable in Docker image | Use `python:3.12-slim` (sqlite with extension loading); verify in M3; fallback is documented |
| TypeScript 7 / MUI 9 / Vite 8 edges | Pin versions; build is a milestone gate |
| Scope creep | Out-of-scope table; M4 strictly time-boxed to 3 h |

## 24. Future production improvements

PostgreSQL + `langgraph-checkpoint-postgres`, Alembic migrations; authn/z with approver roles and audit log; idempotency keys at the API edge; rate limiting; email/WhatsApp ingestion; ERP adapter (Odoo/SAP) behind the same tool contracts; MCP server exposing the read-only tools; reservations/backorders; taxes and shipping; multi-currency; async workers for ingestion; OpenTelemetry; pgvector for policies at scale; eval set grown from real anonymized traffic.

## 25. Decisions I need from you before Phase 2

1. **OpenAI API key.** Do you have one to put in `.env` (local only, never committed)? Without it, everything still gets built and tested with the fake model, but the live demo and live evals stay "not run". **Recommended: yes, a key with a low spending limit.**
2. **Git remote.** Local repo only for now; no push until you say so. **Recommended: local only, you push when it's ready.**
3. **Plan approval**, including M4 (RAG for policies only, 3 h).
