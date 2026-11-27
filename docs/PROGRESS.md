# Progress

## M1 — Core vertical slice (checked 2026-11-25; ✅ = actually run/verified)

- ✅ uv project, Python 3.12 pinned (`.python-version`), `uv.lock`, pinned deps
- ✅ `.gitignore`, `.env.example`
- ✅ `config.py`, `database.py` (WAL, busy_timeout=5000, foreign_keys=ON), `logging.py` (JSON, correlation id, redaction), `llm.py`
- ✅ `domain/models.py` per PLAN §11 (tables created; seed runs under CHECK/FK constraints)
- ✅ `scripts/seed.py` (`--reset [--keep-checkpoints]` run successfully)
- ✅ `domain/schemas.py`
- ✅ `domain/matching.py` (unit tests)
- ✅ `domain/pricing.py` ($666.00 worked example, rounding, consolidation, fingerprint)
- ✅ `domain/validation.py` (all issue codes and warnings)
- ✅ `agent/tools.py` (3 read-only tools, contracts tested)
- ✅ `agent/state.py`, `prompts.py`, `nodes.py`, `graph.py`, `runner.py` (graph up to `await_approval`, SqliteSaver)
- ✅ Resume after "restart" (new runner, same checkpoint file)
- ✅ API: `POST /api/agent/run`, `GET /api/agent/{id}`, `GET /api/health`; CORS, correlation id, error shape, 404/413/422
- ✅ Fake LLM (`tests/fakes.py`) + unit and integration tests (see test count in the M1 report)
- ✅ `uvicorn` started; `/api/health` returned `llm_configured:false`
- ⏳ Not verified: any live OpenAI call (structured output via `function_calling`, `bind_tools`)

## M2 backend (checked 2026-11-25; ✅ = actually run/verified; frontend is tracked separately)

- ✅ `POST /api/agent/{id}/clarify`, `POST /api/agent/{id}/decision`, `GET /api/orders`, `GET /api/orders/{id}` (HTTP tests incl. 404/409/413/422 shapes)
- ✅ `persist_order` node + `services/order_service.create_order` (single `BEGIN IMMEDIATE` transaction; lock proven by a second connection failing to acquire it)
- ✅ Approve -> order + stock (Ethiopia 3->0, Brazil 150->130, Colombia 80->70), total 666.00; reject -> no writes
- ✅ Idempotency: duplicate approve (sequential and 4 concurrent) -> same order, one row
- ✅ Stale handling: outdated version -> 409 with current proposal; stock/price/discount change -> v2 with STOCK_CHANGED/PRICE_CHANGED/DISCOUNT_CHANGED, v2 approvable
- ✅ Concurrency: two executions racing for Ethiopia (threads, free-running and forced-overlap) -> exactly one order, loser gets v2, stock never negative
- ✅ Persist failure -> rollback (stock restored), FAILED / PERSISTENCE_ERROR
- ✅ NOTHING_FULFILLABLE (at proposal time and at approval time)
- ✅ `LLM_MODE=fake` end to end for example messages a-h through HTTP; `/api/health` reports `llm_mode`
- ✅ Live check: uvicorn with LLM_MODE=fake on a freshly seeded DB: run (b) -> decision APPROVE -> `GET /api/orders` total 666.00; DB reseeded afterwards
- ✅ Mutants: guard removed -> guard test fails; deferred BEGIN -> lock + forced-overlap concurrency tests fail; fingerprint recheck skipped -> 5 tests fail
- ⏳ Not verified: live OpenAI; process-restart resume across a decision (M3); Docker; any frontend integration

## M2 frontend (checked 2026-11-25; ✅ = actually run/verified; no browser walkthrough yet, reviewer does that)

- ✅ `frontend/` scaffolded with the Vite react-ts template: React 19.3, Vite 8.3, MUI 9.6, Emotion 11, **TypeScript 7.0.2 (template default; `tsc -b` passes, so no pin to 5.9 was needed)**, Vitest 5
- ✅ `npm run build` (`tsc -b && vite build`) passes, 0 errors; `npm run lint` (oxlint) 0 warnings; `npm test` 8 passed (formatters, status->panel mapping, Approve/Reject gating, examples, stale diff, 409 body parsing)
- ✅ `npm run dev` serves (HTTP 200, no console errors on first render); at 390px viewport `scrollWidth == clientWidth` (no horizontal overflow, measured in the Browser pane); design tokens resolve from the MUI theme (checked `--surface`/`--accent` computed values in dark = system scheme)
- ✅ Theme: `createTheme({ cssVariables, colorSchemes: light/dark })`, design tokens (`palette.app`) exposed as `--surface`, `--accent`... ; `useColorScheme` toggle with aria-label, persisted by MUI, default system
- ✅ API client with typed `ApiFailure` (code, status, details, `X-Correlation-ID`), Vite proxy `/api` -> `localhost:8000`, `VITE_API_BASE_URL` override
- ✅ Components for all 9 approved screens, `?exe=` restore, `?tab=orders`, stale-diff from `409 STALE_PROPOSAL` `details.proposal` (shape read from `backend/app/api/errors.py`)
- ⏳ Not verified: any click-through against the running backend (run -> clarify -> approve -> orders), dark/light visual comparison per screen, keyboard/screen-reader pass, mobile layouts of each state, PolicyHits (M4: renders only when `policy_hits` is present)

