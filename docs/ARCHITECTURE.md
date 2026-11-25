# Architecture

Describes what exists in the repository today. Planned work is marked as such. See also `PLAN.md` (the approved plan) and `docs/DECISIONS.md` (every deviation from it).

## 1. Principle

**The LLM interprets, code decides.** Two places use a model: `interpret` (structured extraction of the message) and `resolve` (choosing which read-only lookups to run). Everything that determines an outcome is deterministic Python: identity matching, validation, prices, discounts, stock, totals, state transitions, approval gating and the database write.

| Concern | Who decides | Where |
|---|---|---|
| What the customer wrote (customer reference, items, quantities, wishes) | LLM, structured output | `agent/nodes.py::interpret`, `domain/schemas.py::ExtractedPurchaseRequest` |
| Which lookups to run and with which terms | LLM, tool calling (bounded) | `agent/nodes.py::resolve`, `agent/tools.py` |
| Which customer / SKU a reference *is* | Code, aliases + normalization, never similarity | `domain/matching.py`, `domain/validation.py` |
| Price, discount, totals, rounding | Code | `domain/pricing.py` |
| Delivery date from "el viernes" | Code, injectable clock | `domain/dates.py` |
| Whether to ask a question, and its wording | Code (templates, EN/ES) | `domain/validation.py`, `agent/prompts.py` |
| Whether an order is created | A human, via the decision endpoint | `agent/graph.py::route_after_approval`, `api/agent.py` |
| The write itself | Code, one transaction | `services/order_service.py::create_order` |

## 2. Components

```mermaid
flowchart TB
  subgraph Browser
    UI["React workspace<br/>request · proposal · trace · orders"]
  end
  subgraph Backend["Backend process (FastAPI)"]
    API["api/*: agent, orders, health, errors"]
    RUN["AgentRunner<br/>graph + SqliteSaver + per-execution locks"]
    GRAPH["LangGraph StateGraph (9 nodes)"]
    DOM["domain: matching · validation · pricing · dates · schemas"]
    SVC["services/order_service"]
  end
  UI -->|REST| API --> RUN --> GRAPH
  GRAPH --> DOM
  GRAPH -->|"after approval only"| SVC
  GRAPH -->|"interpret / resolve"| LLM[(Chat model)]
  DOM --> APP[(app.db)]
  SVC --> APP
  GRAPH <--> CK[(checkpoints.db)]
```

`AgentRunner` is the only object the API talks to. It maps LangGraph state to the public `AgentResponse`, serialises operations per execution with a lock, and validates every decision against the current proposal *before* resuming the graph.

## 3. The graph

Nodes (`agent/nodes.py`): `validate_input`, `interpret`, `resolve`, `validate`, `clarify`, `build_proposal`, `await_approval`, `rejected`, `persist_order`. Edges and routers are in `agent/graph.py`.

```mermaid
stateDiagram-v2
  [*] --> validate_input
  validate_input --> interpret
  validate_input --> [*]: FAILED (empty / too long)
  interpret --> resolve
  interpret --> [*]: FAILED (LLM_TIMEOUT / LLM_INVALID_OUTPUT / LLM_NOT_CONFIGURED)
  resolve --> validate
  resolve --> [*]: FAILED (LLM_NOT_CONFIGURED / TOOL_UNAVAILABLE)
  validate --> clarify: validation_errors present
  validate --> build_proposal: none
  clarify --> interpret: resume(answer), max 3 rounds (then FAILED CLARIFICATION_LIMIT)
  build_proposal --> await_approval
  build_proposal --> [*]: FAILED (NOTHING_FULFILLABLE)
  await_approval --> rejected: REJECT
  await_approval --> persist_order: APPROVE for the current id + version
  persist_order --> build_proposal: StaleProposal, version + 1
  persist_order --> [*]: COMPLETED / FAILED (PERSISTENCE_ERROR)
  rejected --> [*]
```

Key properties:

* **Two interrupts**, `clarify` and `await_approval`. `interrupt()` re-runs its node from the top on resume, so both nodes only read state and write nothing; their trace event is recorded after the resume.
* **The only edge into `persist_order`** is `route_after_approval` with an `APPROVE` whose `proposal_id` and `proposal_version` equal the current proposal. The router re-checks what the runner already checked.
* **Bounded loop.** `resolve` allows at most 10 tool calls and 4 model turns per pass; each call has a 5 s timeout; every call, including over-budget ones, gets a `ToolMessage` (OpenAI rejects unanswered tool calls). Clarification is limited to 3 rounds, then `FAILED`.
* **Failure is data.** Errors become `status=FAILED` with a code (`LLM_TIMEOUT`, `LLM_INVALID_OUTPUT`, `TOOL_UNAVAILABLE`, `CLARIFICATION_LIMIT`, `NOTHING_FULFILLABLE`, `PERSISTENCE_ERROR`, `INTERNAL_ERROR`...), never an unbounded retry.

