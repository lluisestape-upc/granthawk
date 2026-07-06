# GrantHawk — QA Report

Owner: qa-tester. Updated: 2026-07-06.

## Summary

A real pytest suite now guards the demo happy-path and the safety guardrails,
driven entirely through the `run_agent` CLI seam (no Slack, no network, no LLM).
**36 tests, all green, in ~2.5s**, fully deterministic and hermetic.

```
$ ./.venv/Scripts/python.exe -m pytest -q
....................................                                     [100%]
36 passed in 2.54s
```

Run it:

```
PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe -m pytest -q
```

## Test files

| File | Tests | Covers |
|---|---|---|
| `tests/conftest.py` | (fixtures) | Hermetic env: forces DEMO MODE, scrubs `ANTHROPIC_API_KEY`/`RTS_API_KEY`, tmp DB per test, **blocks outbound HTTP**, makes tenacity backoff instant. |
| `tests/test_agent.py` | 12 | (1) demo-mode relevance + ranking + off-topic control; (2) bounded loop / always-terminates; (4) graceful degradation (no key, simulated offline). |
| `tests/test_store.py` | 11 | (7) store units: idempotent init, dedupe, parameterized-query (SQL-injection) proof, status/scope filtering, upcoming-deadline window, draft round-trip, profile focus-area JSON round-trip; (3) persistence + dedupe **through the agent pipeline**. |
| `tests/test_slack_renderers.py` | 10 | (5) Slack seam: `_extract_grants`/`_extract_draft` on real events, `grant_card_blocks()`/`_draft_blocks()` valid Block Kit, draft-button value pack/unpack + 2000-char cap. |
| `tests/test_workspace_grounding.py` | 5 | (6) RTS workspace evidence surfaces in `fit_reason` AND draft markdown (the differentiator). |

Total: **36 tests.**

## What each demo-critical guard asserts

- **Relevance (make-or-break):** youth-digital-literacy profile → 6 cards, top
  fit **93/100**, scores strictly descending `[93, 88, 79, 75, 75, 62]`; an
  off-topic (marine-vet) profile scores **≤ 20** on the same grants, with a
  ≥40-point gap between on- and off-mission. Top card is topically on-mission
  (title contains digital/youth/literacy/computing), not just numerically high.
- **Bounded loop:** `max_iterations=2` → ≤2 scored cards; cap `0` floored to 1;
  every run ends on exactly one terminal `done` event (render contract).
- **Persistence + dedupe:** first scan records N new grants; identical re-scan
  dedupes to **0 new** with the row count unchanged; cards carry real DB
  `grant_id`s; drafting persists the draft and flips status to `drafted`.
- **Graceful degradation:** no `ANTHROPIC_API_KEY` → stub scorer/drafter (cards +
  a full 5-section draft, self-labelled "LLM disabled"/"stub scorer"); a
  simulated Grants.gov outage (httpx raising) falls back to curated fixtures with
  **no `error` event** surfaced.
- **Slack seam:** real `grant_card`/`draft` events flow through the renderers;
  `grant_id` normalizes to a stable `id`; Block Kit is a list of dict blocks with
  `section` + `actions`; the draft button value JSON round-trips and stays ≤2000
  chars even with giant fields.
- **Grounding:** `fit_reason` cites `workspace-history overlap` + a quoted
  `workspace evidence:` snippet; the draft markdown reuses the org's **real**
  fixture evidence (e.g. "Code Club", "240", "digital divide", "BrightPath").

## Product bugs found

**None.** The pipeline behaves to contract on every path tested. No product code
was modified.

## DEMO-RISK callouts

Tests pass, but these could still bite a **live** demo:

1. **`enrich_grant` makes a live Grants.gov call per grant — even in DEMO MODE.**
   `GRANTHAWK_DEMO_MODE=1` makes *discovery* deterministic (curated fixtures),
   but the agent still calls `grant_sources action="enrich"` for every grant,
   which hits live `api.grants.gov` (~1s each, with tenacity retries). Measured:
   the headless demo pipeline spent **~5s in enrichment** with the network up. On
   a flaky venue network the tenacity backoff (`stop_after_attempt(2)`,
   `wait_exponential(0.5..3)`) can stall the on-camera scan for several seconds
   before falling back. It *does* degrade correctly (fixture enrichment), so it
   won't crash — but it's latency + a live-network dependency on the happy-path.
   *Mitigation to consider:* short-circuit `enrich_grant` (and its Grants.gov
   call) when `GRANTHAWK_DEMO_MODE=1`, mirroring how discovery already does.
   *(Owner: agent-mcp-engineer. Not a bug — a demo-latency risk.)*

2. **RTS is fixtures-only until a real token is provided.** With no `RTS_API_KEY`,
   grounding always uses the bundled `workspace_context.json`. That's correct and
   on-mission, but the "RTS actually ran" proof on camera requires a live token +
   a sandbox seeded with real channel history (per `docs/RTS_MCP_SPEC.md`). Until
   then, the RTS live path (`_rts_request`/`_map_rts_record`) is **unexercised by
   any test** because it needs a token; the response-mapping still carries a
   `TODO(O-1)` for the confirmed Slack schema. Confirm the live path end-to-end
   before recording.

3. **LLM path is untested (by design) and nondeterministic.** With a real
   `ANTHROPIC_API_KEY`, fit scores and drafts come from Claude — different
   wording/scores per run, plus network latency and the small chance of a refusal
   or timeout. The suite only exercises the deterministic stub path. For the demo,
   decide deliberately: stub (deterministic, clearly labelled) vs. live Claude
   (impressive prose, variable). If live, do a dry run right before recording and
   have the stub as a fallback (it already engages automatically on any failure).

4. **Latency stacks with `max_iterations`.** Default cap is 6; each grant =
   enrich (live) + RTS + score (+ a Claude call if keyed). With live enrichment
   and live scoring, a 6-grant scan could take 10-20s+ on camera. Consider a
   smaller demo cap (e.g. 3-4) or demo-mode short-circuits to keep the scan snappy.

5. **First-run WAL files.** `store` uses `PRAGMA journal_mode=WAL`, so a fresh DB
   spawns `-wal`/`-shm` sidecar files next to `granthawk.db`. Harmless, but don't
   be surprised by them in the demo directory; delete the DB for a clean re-run.

## Notes on test determinism (how the suite stays fast + honest)

- `conftest.deterministic_env` (autouse) forces `GRANTHAWK_DEMO_MODE=1`, removes
  any real `ANTHROPIC_API_KEY`/`RTS_API_KEY` from the environment (so a
  developer's `.env` can't taint a run or spend tokens), and points the DB at a
  per-test `tmp_path` file.
- Outbound HTTP is blocked (`httpx.post` raises), so **no test depends on
  Grants.gov or Slack being reachable**; the tools' fixture fallbacks engage.
- tenacity's retry backoff is made instant (`time.sleep` no-op) so retry
  *behavior* is unchanged but the wall-clock cost is removed (85s → 2.5s).
- The one outage test re-patches `httpx.post` explicitly to assert the *live*
  discovery path degrades to fixtures.