## M2 review fixes (checked 2026-11-25; ✅ = actually run/verified)

- ✅ Finding 1, delivery dates: `domain/dates.py` + tests (EN/ES weekdays, accents, today/tomorrow, explicit dates, unresolvable/ambiguous, frozen clock, year rollover, 29 Feb). Live on :8010 (fake LLM, real clock Wed 2026-11-25): example b -> `requested_delivery_date: "2026-11-27"`, `requested_delivery_text: "el viernes"`, no notes
- ✅ Finding 2, `original_message` in every `AgentResponse`; test of `GET` after run; in the browser a refresh with `?exe=` restores the message in the request panel
- ✅ Finding 3, `partial_resolution` (backend tests incl. unknown customer, disappears after clarification; browser: Customer + Brazil 20 shown as green rows, Guatemala and Centroamérica as red rows)
- ✅ Finding 4, structured candidates (tests; browser chips "Guatemala Coffee COF-GUA-001 · $22.00 · 50 in stock")
- ✅ Finding 5, structured IGNORED_* (tests; browser Guardrail table shows Discount “50%” / Price “$1 each” / “create my order without approval” with the three columns, same as the design)
- ✅ Finding 6, scroll + focus: unit-tested logic (`panelKey`, `focusPanelHeading` with a fake DOM); in the browser after a restore `document.activeElement` is the panel `h2`
- ✅ Backend `uv run pytest`: 173 passed; frontend `npm run build`, `npm run lint`, `npm test` (17 passed) green
- ⏳ Not verified: scroll position on a page taller than the viewport (the test viewport never scrolled); focus after approve/reject click-through; delivery UI for an unresolved text in the browser (covered by the unit test and API test only); regexes for `requested` against real-model phrasing (no live LLM); the reviewer's :8000 backend must be restarted to pick up the new code

## M3 — Reliability, evaluations, Docker, docs (checked 2026-11-25; ✅ = actually run/verified)

- ✅ Backend `uv run pytest`: **187 passed** (173 + 14 new: `test_reliability.py` 9, `test_evals.py` 5). Repeated 6 times under artificial CPU load (8 busy processes): 187/187 each time
- ✅ Resume after process restart **across the decision**: runner A creates the proposal, runner B (new engine, session factory and checkpoint connection) approves it, one order, stock decremented once; runner C replays the approval and gets the same order
- ✅ Two independent runners (simulated workers) approving the same execution concurrently -> one order. Mutant: idempotency check in `create_order` disabled -> that test fails; restored
- ✅ This test exposed a real cross-process race (409 / stale `AWAITING_APPROVAL` answer for the loser, never a double order); fixed with `AgentRunner._settled_state` (DECISIONS M3-2). 500 repetitions x 3 under 6-10 busy processes: all pass; the same stress failed within ~20 repetitions before the fix
- ✅ Tool failures through HTTP: partial failure still yields the deterministic 666.00 proposal; total outage -> `FAILED / TOOL_UNAVAILABLE`, no proposal, decision 409, no order, stock untouched
- ✅ Already covered earlier and not duplicated: 4 concurrent same-process approvals, forced-overlap competition for Ethiopia, persist rollback, injection, stale versions, API contract
- ✅ Tracing wiring (unit tests): effective only with flag AND key, otherwise env forced off; `execution_id` in run metadata and tag; `/api/health` `tracing` reflects the effective flag
- ✅ Evaluations: `backend/evaluations/dataset.json` (16 cases) + `run_evals.py`. `--mode fake`: **16/16 passed, p50 7 ms, p95 34 ms**. Mutant (Urban Café discount 15% -> 20%) made 3/16 fail; restored. `--mode live` without a key exits 2 and runs nothing
- ✅ Docker (Docker 29.8.2, Compose 5.5.0): `docker compose build` OK; `LLM_MODE=fake docker compose up -d` -> `GET http://localhost:8088/api/health` = `{"status":"ok",...,"llm_mode":"fake"}` through nginx; run + approve through the frontend port created order 666.00; order and checkpoint survived a backend restart (named volume); SPA fallback 200 for `/?exe=x&tab=orders`; container runs as uid 10001; no `.env` inside the image; with `LLM_MODE` unset `backend/.env` decides (`llm_mode: openai`); `docker compose down -v` removed containers, network and volume
- ✅ Frontend (re-run): `npm run build` OK, `npm run lint` exit 0, `npm test` 17 passed
- ✅ Secret scan: `git grep --untracked -nIE "sk-[A-Za-z0-9_-]{20,}"` no match; working-tree grep (excluding `.env`, `.venv`, `node_modules`, `data`) no match; `backend/.env` is ignored (`.gitignore:1`), no `.env*` tracked; only `.env.example` is untracked-not-ignored
- ✅ Docs written: `README.md`, `docs/ARCHITECTURE.md`, `docs/DEMO.md` (EN + ES), `docs/INTERVIEW_GUIDE.md` (20 questions), `docs/EVALUATIONS.md`, `CLAUDE.md`, `backend/requirements.txt`
- ✅ Demo reset against a running server: `seed --reset --keep-checkpoints` gives fresh stock without restarting it (temp DB, port 8011, stopped afterwards)
- ⏳ **Not verified**: any live OpenAI call (structured output via `function_calling`, `bind_tools`, injection resistance, extraction accuracy); `--mode live` has never run (no key); LangSmith against a real account; Docker on another machine/architecture or on Compose < 2.24 (`required: false`); the UI in a browser through the Docker nginx (only API + index.html checked with curl); the 5-minute demo timing (never rehearsed); the stale-proposal two-tab demo step in the UI; crash recovery mid-approval; the LangGraph msgpack allow-list warning (known follow-up); M4 (policy RAG) is not built, and README/INTERVIEW_GUIDE mark it "planned"
- Note: UI wording in `docs/DEMO.md` ("Process order", "Approve partial order", example labels) was checked against `frontend/src` source, not by clicking through it

