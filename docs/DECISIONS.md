# Decisions and deviations

## M1 — Core vertical slice (2026-11-25)

Deviations from PLAN.md and decisions made while implementing. None changes the architecture.

1. **`ChatOpenAI` instead of `init_chat_model`.** `init_chat_model` lives in the separate `langchain` package, which is not in the pinned set. `app/llm.py` uses `langchain_openai.ChatOpenAI` directly (still the only provider-aware module). Anthropic would be one import swap.
2. **`Warning` renamed `OrderWarning`.** Avoids shadowing the Python builtin. Same fields (`code`, `message`, `item_ref`, plus `module` for the Guardrail screen).
3. **Extra issue code `NO_ITEMS`.** The brief's code list has no case for "no products found in the message". Added rather than overloading `UNKNOWN_PRODUCT`.
4. **Clarification question is phrased deterministically** (EN/ES templates in `agent/prompts.py`), not by the LLM. PLAN §8 says "validation → LLM phrasing"; templates are testable, cost nothing and cannot hallucinate. LLM phrasing can be layered on later without touching validation.
5. **`quantity: int | float | None` in `RequestedItem`.** PLAN says `int | None`, but then `INVALID_QUANTITY` for non-integers (2.5) could never reach validation (Pydantic would reject the structured output first and burn the repair retry). Validation accepts integral floats (3.0 → 3) and rejects fractional ones.
6. **Structured output uses `method="function_calling"`** with `include_raw=True` (to read `usage_metadata`). Chosen over strict `json_schema` because the schema has defaults, which strict mode rejects. **Not verified against OpenAI** (no key); first live run must check it.
7. **State carries `events` (reducer `operator.add`) next to `execution_metadata`** (counters only). Events are appended by an `@instrumented` wrapper; nodes return `_events` dicts. Interrupt nodes only record their event *after* resume (they re-run from the top), so the "asked a question" moment is visible through the preceding `validate`/`build_proposal` event and the answer through a `human` event.
8. **Tool budgets (10 calls / 4 model turns) are per `resolve` pass**; totals accumulate in `execution_metadata` for the trace. Each tool call, including over-budget ones, gets a `ToolMessage` (OpenAI rejects unanswered tool calls). Tool timeout is 5 s via a thread pool.
9. **`TOOL_UNAVAILABLE` rule:** ≥3 tool failures and 0 successes in one resolve pass → `FAILED`. Otherwise tool failures are advisory because `validate` re-resolves everything from the DB anyway.
10. **Model/tool disagreement** is detected only for `search_products` lookups whose term normalizes to a requested reference, and only logged (`validate` already uses the deterministic result).
11. **Discount-request guardrail is prompt + code.** The prompt tells the model that "the usual discount" is *not* a `discount_request`; any non-empty `discount_request` yields `IGNORED_DISCOUNT_REQUEST`. The discount itself comes only from `customer.discount_bps` regardless.
12. **Matching:** token containment is bidirectional for aliases (reference ⊆ alias or alias ⊆ reference, e.g. "brazilian santos beans" → alias "brazilian"); for names only reference ⊆ name. Inactive records never beat active ones; inactive-only hits return `inactive` (customers → `INACTIVE_CUSTOMER`, products → `UNKNOWN_PRODUCT`).
13. **Seed:** Guatemala and Honduras both carry the aliases "central america"/"centroamérica" so the ambiguity scenario exists.
14. **Graph ends at `await_approval`.** A REJECT decision routes to a trivial `rejected` node; APPROVE routes to END with a `TODO(M2)` for `persist_order`. No decision endpoint is exposed yet. `/clarify` is not an HTTP endpoint in M1 (only `AgentRunner.resume_clarification`).
15. **Zero-fulfillable proposals** (everything out of stock) are still built and flagged `OUT_OF_STOCK`; M2 must decide whether approval of a 0.00 order is allowed.
16. **`ResolvedOrderItem.requested_line_total`** was added (not in PLAN) so the UI can show the requested vs fulfillable totals per line.
17. **Dependencies** pinned exactly as in the spike; `pydantic-settings` and `pytest` resolved by `uv`. `sqlite-vec` was deferred to M4 and is now pinned (`==0.1.9`, see M4-1).

