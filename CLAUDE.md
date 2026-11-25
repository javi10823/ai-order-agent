# AI Order Agent: working notes

Portfolio proof of concept: free-text purchase request to validated, priced proposal, human approval, then one transactional write. See `README.md`, `PLAN.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` (deviations) and `docs/PROGRESS.md` (what is verified).

## Run and test

```bash
cd backend && uv sync && uv run pytest                          # no network, no key
cd backend && uv run python -m scripts.seed --reset             # known demo data
cd backend && uv run uvicorn app.main:app --port 8000
cd backend && uv run python -m evaluations.run_evals --mode fake
cd frontend && npm install && npm run build && npm run lint && npm test && npm run dev
docker compose up --build                                       # http://localhost:8088
```

## Rules

1. **The LLM interprets, code decides.** Models only extract the request and choose read-only lookups. Identity matching, validation, prices, discounts, stock, dates, state transitions, approval and every write are deterministic code. Never route model output to `create_order`, never take a price, discount, SKU or approval from the model, never add a write tool. The only way to an order is `POST /decision` APPROVE for the current `proposal_id` + `proposal_version`.
2. **Money** is integer cents + `Decimal` (`ROUND_HALF_UP`); discounts are basis points. No floats.
3. **Never commit secrets.** `.env` is git-ignored. Do not read, print, create or edit `backend/.env` or any `.env`; `.env.example` is the only committed template. Before committing: `git grep -nE "sk-[A-Za-z0-9_-]{20,}"`.
4. **`LLM_MODE=fake` is test mode only.** It is a scripted model for the demo UI's eight examples; never use it for real evaluation or present its results as model quality. Same for fake-mode evals: they test the code, not the model.
5. **Do not claim what was not run.** Live-model behaviour (structured output, tool calling, injection resistance) is unverified until `--mode live` has run; docs must say "not run" until then. No invented benchmarks or ROI numbers.
6. Tests use a scripted chat model (`tests/fakes.py`), temp DBs, and a frozen clock (2026-11-25). A change to concurrency, persistence or approval needs a test that fails without it (mutate and check).
7. Do not reset or reseed `backend/data/` while someone's dev server is using it; use temp DBs or another port for checks.
8. Deviations from `PLAN.md` go in `docs/DECISIONS.md`; verified/unverified status goes in `docs/PROGRESS.md` (only mark done what was run).
9. M4 (built): RAG for commercial **policies only** (`search_policies`, `sqlite-vec`, `services/policy_search.py`). Informational: it must never change price, stock, discount, status or approval (a test enforces it). Catalog and customer matching stay deterministic. Fake/no-key mode uses an offline hash embedding (test mode); live embedding quality is unverified. After changing the embedder run `scripts.seed --reembed`.
