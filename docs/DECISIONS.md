# GrantHawk — Architecture Decisions

Append-only log of non-obvious decisions and their rationale. New decisions get a
new `## ADR-NNN` block. When an engineer adds a scope/event/dependency/schema
change, record it here.

---

## ADR-001 — Product: GrantHawk, Track "Agent for Good"
**Decision:** Build GrantHawk, a Slack grant-finder/drafter for small nonprofits;
submit under **Agent for Good**.
**Rationale:** Agent for Good is the least-crowded track and gives a concrete,
specific impact story (a 2-person nonprofit lands a first-draft application hours
after a grant opens). Fit + impact + polish beat raw ambition. Avoids the
"Organizations" track's 5-active-workspace production bar, infeasible in 8 days.

## ADR-002 — Stack: Slack Bolt for Python + Socket Mode + Anthropic + SQLite
**Decision:** Bolt for Python, Socket Mode for local dev, Anthropic API
(`claude-sonnet-5` default, `claude-opus-4-8` only where reasoning earns it),
SQLite for storage.
**Rationale:** Matches the team's charter defaults and skills. Socket Mode needs no
public URL for the demo. SQLite = zero infra, so the happy-path runs with nothing
but env keys. Postgres migration path preserved by routing all DB access through
`store.py`.

## ADR-003 — Use all three judged capabilities, mapped to distinct modules
**Decision:** RTS API → `tools/rts_search.py`; MCP server+client →
`tools/grant_sources_mcp.py`; Slack AI/surface → `slack_app.py` (+ Claude drafting
in `tools/drafting.py`).
**Rationale:** The rules require ≥1 of {Slack AI, MCP, RTS}; the charter prefers
MCP + Slack AI as the showcase. Using all three — each on the demo happy-path —
maximizes the "tech actually used" score. Judges verify tech is real, so each must
appear visibly on screen. One capability per module keeps ownership clean.

## ADR-004 — The agent brain is Slack-decoupled behind `run_agent`
**Decision:** All reasoning lives in `agent.run_agent(user_msg, thread_context)
-> Iterator[AgentUpdate]`. `slack_app.py` is pure Slack I/O; `cli.py` drives the
same function without Slack.
**Rationale:** Enables fast iteration and hermetic testing without Slack tokens
(charter requirement). Gives a single, stable integration seam so SPE and AME build
in parallel and merge cleanly. QA tests the brain through the CLI.

## ADR-005 — Bounded agent loop (hard iteration + token cap)
**Decision:** `run_agent` caps iterations at `config.max_iterations` (default 6, env
`GRANTHAWK_MAX_ITERATIONS`) and caps output tokens per call. Every tool call/result
is logged.
**Rationale:** Hackathon hard rule: no unbounded loops. A cap bounds cost and
latency and keeps the loop debuggable/deterministic for the demo.

## ADR-006 — Secrets only via env/config.py; nothing hardcoded
**Decision:** `config.py` is the sole reader of `os.environ`. `.env` is
git-ignored; `.env.example` documents required keys.
**Rationale:** Hard rule + basic security. Single source of config truth simplifies
the CLI-vs-Slack split (CLI needs only Anthropic + RTS keys, not Slack tokens).