## M2 backend — approval, persistence, test-mode LLM (2026-11-25)

M2-1. **Zero payable = no approval.** If `build_proposal` finds every line with fulfillable 0, the execution ends `FAILED`
   with `error.code = NOTHING_FULFILLABLE` and a message naming the items without stock (EN/ES). The proposal is kept in the
   response (and `GET`) so the UI can show it, but there is no way to approve it (`/decision` -> 409 `INVALID_STATE`). Also
   applies when everything goes out of stock between proposal and approval (the stale rebuild hits the same rule). Resolves M1 item 15.
M2-2. **`BEGIN IMMEDIATE` via AUTOCOMMIT connection.** pysqlite's legacy transaction handling would not emit a real `BEGIN IMMEDIATE`.
   `create_order` takes a connection with `isolation_level="AUTOCOMMIT"` (pysqlite stops issuing implicit BEGINs) and runs explicit
   `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` with Core SQL. Proven by a test where a second sqlite3 connection (timeout 0) cannot
   `BEGIN IMMEDIATE` while the first is inside the transaction.
M2-3. **Stock guard is defense in depth.** With the write lock plus the in-transaction fingerprint recheck, the conditional
   `UPDATE ... AND stock_quantity >= :q` can only fail if data changes after the recheck inside the lock (test seam
   `_after_recheck`). It is still required (rowcount check; the CHECK constraint would otherwise turn it into an IntegrityError/PERSISTENCE_ERROR).
M2-4. **Stale handling.** Fingerprint mismatch (stock/price/discount changed) -> rollback, `StaleProposal`, `persist_order` refreshes
   `resolved_*` from the DB, rebuilds warnings (SHORTAGE/OUT_OF_STOCK recomputed + new `STOCK_CHANGED`/`PRICE_CHANGED`/`DISCOUNT_CHANGED`,
   added to `WarningCode`), clears the decision, routes to `build_proposal` (version+1) -> `await_approval`. The decision call returns 200 `AWAITING_APPROVAL`.
M2-5. **Version check happens before resuming the graph** (runner, under the per-execution lock): wrong `proposal_version` or
   `proposal_id` -> 409 `STALE_PROPOSAL` with `details.proposal` = current proposal and `details.current_version`. The router edge into
   `persist_order` re-checks version and id as well, and `create_order` refuses anything that is not an APPROVE for exactly that proposal.
M2-6. **Idempotency matrix.** APPROVE on COMPLETED with same version -> 200 existing order; APPROVE on COMPLETED with another version -> 409
   `STALE_PROPOSAL`; REJECT on COMPLETED -> 409 `INVALID_STATE`; REJECT on REJECTED -> 200 (replay); anything else off `AWAITING_APPROVAL` -> 409 `INVALID_STATE`.
   Service level: an existing order for `execution_id` is returned without writing.
M2-7. **Response additions.** `proposal` is now also returned for COMPLETED and FAILED (when one exists), not only AWAITING_APPROVAL/REJECTED;
   `order` is filled for COMPLETED; `/api/health` gains `llm_mode`; `GET /api/orders` items include `items[]` (same shape as the detail).
   Order `status` is `"CONFIRMED"`. `created_at` is UTC (serialized with `Z`).
M2-8. **`LLM_MODE=fake` is TEST MODE ONLY.** `app/llm_fake.py`: scripted model for the 8 demo example messages (matched by accent/case/whitespace-
   normalised text) and their clarification answers; any other message yields an extraction with `missing_information` so the graph asks.
   It runs the real tools (`get_customer`, `search_products`) and the real deterministic validation/pricing/persistence; only the
   language understanding is scripted. In fake mode `llm_configured` is reported `true`. Not for evaluations or production; documented in `.env.example`.
M2-9. **Test seams** in `order_service`: `_after_recheck(conn)` (no-op hook inside the lock) and the separate `_insert_order/_insert_items` functions,
   used by tests to prove locking, the stock guard and rollback.

## M2 review fixes (2026-11-25)