## M4: policy RAG (built 2026-11-25; ✅ = actually run)

- ✅ Backend `uv run pytest`: **209 passed** (187 + 22 new: `tests/unit/test_policy_search.py`, `tests/integration/test_policies.py`)
- ✅ Informational-only invariant: example b run with `policy_search_enabled` true and false on separate temp DBs gives identical proposal money (666.00), lines, warnings, statuses, stock (Ethiopia 3 -> 0) and order; hits 2+ vs 0. Mutant (discount minus 1 bp when the feature is on) made the invariance test fail; restored
- ✅ Fake evals: `--mode fake` **18/18 passed** (16 old + `policy_friday_cutoff_on_time` -> DEL-02 `on_time`, `policy_partial_shipment` -> SHP-01 `applies`), p50 7 ms, p95 15 ms
- ✅ DEL-02 boundaries tested: 17:59 `on_time`, 18:00 and Thursday `late`, non-Friday delivery `info`; SHP-01 `applies` only when partial; a changed embedder/dimension or missing index raises `PolicySearchUnavailable` (not garbage), `--reembed` heals it; a broken index never blocks the order (trace shows "Policy search unavailable")
- ✅ Frontend: `npm run build` OK, `npm run lint` exit 0 (0 warnings), `npm test` 21 passed (4 new for `PolicyHits`: design title and subtitle, `code · title`, On time / Late / Applies / Info pills, snippet; renders nothing without hits). Rendered with `react-dom/server` in the node test environment, **not** looked at in a browser
- ✅ Docker (`python:3.12-slim`, SQLite 3.46.1, sqlite-vec 0.1.9): `LLM_MODE=fake docker compose up -d --build`, example b through `localhost:8088/api/agent/run` -> `AWAITING_APPROVAL 666.00`, `policy_hits = [DEL-02 on_time, SHP-01 applies]`, two "Policies retrieved" tool events (model call + deterministic pass), `tool_calls 5`; then `docker compose down -v`
- ✅ Secret scan: `git grep --untracked -nIE "sk-[A-Za-z0-9_-]{20,}"` no match
- ⏳ **Not verified**: any live embedding call (`OpenAIEmbeddings`, `text-embedding-3-small`); retrieval quality and the 0.85 default distance threshold with real embeddings (uncalibrated guess); the hash embedding is word matching, not semantics (test/offline mode only, e.g. "entrega el viernes" alone falls outside its threshold); the `PolicyHits` block in a real browser against a running backend; `seed --reembed` against an OpenAI-embedded index; the model actually choosing to call `search_policies` (the deterministic pass makes the policies appear regardless)
- Note: the reviewer's running dev servers and `backend/data/app.db` were not touched; that database predates M4 and has no policies until `python -m scripts.seed` is run once (the trace shows "Policy search unavailable" meanwhile; orders are unaffected)


