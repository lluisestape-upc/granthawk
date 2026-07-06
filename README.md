<p align="center">
  <img src="assets/brand/granthawk_logo.png" width="140" alt="GrantHawk logo" />
</p>

<h1 align="center">GrantHawk</h1>

<p align="center"><strong>Grants, found and drafted — in Slack.</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/track-Agent%20for%20Good-00A271" alt="Agent for Good" />
  <img src="https://img.shields.io/badge/Slack-Bolt%20for%20Python-4A154B?logo=slack&logoColor=white" alt="Slack Bolt" />
  <img src="https://img.shields.io/badge/python-3.11%2B-03325E?logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/tests-36%20passing-2ea44f" alt="36 tests passing" />
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license" />
</p>

GrantHawk is a Slack agent for small nonprofits that can't afford a grant writer. It
**discovers** newly-opened grants, **grounds** each one in your organization's own Slack
history, **scores** it for fit, and **drafts** a tailored application — all inside Slack.

Built for the [Slack Agent Builder Challenge](https://slackhack.devpost.com/) (Salesforce /
Devpost), **Agent for Good** track. Showcases the **Real-Time Search (RTS) API**, an **MCP
server**, and **Slack AI / Claude**.

> **The impact:** a 2.5-person nonprofit finds a matching grant the morning it opens and walks
> away with a first-draft application before the coffee cools — work that used to need a paid
> grant writer they could never afford.

<p align="center">
  <img src="assets/granthawk_ui_mockup.png" width="640" alt="GrantHawk grant card in Slack" />
</p>

## What it does

- **`/grant-profile`** — set your mission, focus areas, budget range, and geography.
- **`/grant-scan`** — discovers fresh grants, scores each for fit (0–100), and posts Block Kit
  cards with the funder, amount, deadline, and a plain-language *why it fits*.
- **Draft application** button — generates a tailored application skeleton in-thread, written in
  your nonprofit's own voice using your real past programs and outcomes.
- **App Home tab** — your profile, tracked grants, and upcoming deadlines at a glance.
- **Assistant pane** — GrantHawk as a first-class Slack AI agent with suggested prompts.
- **Deadline reminders** — scheduled Slack messages so a close date never sneaks up.

## How it works

`discover → ground → score → draft`, with each of the three showcase technologies doing a
distinct job:

| Stage | Technology | What it does |
|---|---|---|
| **Discover** | **MCP server** (our own, over [Grants.gov](https://grants.gov)) | finds newly-opened grants matching your focus areas |
| **Ground** | **Real-Time Search API** (`assistant.search.context`) | searches your **own Slack workspace** for past programs, impact numbers, and prior applications |
| **Score + draft** | **Slack AI / Claude** | scores fit using that evidence and drafts the application in your voice |

RTS is not a web search — it grounds the agent in *your* workspace's real history, which is what
makes the fit reasons and drafts specific instead of generic.

<p align="center">
  <img src="assets/granthawk_architecture_visual.png" width="720" alt="GrantHawk architecture" />
</p>

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
[docs/RTS_MCP_SPEC.md](docs/RTS_MCP_SPEC.md) for the full design.

## Quickstart (no Slack needed)

Demo mode runs the whole pipeline offline and deterministically — the fastest way to see it work:

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate     |  macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt

GRANTHAWK_DEMO_MODE=1 python -m granthawk.cli search --demo
```

You'll get ranked grant cards (top match ~93/100) and a drafted application, grounded in the
demo nonprofit's Slack history — no API keys, no network. Add `ANTHROPIC_API_KEY` for
natural-language scoring and drafts.

## Run against a Slack workspace

Socket Mode — no public URL required. Full walkthrough in
[docs/SANDBOX_SETUP.md](docs/SANDBOX_SETUP.md):

```bash
python -m granthawk.slack_app
```

Then in Slack: `/grant-profile` → `/grant-scan` → press **Draft application** on a card.
Seed realistic workspace history for RTS with one command:

```bash
python scripts/seed_workspace.py --channel C0XXXXXXX     # --dry-run to preview offline
python scripts/deadline_digest.py --within 30            # "grants closing soon" digest
```

## Tests

```bash
pytest        # 36 tests, hermetic (forces demo mode, no network, no token spend)
```

## Project layout

```
src/granthawk/
  slack_app.py                Bolt entrypoint — slash commands, Home tab, Assistant, cards
  agent.py                    bounded agent loop (run_agent)
  tools/grant_sources_mcp.py  MCP server + client (Grants.gov discovery / enrich / eligibility)
  tools/rts_search.py         Real-Time Search — Slack workspace grounding
  tools/drafting.py           Claude application drafting
  store.py                    SQLite persistence (profiles, grants, drafts)
  config.py · cli.py          env config · no-Slack CLI harness
manifest.yaml                 Slack app manifest
scripts/                      seed_workspace.py · deadline_digest.py
tests/                        pytest suite (36)
docs/                         ARCHITECTURE · RTS_MCP_SPEC · DEMO_SCRIPT · SUBMISSION · SANDBOX_SETUP
```

## Safety

No secrets in code — env only, `.env` git-ignored. The agent loop is bounded (iteration +
token budget). Every external call has timeouts, retries, and a graceful fallback, so the live
demo survives a flaky network. In `GRANTHAWK_DEMO_MODE=1` the happy path makes zero network calls.

## Built by an autonomous agent team

GrantHawk was built by a Claude Code multi-agent swarm — a Tech Lead orchestrator delegating to
seven specialist agents (Slack platform, agent/MCP, backend, QA, code review, demo, design) — in
an 8-day sprint. Each agent owned its module and integrated behind a single seam. Their role
definitions live in [`.claude/agents/`](.claude/agents/).

<p align="center">
  <img src="assets/agent_team.svg" width="840" alt="The autonomous agent team that built GrantHawk" />
</p>

## License

MIT — see [LICENSE](LICENSE).