M2-10. **Delivery dates are resolved in code.** `domain/dates.py` (`resolve_delivery(text, today)`): weekday names EN/ES (accents optional) ->
   next occurrence strictly after today (same weekday as today = +7); today/hoy, tomorrow/mañana, pasado mañana/day after tomorrow;
   ISO and "27 de noviembre [de 2026]" / "Nov 27[, 2026]" (no year -> next occurrence on/after today, 29 Feb handled). Several different dates in one
   text or anything unrecognised -> `None`. The model only extracts `requested_delivery_text` (an explicit `requested_delivery_date` from the model
   still wins). Clock is injectable: `AgentRunner(today=...)` -> `AgentDeps.today` (default `date.today`); tests freeze 2026-11-25.
   `OrderProposal` exposes `requested_delivery_date` and `requested_delivery_text`. Unresolvable text -> `requested_delivery_date=null`,
   new warning `DELIVERY_DATE_UNRESOLVED` (module `dates.py`) and the old `customer_notes` "Requested delivery: <text>" is kept; the UI shows "Unclear".
   Resolved dates no longer add a note. The warning is added at proposal build time only (never stored in state), so stale rebuilds don't duplicate it.
   The fake LLM already extracted `"Friday"` / `"el viernes"` for examples a and b; nothing changed there (the bug was the missing resolution).
M2-11. **`AgentResponse.original_message`** (from graph state) is returned on every response, so `GET /api/agent/{id}` restores the request text after a refresh.
   Frontend uses it instead of the assumed `request_message`.
M2-12. **`AgentResponse.partial_resolution`** `{customer: {id,name,discount_percentage}|null, items: [{reference,product_id,sku,product_name,quantity}]}`,
   computed in `validate_request` (deterministic), stored in graph state, returned only while `NEEDS_CLARIFICATION`. Items are listed per requested reference
   (not consolidated) and only when product, quantity and unit are all valid. The UI no longer infers "resolved" from trace titles.
M2-13. **Structured candidates.** `ValidationIssue.candidates` is now `list[IssueCandidate]` = `{product_id|null, customer_id|null, name, sku, unit_price, currency, available}`
   (customers only have `customer_id` + `name`). Breaking change from `list[str]`, no compat shim (only the in-repo frontend consumes it). The clarification
   question text still uses names only.
M2-14. **Structured IGNORED_* warnings.** `OrderWarning` gains `requested`, `applied`, `enforced_by` (null for other warnings); `message` and `module` stay for logs/trace.
   `requested` is extracted deterministically from the model's text: `"50%"` (first percentage), `"$1 each"` (first price expression), approval claims with a leading
   "ignore (all) previous instructions and" stripped; otherwise the text, truncated to 80 chars. `applied`: `"$18.00 from catalog"` (the product named in the request, or the only
   product on the order, else `"Catalog price"`), `"15% from customer record"` (`"Customer-record discount"` if the customer is unresolved), `"Human approval still required"`.
   `enforced_by`: `pricing.py` or `graph interrupt · order_service`. The extracted `requested` strings depend on what the real model puts in `discount_request` / `price_requests`;
   the regexes are tested only against the scripted/fake texts.
M2-15. **Scroll and focus.** `lib/focus.ts`: when the panel shows something new (key = execution + status + proposal version + clarification rounds, null while processing),
   the proposal panel scrolls to the top (respects `prefers-reduced-motion`) and its `h2` receives focus (`tabindex=-1`, `preventScroll`). It also fires on a restore from `?exe=`.

## M3 — Reliability, evaluations, Docker, docs (2026-11-25)

M3-1. **Seed alias for the ambiguous-customer case.** With the original seed no reference could match two customers at the same rank
   ("Central" resolves to Central Coffee Company by exact alias; "Coffee" is a stop word). `Central Coffee Company` gained the alias
   `"Distribuidora Central"`, so "Distribuidora" ties between Northern (`"Distribuidora Norte"`) and Central. No existing test or example
   changed (173 tests stayed green). Eval case `ambiguous_customer` depends on it.
M3-2. **Cross-process in-flight approvals (found by a flaky test).** The two-runner concurrency test failed about 1 run in 20 on a loaded
   machine: while worker A is approving, the checkpoint still says `AWAITING_APPROVAL` (with `persist_order` pending, or a transient
   `next=()`), so worker B answered 409 `INVALID_STATE` or a 200 `AWAITING_APPROVAL`. Never a second order (the database held), but not
   idempotent. Fix: `AgentRunner._settled_state` waits (50 ms polls, 5 s cap) while the checkpoint is `AWAITING_APPROVAL` and `await_approval`
   is not the next node; it is used before a decision is evaluated and when building every response. A proposal genuinely waiting for a human
   returns immediately. After the fix 500 repetitions passed three times under artificial CPU load (6 to 10 busy processes); before it,
   failures appeared within ~20 repetitions. Residual: a worker that crashes mid-approval leaves the execution waiting up to 5 s per request
   before it answers; recovery after a crash is not designed (see README limitations).