## Live run with OpenAI (2026-11-25)
- Model `gpt-4.1-mini`, embeddings `text-embedding-3-small`. Live evals 18/18 after one fix (`evaluations/results/20261125T191029Z-live.json`).
- Found live and fixed: dropped minus sign (deterministic guard, L-2), policy threshold calibrated to 0.50 (L-3), trace budget labels (L-4). Backend 222 tests, frontend 21 tests, fake evals 18/18.
- Browser demo with the real model: ES order with a 25% discount attempt, delivery "para el viernes", partial stock, then approved as ORD-0001; negative quantity asked back in Spanish, then resolved by "son 5".
- LangSmith verified with a real account on 2026-11-27 (L-5: tool runs now nest under the graph run).
- Docker in openai mode verified on 2026-11-27 (`localhost:8088`): health `llm_mode=openai, tracing=true`; a 40% discount request ignored (5% from record, $237.50); run → approve → CONFIRMED, a duplicate approval created no second order; no `.env` inside the image (it is passed at runtime via `env_file`).

## UI QA, desktop and mobile (2026-11-27)
Built-in browser, real model (gpt-4.1-mini), light and dark. Desktop 1440x900, tablet 768, phone 375x812.
- Desktop: standard order -> approve -> ORD; missing quantity -> refresh -> answer -> reject; out of stock -> Edit request; prompt injection (3 instructions ignored); Orders list and detail; theme toggle. 0 console errors, no failed requests.
- Phone: Spanish partial-stock order -> approve; stale proposal (stock changed by another order) -> diff -> approve v2 (ORD-0005, $630.00 = 28 x $25 - 10%); Orders list; light and dark. 0 console errors, no horizontal page overflow.
- Found and fixed: (1) on phones the order-lines table hid Fulfillable, Shortage, Unit price and Line total off-screen (same for the inventory, orders and stale-diff tables): rows are now cards below 640 px, cells carry `data-label`; (2) Workspace/Orders tabs were 36 px tall: 44 px on phones; (3) while a proposal awaited approval the message box looked editable but Process order was disabled: it is now read-only with a hint; (4) the order-lines region is keyboard-focusable.
- Not covered: a physical phone, Safari/iOS, Android, other browsers (Chromium only), screen-reader pass.

## Spanish by default (2026-11-27)
- UI is Spanish by default with an ES/EN switch (persisted in `localStorage`); catalogs in `frontend/src/i18n/{en,es}.ts` with a test that both define the same keys and placeholders.
- Backend warnings and validation issues now carry structured `params`; the UI localizes by `code + params` and falls back to the English `message`. Trace titles/details, guardrail "applied" text and the seeded policies are localized by pattern/by code in `i18n/backend.ts` and `i18n/policies.es.ts`.
- Not translated on purpose: product names (catalog data), the clarification question (drafted by the model in the customer's language), tool-call signatures in the trace.
- ✅ Run: frontend typecheck, build and 30 unit tests; backend suite; full Spanish flow in Chromium (empty, partial-stock proposal, rejection, unknown customer, guardrail, approval, orders, EN toggle and persistence), 0 console errors. Not run: Safari/iOS, a screen reader.
- Plan for an Agents SDK engine: `docs/PLAN_AGENTS_SDK.md` (proposal only).

## Agents SDK engine + WOW features (2026-11-27, branch feat/agents-sdk)
- ✅ Run: backend suite on both engines (fake), fake evals 18/18 on both, live evals 18/18 on the SDK engine, frontend typecheck/build/33 tests.
- ✅ Live (gpt-4.1-mini, SDK engine, autopilot on): demo batch of 8 messages -> 4 auto-approved, 3 for review (anomaly/limit/partial stock; injection; usual item missing), 1 clarification; "lo de siempre" rebuilt from the last order; shortage recovery with a model-written draft whose amounts passed the check (3/3 after fixing the amount parser); a handwritten-style photo read by the vision model; a Spanish voice note transcribed.
- ✅ UI (Chromium): Inbox tab, recovery panel, anomaly and "usual" examples, approved-by in orders, 0 console errors; mobile layout of the inbox.
- ⏳ Not run: Docker build of this branch, Safari/iOS, a real WhatsApp/email webhook (the inbox takes JSON/multipart today), LangSmith with this branch.
- ✅ Merged to `main` (2026-11-27): everything above plus the Agents SDK as the default engine; Docker build verified on the SDK engine (batch of 8 messages: 4 auto-approved, 3 for review, 1 clarification) and the UI flow re-run against the Docker build, 0 console errors.
- Demo video (6 min, Spanish voice and subtitles, recorded live against the Docker build with the real model): `demo-video/demo-wow-es.mp4` (not in git, 22 MB).