## ADR-007 — Graceful degradation on every external call
**Decision:** RTS, MCP, and Claude calls each get a timeout + retry-with-backoff
(httpx + tenacity) and a defined fallback (e.g. RTS failure → agent reports "no
fresh grants" rather than crashing).
**Rationale:** The live demo must survive a flaky network. Protecting the
happy-path outranks feature breadth.

## ADR-008 — SQLite schema first cut
**Decision:** Three tables — `profiles`, `grants` (dedupe on `source+ext_id`,
lifecycle `status`), `drafts`. Defined in `store.py::SCHEMA`.
**Rationale:** Minimal schema that supports the full happy-path (profile → scan →
score → card → draft → reminder). Kept narrow so it can migrate to Postgres cleanly.

## ADR-009 — Slack surface: manifest scopes + run_agent data contract
**Decision:** `slack_app.py` implements two slash commands (`/grant-profile`
modal → `store.upsert_profile`; `/grant-scan` → `run_agent` → Block Kit cards),
a `draft_grant` button action (→ `run_agent` draft posted in-thread), and
deadline reminders via `chat.scheduleMessage` (fires `deadline − 3 days`, wired
into card posting). Bot scopes: `commands`, `chat:write`, `chat:write.public`,
`channels:read`, `groups:read`, `users:read`, `im:write`. It consumes the agent
stream by reading `AgentUpdate.data` payloads of shape
`{"type":"grant"|"grants"|"draft", ...}` (documented in the `slack_app.py`
module docstring); any other update is streamed as progress text.
**Rationale:** Keeps scopes minimal but sufficient for cards, drafts, DMs, and
scheduled reminders. `chat.scheduleMessage` needs no scope beyond `chat:write`.
A typed `data` contract on the existing `AgentUpdate` seam lets SPE render cards
without agent.py knowing anything about Slack, and tells AME exactly what to emit.

---

## ADR-010 — Two new Slack surfaces: App Home tab + Assistant (AI) pane
**Decision:** Add two surfaces to `slack_app.py` without disturbing the existing
handlers or Block Kit styling:
1. **App Home tab** — subscribe to `app_home_opened`; on open, `views.publish` a
   Home view (`build_home_view(cfg, workspace_id, user_id)`) showing the mission
   profile (or a "Set up your profile" prompt + modal button), tracked grants
   (top ~8 by fit via `_fit_emoji`), and deadlines in the next 30 days
   (`list_upcoming_deadlines(within_days=30)`). Action buttons "🔍 Scan now"
   (reuses the `/grant-scan` path via a shared `_run_scan`, run async on a thread)
   and "✏️ Edit profile" (reuses `_profile_modal_view` / `CALLBACK_PROFILE_MODAL`).
2. **Slack Assistant pane** — wired via Bolt for Python's `Assistant` middleware
   (`slack_bolt` 1.29.0, `app.assistant(...)`). On thread start: welcome + 3
   suggested prompts. On user message: `set_status("is searching…")`, call
   `run_agent` with a profile-derived `thread_context`, stream grant cards
   (`grant_card_blocks`) and drafts (`_draft_blocks`) into the thread. Falls back
   to raw `assistant_thread_started` + `assistant.threads.setSuggestedPrompts` /
   `setStatus` handlers if a future build lacks the `Assistant` helper.

**Manifest changes:** `features.app_home.home_tab_enabled: true` (Messages tab
kept); `features.assistant_view` (description + 3 suggested prompts — Bolt's
`Assistant` helper implements the `assistant_view` experience). Added bot scopes
`assistant:write` (suggested prompts / status / thread title) and `im:history`
(receive `message.im` in the Assistant thread). Added bot events
`app_home_opened`, `assistant_thread_started`, `assistant_thread_context_changed`
(`message.im` already present).
**Rationale:** The Home tab gives a persistent, at-a-glance dashboard and a
zero-friction entry point; the Assistant pane makes GrantHawk a first-class Slack
AI agent (a judged "Slack AI capability"). Both reuse the existing helpers and the
`run_agent` seam, so agent.py stays Slack-agnostic. Scopes kept minimal
(`assistant:write` is auto-added when the agent feature is enabled; `im:history`
is the documented requirement for `message.im`).

---

## Open decisions for the human orchestrator
- **O-1 RTS provider + endpoint.** Confirm the exact RTS API (base URL, auth
  header, response shape) so `rts_search.py` targets the real contract. `RTS_API_BASE_URL`
  is currently blank in `.env.example`.
- **O-2 MCP grant source.** Use an existing public grants MCP server, or build our
  own small one over a grants dataset/API (e.g. Grants.gov)? Affects AME's Day-5 scope.
- **O-3 Slack AI features.** Which specific Slack AI capability do we surface vs.
  falling back to direct Claude calls? Depends on sandbox feature availability.
- **O-4 Hosting.** Socket Mode covers the demo. Do we also stand up a hosted deploy
  (Render/Fly) for credibility, or keep it local-only for the 8-day sprint?