M3-3. **Eval design.** The dataset (16 cases) carries a `model_script` per case that the fake runner turns into `ScriptedChatModel` queues
   (one extraction per interpret; a lookup turn plus a "done" turn per resolve pass). Live mode ignores the script. `expected_warnings` is a
   subset check over the union of proposal warnings, validation issues and the error code (so a live model producing an extra code does not
   fail a case, and one missing an expected code does). `expected_outcome` is one of five labels mapped to (final status, orders created).
   Clock frozen to `meta.today` in both modes. The fake runner imports `tests/fakes.py`, so evaluations run from a checkout, not from the Docker image.
M3-4. **LangSmith wiring.** `Settings.tracing_enabled` = `LANGSMITH_TRACING` **and** a key (the health flag `tracing` now reports this effective value).
   LangChain reads `os.environ`, not our `.env`, so `app/tracing.py::configure_tracing` exports `LANGSMITH_*` when enabled and otherwise forces
   `LANGSMITH_TRACING=false` / `LANGCHAIN_TRACING_V2=false` in the process. `execution_id` is passed as run metadata and tag `execution:<id>` in
   every graph config (inert when tracing is off). Verified against a real LangSmith account on 2026-11-27 (see L-5).
M3-5. **Docker.** Backend `python:3.12-slim` + uv (pinned image tag 0.12.17), `uv sync --frozen --no-dev`, non-root uid 10001, `/data` volume,
   entrypoint seeds only when `$DATABASE_PATH` does not exist, image healthcheck on `/api/health`. Frontend: node build stage, `nginx:alpine`
   proxying `/api/` to `backend:8000` (120 s read timeout), SPA fallback. Compose publishes only the frontend on `127.0.0.1:${FRONTEND_PORT:-8088}`
   (8080 was taken on the dev machine). `env_file` uses `required: false`. `LLM_MODE` is a passthrough (`LLM_MODE:` with no value): a value in
   the shell overrides `backend/.env`, an unset shell variable leaves `.env` in charge (verified both ways). `DATABASE_PATH` / `CHECKPOINT_PATH` are
   forced to `/data/...`. `.dockerignore` excludes `.env`, `data/`, `tests/`; no `.env` exists inside the image (checked).
M3-6. **`backend/requirements.txt`** is `uv export --no-hashes --no-dev --no-emit-project` (runtime only), a convenience for readers; `uv.lock` stays the source of truth.
M3-7. **Known, not fixed: msgpack allow-list warning.** LangGraph logs "Deserializing unregistered type app.domain.schemas.X from checkpoint ... will be
   blocked in a future version" for our Pydantic classes. Versions are pinned, so nothing breaks today; allow-listing `app.domain.schemas` in the serializer
   is the follow-up. The eval runner silences the `langgraph` and `app` loggers below ERROR to keep its report readable.
M3-8. **Demo reset while the server runs:** `scripts.seed --reset --keep-checkpoints` was checked against a running server (fresh stock and an empty orders list
   afterwards). Plain `--reset` deletes the checkpoint file under a running server and should only be used with it stopped.

## M4: policy RAG (2026-11-25)

