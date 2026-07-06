# Slack Agent Builder Challenge — Engineering Team Workspace

Building a submission for the **Slack Agent Builder Challenge** (Salesforce / Devpost).

## The competition (facts)
- **Deadline:** 14 Jul 2026, 02:00 GMT+2. (~8-day sprint from 05 Jul 2026.)
- **Prize:** $42,000 cash pool + Dreamforce 2026 trip + feature.
- **Team:** up to 4 people. **Uses the local agent team below as the build force.**
- **Must use ≥1 of:** Slack AI capabilities · MCP server integration · Real-Time Search (RTS) API.
- **Tracks (pick ≥1):**
  - *New Slack Agent* — automate workflows / surface insights in Slack.
  - *Slack Agent for Good* — real-world social impact (accessibility, education, sustainability, public health, nonprofit). **Usually the least crowded track.**
  - *Slack Agent for Organizations* — ship to Slack Marketplace, installed in 5 active workspaces, production deploy. **Highest bar — avoid for an 8-day sprint unless we commit early.**
- **Deliverables:** text description · ~3-min demo video · architecture diagram · Slack dev sandbox URL (grant access to `slackhack@salesforce.com` and `testing@devpost.com`).

## How we win (strategy)
Fit + impact + polish beat raw ambition. A focused, genuinely useful agent with a flawless
3-minute demo outscores a broad, flaky one. Protect the demo happy-path above all.

## The engineering team (Claude Code subagents in `.claude/agents/`)
- **tech-lead** — orchestrator/architect. Start here for any multi-part work.
- **slack-platform-engineer** — Slack surface: manifest, Bolt, events, Block Kit, Slack AI.
- **agent-mcp-engineer** — agent loop, tool use, MCP, RTS API.
- **backend-engineer** — services, storage, deploy.
- **qa-tester** — tests + demo happy-path guardian.
- **code-reviewer** — pre-merge review.
- **demo-producer** — demo script, architecture diagram, submission text.

### How to run the team
Ask the **tech-lead** to plan a goal; it decomposes and delegates to the specialists via the
Agent tool. Or invoke a specialist directly for a scoped task. Keep a TodoWrite plan running.

## Default stack
Slack **Bolt for Python** (Socket Mode for local dev) · Anthropic API (Claude) for the agent
(`claude-sonnet-5` default, `claude-opus-4-8` for heavy reasoning) · SQLite → Postgres · MCP for
external tools. Secrets in env vars only; see `.env.example` once created.

## Conventions
- Architecture decisions → `docs/DECISIONS.md`. Demo happy-path → `docs/DEMO_SCRIPT.md`.
- The agent brain must be runnable via a CLI harness WITHOUT Slack, for fast iteration.
- No secrets in code. No unbounded agent loops. `ack()` Slack events within 3s.

## Project: GrantHawk (chosen 2026-07-05)
**Track:** Agent for Good · **Star tech:** Real-Time Search (RTS) API + MCP + Slack AI.

A Slack agent for small nonprofits that can't afford grant writers. It stores the org's
**mission profile**, uses the **RTS API** to catch newly-opened grant opportunities, scores
each for fit against the mission (Claude), and drafts an application skeleton — all inside
Slack. Deadlines tracked with reminders.

**MVP happy-path (protect this):**
1. `/grant-profile` → modal to set org mission, focus areas, budget range, geography.
2. Agent searches (RTS) for fresh grants, scores fit, posts Block Kit cards to a channel
   (title, funder, amount, deadline, fit score + why).
3. "Draft application" button → Claude drafts a tailored skeleton in-thread.
4. Deadline reminders via scheduled Slack messages.

**Impact statement (concrete):** a 2-person nonprofit finds a matching grant hours after it
opens and walks away with a first-draft application — work that used to need a paid grant writer.

## Status
Project chosen: **GrantHawk**. Code: **FEATURE-COMPLETE** (core pipeline, Slack surface incl.
Home tab + Assistant pane, MCP discovery + RTS grounding + Claude drafting, demo mode, seed +
digest scripts, 36 tests green, code-reviewed). Design assets DONE (brand, arch SVG, video
graphics, landing prop, persona art). Persona = **Riverside Reading Room**.
Remaining = user-side: Slack sandbox + tokens + seed → live RTS; record 3-min demo; Devpost
submission + judge access; generate raster images from assets/PROMPTS.md.
