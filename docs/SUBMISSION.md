# GrantHawk — Devpost Submission

**Track:** Slack Agent for Good
**Challenge:** Slack Agent Builder Challenge (Salesforce / Devpost)

GrantHawk is a grant-writing teammate that lives inside Slack for small nonprofits that can't
afford a dedicated grant writer. It learns the org's mission, watches for newly-opened grants,
scores each for fit against what the org *actually does* — grounded in the org's own Slack
history — and drafts a tailored first application on one click. All three showcase technologies
are implemented and exercised on the demo happy-path.

---

## What it does

You tell GrantHawk who you are once. From then on it does the first 80% of the grant work every
time a matching opportunity opens.

- **Mission profile, set once** — `/grant-profile` opens a Slack modal (organization, mission,
  focus areas, budget range, geography). Stored and reused for every scan and draft.
- **App Home tab** — a dashboard inside Slack: your mission profile, your **tracked grants**
  (ranked by fit), and your **upcoming deadlines** (next 30 days), with **🔍 Scan now** and
  **✏️ Edit profile** buttons. GrantHawk's whole state at a glance, no external site.
- **Catch fresh grants** — `/grant-scan` (or the Home button) discovers newly-opened grant
  opportunities and posts them as **Block Kit cards**, best-fit first: title, funder, amount,
  deadline, a fit score (0–100), and a **"Why it fits"** line.
- **Fit scoring grounded in your reality** — each grant is scored against your mission *and your
  org's own Slack workspace history* (past programs, impact numbers, prior applications). A grant
  that matches what you actually do scores higher, and the score's reasoning cites your own
  evidence — so you get the few grants worth your time, not a firehose.
- **One-click first draft** — the **Draft application** button generates a tailored application
  skeleton in-thread (Summary · Organizational Fit · Project Plan · Budget Justification ·
  Expected Outcomes), written in your voice and reusing your real numbers.
- **Slack Assistant pane** — GrantHawk is a first-class Slack assistant: open the AI pane and it
  greets you with suggested prompts (*Find matching grants · Upcoming deadlines · Draft an
  application*) and answers natively with a live "is searching…" status.
- **Deadline reminders** — every posted grant's deadline is tracked and a reminder is scheduled
  as a Slack message so nothing lapses.

The whole loop — discover, triage, draft, track — happens where the team already works. No new
dashboard, no new login.

---

## How we built it

GrantHawk is a **Slack Bolt (Python)** app in Socket Mode driving a bounded **Anthropic Claude**
agent loop. The agent brain (`agent.py`) is fully decoupled from Slack and also runs from a CLI
harness for fast, headless iteration. Persistence is **SQLite** (clean path to Postgres); secrets
are environment-only. All three required capabilities are implemented and shown working on screen.

**Real-Time Search (RTS) API — grounds every score and draft in the org's own reality.**
This is GrantHawk's differentiator. Slack's RTS API (`assistant.search.context`) searches the
organization's *own* Slack workspace — its messages, files, and threads — permission-aware. We use
it to pull the nonprofit's real history (mission language, past-program recaps, impact numbers, a
prior application) and feed that as first-class evidence into two places: **fit-scoring** (a grant
aligned with what the org actually does scores higher, and the "Why it fits" line quotes the real
evidence) and **drafting** (the application is written in the org's authentic voice, reusing their
real outcomes). Implemented in `tools/rts_search.py` as a clean adapter: the live path calls
`assistant.search.context` with the configured token and RTS scopes; with no token it falls back
to bundled workspace fixtures (the same numbers as the live seed) so the pipeline and demo run
headless. A `scripts/seed_workspace.py` seeder posts the org's history into the sandbox so RTS has
real content to index on camera — the on-screen proof RTS actually ran.

**MCP server integration — our Grants.gov server for discovery, enrichment, and eligibility.**
GrantHawk stands up its **own MCP server** over **Grants.gov** (a real public federal API), in
`tools/grant_sources_mcp.py`. It exposes three MCP tools — `find_grants` (discover fresh
opportunities), `enrich_grant` (funder context + related listings), `eligibility_check` (a
pass/fail verdict for a profile against a grant) — over a stdio MCP `Server` so any MCP client,
including Claude, can call them; the agent loop also calls the same functions in-process for demo
resilience. Discovery maps the org's focus areas to Grants.gov funding-category codes and
relevance-ranks the results. This is a distinct job from RTS: **MCP discovers external grants; RTS
grounds them in the org's internal history.**

**Slack AI / Claude — the judgment that used to require a human grant writer.**
Claude does the two things a grant writer does: *reading* each opportunity against the org's
mission + workspace evidence to score fit with a stated reason (so the nonprofit can trust or
override it), and *writing* the tailored first-draft application. This is surfaced natively across
the Slack AI surface — the **Assistant pane** (Bolt's `Assistant` middleware: suggested prompts,
streaming status, threaded answers), Block Kit cards, the `/grant-profile` modal, in-thread
drafting, and scheduled reminders. Scoring uses `claude-sonnet-5`; the agent degrades to a
deterministic, clearly-labelled stub if no key is present so the pipeline never blocks.