## 4. State (`agent/state.py`)

A `TypedDict` for LangGraph with Pydantic objects inside. Model-generated data is kept apart from authoritative data:

| Group | Fields | Trust |
|---|---|---|
| Input | `execution_id` (also LangGraph `thread_id` and the order's unique key), `original_message`, `conversation_context` | untrusted text |
| Model output | `extracted_request`, `messages` (tool transcript), `tool_lookups` | **not authoritative** |
| Authoritative | `resolved_customer`, `resolved_products`, `order_proposal` (with `version`, `fingerprint`), `partial_resolution`, `validation_errors`, `warnings` | re-read from the DB by ID in code |
| Control | `status`, `approval_decision`, `created_order_id`, `clarification_question`, `error`, `execution_metadata`, `events` | code |

Statuses: `RECEIVED`, `PROCESSING`, `NEEDS_CLARIFICATION`, `AWAITING_APPROVAL`, `COMPLETED`, `REJECTED`, `FAILED`. No chain-of-thought is requested or stored; `events` hold only node, kind, summary, duration and tokens.

## 5. Tool contracts (`agent/tools.py`)

All read-only, arguments validated by Pydantic, SQL only through SQLAlchemy with bound parameters.

| Tool | Arguments | Returns | Edge cases |
|---|---|---|---|
| `get_customer` | `reference: str (1-120)` | `{status: found / ambiguous / not_found, matches[<=5]}` | inactive customers are not found; two equal-rank matches are `ambiguous`, never auto-picked |
| `search_products` | `term: str (1-120)` | `{status, matches[<=5]}` with `matched_alias` | normalization lowercases, strips accents and punctuation, drops stop words (`coffee`, `cafe`, `boxes`, `cajas`, `de`, `of`...). Ranking: exact alias, then exact name, then token containment. Ties are ambiguous |
| `check_stock` | `product_id: int, quantity: int >= 1` | `{available, requested, fulfillable, shortage, status}` | unknown id raises (becomes an error `ToolMessage`) |

| `search_policies` (M4) | `query: str (1-200), k: int 1-3` | `{query, hits[<=3]}` of `PolicyHit{code, title, snippet, distance, status, note}` | read-only and **informational only**; hits beyond a cosine-distance threshold are dropped; if the index is missing or was built with another embedder it raises `PolicySearchUnavailable` (an error `ToolMessage`), never returns garbage |

**Policy search (M4, `services/policy_search.py`).** About ten synthetic commercial policies (`scripts/data/policies.json`: delivery, shipping, discounts, minimum order, payment, returns) live in the `policies` table and are embedded into a `sqlite-vec` `vec0` table (`policy_vec`, cosine distance) in the same SQLite file; `policy_index_meta` records which embedder and dimension built the vectors.

* **Embedders** (`llm.get_embeddings`): `EMBEDDINGS_MODE=openai` uses `OpenAIEmbeddings(model=OPENAI_EMBEDDING_MODEL)`. With `LLM_MODE=fake`, no key, or `EMBEDDINGS_MODE=hash`, a deterministic **offline hashed bag-of-words** embedding is used. It matches shared words, not meaning, and exists only so tests, fake evals and the Docker demo work offline.
* **Mismatch is loud**: a changed embedder or dimension raises `PolicySearchUnavailable` ("run `python -m scripts.seed --reembed`"); `--reembed` rebuilds only the vectors. The agent turns that into a "Policy search unavailable" trace event and carries on.
* **Two ways in, one result.** The model may call `search_policies` in `resolve` (counted in the tool budget). Independently, `build_proposal` runs a deterministic search when there is a requested delivery wish or a shortage, merges the hits, and dedupes by `code`. The policies appear even if the model never calls the tool.
* **Status is code, not model**: `DEL-02` is `on_time` / `late` from the delivery date and the injectable clock (Wednesday 18:00 before a Friday delivery; approval must be before it); `SHP-01` is `applies` when the proposal is partial; everything else is `info`.
* **Informational only**: hits are computed after the proposal is built, are not part of its fingerprint, and are read by no pricing, stock, discount, status or approval code. `tests/integration/test_policies.py` runs the Ethiopia scenario with the feature on and off (`POLICY_SEARCH_ENABLED=false`) and asserts identical money, lines, warnings, statuses, stock and order.

**What the model's tool use does and does not decide.** The model picks lookups and search terms. `validate` then re-runs the deterministic matcher on every extracted reference and re-reads every record by ID. If the model's chosen match disagrees, the deterministic result wins and the disagreement is logged. If every tool call fails, the run ends `TOOL_UNAVAILABLE`; partial tool failures are advisory because `validate` does not depend on them. The model can never introduce a product, price or discount the database did not return.

## 6. Data model (`domain/models.py`)

```
customers(id, name UNIQUE, aliases JSON, email, discount_bps 0..10000, currency CHAR(3), active)
products(id, sku UNIQUE, name, aliases JSON, unit_of_measure, unit_price_cents > 0, currency, stock_quantity >= 0, active)
orders(id, execution_id UNIQUE, proposal_fingerprint, proposal_version, customer_id FK,
       subtotal_cents, discount_bps, discount_cents, total_cents, currency, status, requested_delivery_date, notes, created_at UTC)
order_items(id, order_id FK ON DELETE CASCADE, product_id FK, requested_quantity > 0, fulfilled_quantity >= 0,
            shortage_quantity >= 0, unit_price_cents, line_total_cents, UNIQUE(order_id, product_id))
```

* Money is integer cents; discount is basis points (1500 = 15%). Arithmetic uses `Decimal` with `ROUND_HALF_UP`, applied once per line and once on the discount. JSON money is a `"0.00"` string.
* The checkpoint store is a **separate file** (`checkpoints.db`), so resetting business data does not silently delete executions (reset clears both unless `--keep-checkpoints`).
* SQLite runs in WAL mode with `busy_timeout=5000` and `foreign_keys=ON`.

## 7. Proposal fingerprint

`sha256` over the canonical JSON of `(customer_id, discount_bps, currency, sorted [(product_id, unit_price_cents, fulfillable_quantity)])`. A stock change that does not alter what is fulfillable (Brazil 150 to 140) keeps the proposal valid; one that does (Ethiopia 3 to 2) makes it stale. The approval transaction recomputes the proposal from the database and compares fingerprints before writing anything.

## 8. Concurrency and idempotency

Layers, outermost first:

1. **Version gate (runner, before resuming the graph).** Wrong `proposal_version` or `proposal_id` gives `409 STALE_PROPOSAL` with the current proposal in `details`. The same gate runs under a per-execution lock, so a double click in one process is serialised.
2. **Idempotency matrix** (`AgentRunner.resume_decision`): APPROVE on `COMPLETED` with the same version returns the existing order (200); with another version, 409 `STALE_PROPOSAL`; REJECT on `COMPLETED`, 409 `INVALID_STATE`; REJECT on `REJECTED`, 200 replay; anything else off `AWAITING_APPROVAL`, 409 `INVALID_STATE`.
3. **One write transaction** (`create_order`). It opens `BEGIN IMMEDIATE` through an AUTOCOMMIT connection (pysqlite's legacy transaction handling would not emit a real `BEGIN IMMEDIATE`), which takes SQLite's write lock up front. Inside it:
   1. an existing order for this `execution_id` is returned without writing;
   2. the proposal is recomputed from current rows and fingerprint-compared (mismatch: rollback, `StaleProposal`, the graph rebuilds as version + 1);
   3. each line runs `UPDATE products SET stock_quantity = stock_quantity - :q WHERE id = :id AND stock_quantity >= :q` and the rowcount is checked (defense in depth, since the lock already prevents interleaving; the `CHECK(stock_quantity >= 0)` is the last backstop);
   4. order and items are inserted; commit.
4. **`UNIQUE(orders.execution_id)`** as the final backstop against a duplicate order.

What the tests prove (see `docs/PROGRESS.md` for mutants): four concurrent approvals of one execution in one process create one order; two executions competing for the last 3 Ethiopia boxes (free-running and with a forced overlap) produce one order and one stale v2, and stock never goes negative; two independent runners (separate engines and checkpoint connections, simulating two workers) approving the same execution at once create one order; a persistence failure rolls everything back.

## 9. Durability and restart

State lives in `SqliteSaver` (`checkpoints.db`), keyed by `thread_id = execution_id`. A new `AgentRunner` on the same files resumes executions created by a previous process: tested for a clarification, for a pending proposal, and across the approval decision itself (process A creates the proposal, process B approves it; the order is written once, and process C replaying the approval gets the same order). `GET /api/agent/{id}` rebuilds the full response from the checkpoint, which is how the UI survives a refresh (`?exe=<id>`).

## 10. API surface

| Method | Path | Notes |
|---|---|---|
| POST | `/api/agent/run` | 200 `AgentResponse`; 422 empty, 413 too long |
| POST | `/api/agent/{id}/clarify` | 404 unknown, 409 not awaiting clarification |
| POST | `/api/agent/{id}/decision` | `{decision, proposal_id, proposal_version}`; 404; 409 `INVALID_STATE` / `STALE_PROPOSAL` |
| GET | `/api/agent/{id}` | restores state from the checkpoint |
| GET | `/api/orders`, `/api/orders/{id}` | newest first, with items |
| GET | `/api/health` | `db`, `checkpoints`, `llm_configured`, `llm_mode`, `tracing` |

All errors use `{"error": {code, message, details, correlation_id}}`; every response carries `X-Correlation-ID`. Delivery dates, partial resolution, structured candidates and structured `IGNORED_*` warnings are part of `AgentResponse` (M2 decisions in `docs/DECISIONS.md`).

## 11. Observability

`@instrumented` node wrapper appends an `ExecutionEvent` per step into state (this feeds the UI trace and survives restarts). JSON logs carry `correlation_id`, `execution_id`, node, duration, tokens. Token counts come from `AIMessage.usage_metadata` when the provider reports them; otherwise they are absent, not zero-filled in reports. LangSmith tracing is opt-in (`app/tracing.py`): effective only with `LANGSMITH_TRACING=true` and a key; `execution_id` is passed as run metadata and tag. Anything else leaves tracing explicitly off in the process environment.

## 12. Deployment topology (Docker Compose)

`backend` (python:3.12-slim, uv, non-root user, `/data` volume, seeds when the database file is missing) and `frontend` (node build stage, nginx serving `dist/` and proxying `/api/` to `backend:8000`). The browser talks to one origin. Only the frontend publishes a port (127.0.0.1 only).

## 13. Out of scope, and why

| Excluded | Reason |
|---|---|
| Multiple agents, CrewAI, AutoGen | One bounded workflow covers the task; more agents add nondeterminism, not value. |
| Authentication, users, multi-tenancy | Local demo. A production requirement, documented as such. |
| WhatsApp, email, ERP, payments | The message is pasted into the UI. Integrations are roadmap items behind the same tool contracts. |
| Kubernetes, microservices, Redis, queues | One process plus SQLite is enough to demonstrate transactions, checkpoints and idempotency. |
| Vector DB server, document ingestion, fine-tuning | The M4 policy lookup uses `sqlite-vec` inside the same SQLite file over about ten synthetic policies. No server, no ingestion pipeline. |
| RAG for products or customers | Catalog matching stays deterministic. A similarity score must never pick a SKU. |
| MCP servers | Tools are in-process. MCP pays off when the same tools must serve several agents or clients. |
| Streaming | A run takes a few seconds; the UI shows a processing state and the full trace on return. |
| Taxes, shipping, FX | Shown as explicit exclusions in the UI. |

## 14. Notes for a PostgreSQL migration

* Swap `sqlite://` for `postgresql+psycopg://` in `database.py`; remove the SQLite pragmas. Introduce Alembic instead of `create_all`.
* `BEGIN IMMEDIATE` has no equivalent keyword. Use a normal transaction with `SELECT ... FROM products WHERE id = ANY(:ids) ORDER BY id FOR UPDATE` (consistent lock order avoids deadlocks) before the fingerprint recheck. The conditional `UPDATE ... WHERE stock_quantity >= :q` stays as is; `UNIQUE(execution_id)` plus `INSERT ... ON CONFLICT DO NOTHING RETURNING` can implement the idempotent replay.
* Money columns stay integer cents (or `NUMERIC(12,2)`); aliases JSON becomes `JSONB`, with a GIN index if the catalog grows.
* Checkpoints: `langgraph-checkpoint-postgres` (`PostgresSaver`) replaces `SqliteSaver`; the per-execution in-process lock is replaced by advisory locks (`pg_advisory_xact_lock(hashtext(execution_id))`) or by relying on the row lock plus the unique key, so several workers can serve one execution safely.
* Policies (M4): `pgvector` instead of `sqlite-vec`; real policy documents would need chunking and ingestion, which are not built.
* Re-run the concurrency tests against Postgres. The in-repo tests prove the SQLite design, not a Postgres port.