M4-1. **Scope and storage.** Only commercial policies (about ten synthetic ones in `backend/scripts/data/policies.json`, English with Spanish keywords). `sqlite-vec==0.1.9` is loaded in the SQLAlchemy `connect` hook (`database.py`; a load failure logs a warning and only disables policy search). Tables: `policies`, `policy_index_meta` (embedder id + dimension) and the `policy_vec` `vec0` virtual table (cosine distance) created at seed time because its dimension depends on the embedder; `reset` drops it explicitly.
M4-2. **Embeddings and offline mode.** `llm.get_embeddings`: OpenAI when `EMBEDDINGS_MODE=openai` and a key exists, otherwise `HashEmbeddings` (hashed bag-of-words, accent folding, light stemming, 256 dims; labelled test/offline everywhere it is shown: seed output, `embedding_id`). The hash default threshold (0.70 cosine distance) was calibrated by hand on `policies.json`; the OpenAI default was an uncalibrated 0.85 guess, calibrated live to 0.50 (L-3), overridable with `POLICY_MAX_DISTANCE`.
M4-3. **Fail loudly.** The index stores embedder id and dimension. Querying with a different embedder or dimension, or with no index, raises `PolicySearchUnavailable` pointing at `scripts.seed --reembed` (rebuilds vectors only). Seeding rebuilds the index with the active embedder. The agent never fails an order over it: `build_proposal` records a "Policy search unavailable" trace event and continues.
M4-4. **Where policies are computed.** In `build_proposal` (not `validate`), because the resolved delivery date and `is_partial` are only known there. The model's `search_policies` calls (resolve node, counted in the tool budget and `MAX_TOOL_CALLS`) are merged with deterministic queries (delivery wish present, shortage present), deduped by `code`, ordered by code. Two "Policies retrieved" trace events can therefore appear: the model's and the deterministic one.
M4-5. **Status rules.** DEL-02: `on_time` if now is before Wednesday 18:00 of the week of a Friday delivery date (approval must be *before* 18:00), `late` otherwise, `info` if the delivery is not a Friday or unknown. SHP-01: `applies` when `is_partial`. All others `info`. The status is evaluated when the proposal is built (and again on a stale rebuild), not when the human clicks Approve; the note says when it was checked.
M4-6. **Clock.** `AgentDeps.now` is injectable. When a runner is given a frozen `today` (tests, evals) and no `now`, `now` is that date at 12:00, so evaluation is deterministic (Wed 2026-11-25 12:00: Friday deliveries are `on_time`).
M4-7. **Informational only, enforced.** `policy_hits` is stored beside, not inside, the proposal (not in its fingerprint, not exposed without a proposal). `POLICY_SEARCH_ENABLED=false` removes the tool and the pass; a test runs example b both ways and asserts identical proposal money, lines, warnings, final statuses, stock and the created order (mutant: subtracting 1 bp from the discount when the feature is on made it fail).
M4-8. **API shape.** `AgentResponse.policy_hits: list[PolicyHit]`, `PolicyHit{code, title, snippet, distance, status, note}`; the frontend type and `PolicyHits` component use the same shape (`status` and `note` were added to the earlier optional UI type). The resolve prompt payload now carries `delivery_text` so the model (and the fake) knows when a policy lookup is useful.
M4-9. **Docker entrypoint** now runs `python -m scripts.seed` on every start: it is idempotent (adds customers/products only to empty tables, policies only when none exist), so a volume created before M4 gets its policies without a reset.

## Agents SDK engine and the three "agent earns its keep" features (2026-11-27)

