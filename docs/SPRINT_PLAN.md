# GrantHawk — 8-Day Sprint Plan (05 → 13 Jul 2026, submit 14 Jul)

**North star:** a flawless 3-minute demo of the happy-path. Breadth loses to a
focused, real, polished agent. The vertical slice is **end-to-end by Day 3**, then
we harden and beautify.

**Owners:** `slack-platform-engineer` (SPE), `agent-mcp-engineer` (AME),
`backend-engineer` (BE), `qa-tester` (QA), `demo-producer` (DP). code-reviewer
reviews every merge.

**Legend — "demo checkpoint"** = the concrete thing that must work when the day ends.

---

## Day 1 — Sun 05 Jul — Skeleton + contracts frozen
- **Goal:** repo skeleton, module boundaries, and the `run_agent` / `store` /
  tool-schema interfaces locked so everyone can build in parallel. (This doc set.)
- **Owners:** tech-lead (done); BE stubs `config.py` + `store.py` schema; AME
  confirms Anthropic model IDs + tool-use shape via the claude-api reference.
- **Demo checkpoint:** `pytest` runs; `test_import_smoke` passes; `python -m granthawk.cli`
  prints help (even if subcommands are stubs).

## Day 2 — Mon 06 Jul — Two rails in parallel: store + one real tool
- **Goal:** persistence works; **RTS** returns real fresh grants from the CLI.
- **Owners:** BE implements `store.py` (profiles, grants, drafts CRUD + dedupe).
  AME implements `tools/rts_search.find_grants` against the live RTS API with
  timeout/retry.
- **Demo checkpoint:** `python -m granthawk.cli search --mission "..."` prints real
  grant listings pulled from RTS; rows land in SQLite.

## Day 3 — Tue 07 Jul — ★ VERTICAL SLICE END-TO-END ★
- **Goal:** the whole spine works in Slack, thin but real. **This is the milestone
  the sprint is front-loaded to hit.**
- **Owners:** AME closes the agent loop (`run_agent`: RTS → Claude fit-score →
  return cards) with the iteration cap. SPE wires the Bolt app: `/grant-scan`
  triggers `run_agent` and posts Block Kit grant cards to a channel. BE ensures
  scan results persist. QA scripts the happy-path checklist.
- **Demo checkpoint (the slice):** In a Slack sandbox, `/grant-scan` →
  GrantHawk posts at least one **Block Kit grant card** (title, funder, amount,
  deadline, fit score + why) sourced from **RTS** and scored by **Claude**. See
  the slice definition at the bottom.

## Day 4 — Wed 08 Jul — Profile modal + drafting button
- **Goal:** the two remaining happy-path interactions.
- **Owners:** SPE builds `/grant-profile` modal → `store.upsert_profile`, and the
  **Draft application** button. AME implements `tools/drafting.draft_application`.
- **Demo checkpoint:** set a profile via the modal; press **Draft application** on a
  card → Claude posts a tailored draft skeleton **in-thread**.

## Day 5 — Thu 09 Jul — MCP capability + deadline reminders
- **Goal:** land the MCP showcase and the deadline loop.
- **Owners:** AME stands up the grant-source **MCP server** + wires the client into
  the agent (enrichment / eligibility). SPE schedules Slack deadline reminders.
- **Demo checkpoint:** a card shows MCP-enriched detail (e.g. eligibility note); a
  scheduled reminder fires for a grant deadline. All three judged techs now visible.

## Day 6 — Fri 10 Jul — Harden the happy-path
- **Goal:** make the demo bulletproof; kill nondeterminism and latency risks.
- **Owners:** QA runs the full happy-path, files demo-risk defects; AME/SPE/BE fix.
  BE adds graceful degradation (RTS/MCP/Claude fallbacks), timeouts, retries.
- **Demo checkpoint:** QA signs off: happy-path passes 3× in a row, no manual fixups,
  survives a simulated flaky network.

## Day 7 — Sat 11 Jul — Polish + seed data + dry-run
- **Goal:** visual polish and a rehearsed run on realistic seed data.
- **Owners:** SPE polishes Block Kit layout/copy; DP does a full dry-run recording
  and drafts `docs/DEMO_SCRIPT.md`; BE prepares a reproducible seed/demo workspace.
- **Demo checkpoint:** DP records a rough end-to-end take that already fits ~3 min.

## Day 8 — Sun 12 Jul → buffer Mon 13 Jul — Record + write submission
- **Goal:** final assets. (12 Jul record; 13 Jul buffer for re-record/fixes.)
- **Owners:** DP records the final 3-min video, exports the architecture image from
  `docs/ARCHITECTURE.md`, writes `docs/SUBMISSION.md` (what it does, tech used,
  track = Agent for Good, concrete impact). SPE grants sandbox access to
  `slackhack@salesforce.com` and `testing@devpost.com`. QA does final happy-path pass.
- **Demo checkpoint:** submission package complete: text + video + diagram + sandbox URL.

## 14 Jul — SUBMIT (deadline 02:00 GMT+2). Submit with buffer, not at the wire.

---

## The Day-3 vertical slice — definition of done

> **A user types `/grant-scan` in the Slack sandbox and GrantHawk posts a Block Kit
> grant card for a real grant found via the RTS API and fit-scored by Claude —
> persisted in SQLite.**

Concretely, all true at once:
1. `/grant-scan` is registered and `ack()`s within 3s (SPE / `slack_app.py`).
2. `run_agent` runs the bounded loop, calls **RTS** `find_grants`, gets ≥1 fresh
   grant (AME / `agent.py` + `tools/rts_search.py`).
3. Claude scores fit → `fit_score` + `fit_reason` (AME).
4. Grant persisted via `store.insert_grant` (BE / `store.py`).
5. A **Block Kit card** (title, funder, amount, deadline, fit score + why) is posted
   to the channel (SPE).
6. The same path runs headless via `python -m granthawk.cli search` (AME / QA).

Not required for the slice (comes later): profile modal, drafting button, MCP
enrichment, reminders, polish. Get the spine breathing first.
