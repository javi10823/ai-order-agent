# Plan: OpenAI Agents SDK engine (no LangGraph, no LangSmith)

Status: **implemented on branch `feat/agents-sdk`** (2026-11-27). See `docs/DECISIONS.md` S-1..S-10 for what was built and what changed from this plan. The text below is the original proposal. Sources checked: the Agents SDK docs on
[human in the loop](https://openai.github.io/openai-agents-python/human_in_the_loop) (tool `needs_approval`, resumable `RunState`).
Sessions and tracing details still need to be confirmed against the docs during Phase 0.

## Recommendation

**Same repo, new branch, both engines behind one interface** (`AGENT_ENGINE=langgraph|openai-agents`).

| Option | Verdict |
|---|---|
| New repo | Duplicates the frontend, domain, evals and docs; the two copies drift. Worst for comparing. |
| Branch that *replaces* LangGraph | Clean, but you lose the working version and the comparison. |
| **Branch, then merge with an engine switch** | Domain, API, UI, evals and seed are shared; only the orchestrator changes. The same 18 evals run against both engines, which is the strongest portfolio evidence. |

Why this is cheap: prices, discounts, stock, dates, policies, persistence, the API contract and the whole UI already live outside `app/agent/`. What changes is `app/agent/` (graph, nodes, tools), `app/tracing.py` and the checkpoint DB.

## Design

Keep the invariant "the LLM interprets, code decides". In the SDK that means the **orchestration is plain Python** and the SDK is used only for the LLM steps:

1. `extractor` Agent: `output_type=ExtractedPurchaseRequest` (structured output, temperature 0).
2. `resolver` Agent: read-only `@function_tool`s (`get_customer`, `search_products`, `check_stock`, `search_policies`). Same tool budget (10 calls / 4 turns per pass) via `max_turns` and a counter in the run context.
3. Validation, pricing, dates, guardrail warnings: unchanged deterministic modules.
4. **Clarification and approval are our own states**, persisted in SQLite (`executions` row: status, proposal, version, conversation). Resuming is a new `Runner.run` with the stored context. No framework checkpoint is needed.

Deliberate choice: do **not** expose `create_order` as a tool with `needs_approval=True`. That works, but it puts a write tool in front of the model, which weakens the strongest claim of this project ("the model has no tool that can write orders"). The approval gate stays in our code (`order_service`, idempotent by `execution_id`, stale proposals → v+1).

SDK features worth using: built-in **tracing** (dashboard at platform.openai.com, replaces LangSmith; we also keep our own `ExecutionEvent` trace for the UI), **input guardrails** as a second layer against injection (the deterministic guard stays authoritative), **Sessions** for the clarification conversation (to confirm), and **handoffs** in Phase 3.

## What we give up (be honest in interviews)

- LangGraph's durable checkpoints and time travel. We replace them with one explicit table; simpler, but we own resume logic and its tests.
- Provider neutrality: the SDK is OpenAI-first (other providers via adapters). LangGraph is more mature for long, branching workflows. For this flow, which is mostly deterministic, the SDK is enough.

## Phases

| Phase | Work | Done when |
|---|---|---|
| 0 | Spike: extractor + one tool + tracing on a throwaway script; confirm Sessions/tracing/`max_turns` behaviour and the checkpoint-free resume | Short note in this file with what was verified |
| 1 | `app/agent_sdk/` implementing the same service interface as today's graph; `AGENT_ENGINE` switch; `executions` table | API contract tests pass unchanged on both engines |
| 2 | Run unit suite + the 18 evals on both engines; compare latency, tokens and failures | 18/18 on the SDK engine (fake and live); comparison table in `docs/EVALUATIONS.md` |
| 3 | WOW features (below), built on handoffs and vision | Demo video |
| 4 | Docs, Docker (`AGENT_ENGINE` env), interview guide: "why two engines" | README updated |

Risks: resume logic bugs (mitigate with the stale/approve/duplicate tests we already have); trace parity for the UI (keep our own event model, map SDK items into it); SDK API still moving (pin the version).

## WOW features (Phase 3)

The current demo handles one tidy message; the saved time per order is small. These make the agent worth having:

1. **Inbox autopilot.** Orders arrive by email/WhatsApp webhook, as text, PDF, photo or voice note. The agent processes them in the background and fills a queue sorted by risk. A written **auto-approve policy** (known customer, in stock, under a limit, matches the agreement) lets safe orders through; humans only see exceptions. The headline metric: "% of orders handled without touching them".
2. **Shortage recovery.** When stock is short, the agent proposes substitutes (similar profile and price), a split shipment with an ETA from an "incoming stock" table, and drafts the reply to the customer in their language, ready to send. A lost sale becomes a recovered one.
3. **Customer memory and anomaly catch.** The agent knows each customer's history: "lo de siempre" works, and it flags "200 boxes of Brazil, usually 20: typo?" or "usually adds Colombia, not included". It prevents expensive mistakes that a human skims over.

All three keep the same rule: the model suggests, code computes, a human (or an explicit written policy) approves.