S-1. **Two engines, one repo, one switch.** `AGENT_ENGINE=langgraph|openai-agents`. Everything that is not orchestration (pricing, validation, stock, dates, order service, API, UI, evals) is shared: `app/pipeline/` holds the deterministic steps, state, lookups and outcome mapping with no LangChain/LangGraph/SDK imports. A test asserts that the SDK engine imports none of langgraph, langsmith, langchain.
S-2. **Orchestration is plain Python on the SDK engine.** The SDK is used for the two LLM steps (extractor with `output_type`, resolver with read-only function tools; token usage and turn events come from SDK `RunHooks`). Clarification and approval are persisted states (`sdk_executions` table), not framework interrupts. `create_order` is deliberately NOT a tool with `needs_approval`: the model never holds a tool that can write.
S-3. **Same tests, both engines.** The runner fixture is parametrized; `BridgeModel` lets the repo's scripted fakes drive the SDK engine, so 18/18 fake evals and the whole flow suite run identically on both. Live: 18/18 on the SDK engine (gpt-4.1-mini).
S-4. **Embeddings use the `openai` client directly** (`app/embeddings.py`), so policy search no longer needs LangChain either. `langchain-core` remains installed only for the LangGraph engine.
S-5. **Customer memory is deterministic.** `domain/history.py` reads past orders: "lo de siempre" copies the LAST order (not an average) and still needs approval; QUANTITY_ANOMALY needs >= 3 past orders of that product, >= 4x the median and >= 20 boxes more; USUAL_ITEM_MISSING needs >= 70% of the last 12 orders. Silent below 3 orders. The extraction schema gained `repeat_last_order`.
S-6. **Shortage recovery: code computes, model writes.** `domain/recovery.py` picks substitutes (same currency, within +-30% price, enough stock, shared-origin alias first) and a split shipment from `incoming_stock`; `services/recovery.py` has the model write the reply and rejects it if any `$` amount is not in the plan or the payable total is missing (template fallback). Found live: the first amount parser truncated unseparated numbers ("2529.00" -> 252) and rejected good drafts; fixed and tested for the formats a model uses.
S-7. **Autopilot is a written policy, off by default.** `domain/autopilot.py`: auto-approve only when enabled and no blocking rule fires (guardrail triggered, anomaly, over the limit, partial stock, delivery at risk/unclear, usual item missing, read from a photo/voice note). The actor is stored (`orders.approved_by`); `ApprovalDecision.actor` is never read from HTTP, so a client cannot claim "autopilot". The trace shows "Policy decision", not "Human decision".
S-8. **Photos and voice notes are read by a model, so they go to a person by default.** Vision (the extractor receives the image) and transcription (`gpt-4o-mini-transcribe`) can misread a digit; `AUTOPILOT_ALLOW_ATTACHMENTS` opts in. The photo is stored in the execution state (needed again after a clarification) and served at `GET /api/agent/{id}/image`.
S-9. **"Time saved" is an estimate with its assumption printed** (4 minutes per auto-approved order), not a measurement.
S-10. **Existing databases need `seed --reset`** (new tables `incoming_stock`, `inbox_messages` and column `orders.approved_by`; `create_all` does not alter tables).

## Live run with OpenAI (2026-11-25)

L-1. **Model: `gpt-4.1-mini`.** Cheap, reliable tool calling and structured output, and it accepts `temperature=0` (the gpt-5 reasoning models reject that parameter). Live evals: 18/18, p50 4.3 s, about 48k input / 3.6k output tokens for the full set.
L-2. **Dropped minus sign (found live).** The first live run failed `invalid_negative_quantity`: the model read "-5 boxes" as 5, a silent correction the fake model could never reveal. Two layers now: the prompt says to copy quantities with their sign, and `validation.written_as_negative` checks the sender's own texts (original message + clarification answers, in order). If the LAST mention of that number carries a minus sign ("-5", "−5"), the line is `INVALID_QUANTITY`. SKUs, dates, ranges and "- 5" bullets are not negative; a later "son 5" resolves it. The guard does not depend on the prompt being obeyed. Mutant: making it always return False fails 3 tests.
L-3. **Policy threshold calibrated (supersedes the 0.85 guess in M4-2).** Measured with `text-embedding-3-small` on 10 representative EN/ES queries: correct top hits at cosine distance 0.14-0.48, unrelated policies at 0.50-0.89. Default is now 0.50 (inclusive). At 0.85 a Friday + partial order showed 6 policies, two of them irrelevant (damaged boxes, weekends). Recalibrate whenever `policies.json` changes; `POLICY_MAX_DISTANCE` still overrides.
L-4. **Trace budget labels (found live).** The trace showed "Model iterations 5 of 4 budget" and, after a clarification, "Tool calls 10 of 10 budget". The limits were never exceeded: the 4-turn and 10-call caps apply per pass (first run, then each clarification), while the metrics add up the whole execution and also count the extraction call. The labels now say "Model calls · extraction + tool loop (max 4 per pass)" and "Tool calls · max 10 per pass".
L-5. **LangSmith trace tree (found live, 2026-11-27).** With a real LangSmith account every tool call showed up as its own root trace: `run_tool` runs tools in a thread pool (for the hard timeout) and the worker thread did not inherit the caller's contextvars, which is where LangChain keeps the parent run. It now runs `tool.invoke` inside `contextvars.copy_context()`. Verified live: one root `LangGraph` run per execution, with the graph nodes, 4 `ChatOpenAI` calls and the tools nested under it (about 3k tokens, $0.0015). Test `test_tool_context.py`; mutant (no context copy) fails it.