**Safety & reliability.** The agent loop is hard-capped on iterations and output tokens (no
unbounded loops). Slack handlers `ack()` within 3 seconds and do slow work async. Every external
call (RTS, Grants.gov/MCP, Claude) has a timeout, retry, and a defined fallback, so a flaky venue
network can't break the live demo. A **demo mode** (`GRANTHAWK_DEMO_MODE=1`) forces a curated,
on-mission grant set so discovery is deterministic and impressive on camera regardless of network.
Supporting tooling: `scripts/seed_workspace.py` (seed the sandbox for RTS) and
`scripts/deadline_digest.py` (a digest of upcoming deadlines). A 36-test pytest suite guards the
happy-path and the safety guardrails, fully deterministic and hermetic (no network, no LLM, no
Slack) via the CLI seam.

Flow, end to end:
`Slack (Home tab / slash command / Assistant pane)` → `Bolt app` → bounded `Claude agent loop` →
`Grants.gov MCP` (discover) → `RTS` (ground in workspace history) → `Claude` (fit-score + why) →
`Block Kit cards` → `Draft application` (Claude, grounded) → scheduled deadline reminders.

---

## Agent for Good — impact

**Meet the Riverside Reading Room.**

Riverside Reading Room is the kind of nonprofit GrantHawk is built for: a two-and-a-half-person
literacy organization closing the digital divide for rural kids ages 6–12. **Maria** is Program
Director and founder — she runs the vision, tutors students, and manages operations.
**Devon Miller** handles logistics and grant monitoring, half-time. They're a registered 501(c)(3),
four years running, on an annual budget under $180,000. They serve **240 kids across 6 rural
schools**, and their prior **$40,000 Digital Bridges Fund** award helped them reach **1,900
students over three years with an 84% completion rate**.

Grants are how an org like Riverside grows — a ~$25,000 grant is a second dedicated tutor and 40
more kids. But finding and writing grants is a full job, and Riverside can't afford a grant writer
($50–$120/hour). So the work falls on Maria at 10pm, between tutoring and everything else. She
checks a couple of sites when she remembers; she misses deadlines she never saw. **Twice she has
found the perfect grant — after it closed.** And when she does start an application, the blank page
eats a weekend that should have gone to the kids.

**Before GrantHawk:** grant discovery is luck plus late nights. Most opportunities are never seen;
of the few that are, the deadline usually beats the draft.

**After GrantHawk:** Maria set Riverside's mission profile once. Now, when the **Rural Youth
Digital Literacy & Coding Fund** (U.S. Department of Education, $25,000–$75,000) opens, GrantHawk
has already scored it **93/100** — and the "Why it fits" line quotes Riverside's *own* Slack
history: their 501(c)(3) status, their "digital divide" mission, the 240 kids they serve. Maria
taps **Draft application**; by the time her coffee cools she has a tailored skeleton that already
argues her case with her real numbers — the $40k she's delivered on, the 84% completion rate — to
refine instead of invent. The deadline is tracked; GrantHawk will remind her. The weekend stays
with the kids. The work that used to need a grant writer she never had happens before the coffee
gets cold.

**The scale.** There are roughly **1.5 million** registered nonprofits in the US, and the large
majority are small — most run on well under $500k a year, and a very large share have few or no
full-time staff. For nearly all of them a professional grant writer is out of reach, yet grants
are exactly how they'd grow. GrantHawk hands that missing teammate to every one of them, inside
the Slack they already use. Multiply "one more grant a year, found in time" across even a fraction
of those organizations and it's thousands of programs that reach kids, feed people, and keep the
lights on — funded by money that was always there, just never found in time.

---

## What's next

- **Live RTS at scale.** Ship the confirmed `assistant.search.context` response mapping and
  broaden grounding across more channel and content types as sandboxes come online.
- **More opportunity sources.** Extend the MCP server beyond Grants.gov to foundation and state
  portals, with de-duplication across sources.
- **Learning from outcomes.** Let orgs mark grants applied/won/lost and feed that back so
  fit-scoring sharpens per-org over time.
- **Collaborative drafting.** Multiple teammates iterating on a draft in-thread with section
  ownership and a lightweight review/approve step before submission.
- **Post-award reporting.** Track not just application deadlines but post-award reporting
  deadlines — the compliance work that trips up small orgs after they win.
- **Marketplace-ready.** Harden multi-workspace install and org-level settings toward a Slack
  Marketplace listing, so any small nonprofit can add GrantHawk in one click.
