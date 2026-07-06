# GrantHawk — Slack Sandbox Setup (your checklist)

Everything here is the part I structurally can't do for you: creating the Slack app,
generating tokens, and seeding the workspace. ~30-45 min. Do it once; then the whole
pipeline runs live. Until it's done, `GRANTHAWK_DEMO_MODE=1` covers local dev with fixtures.

---

## 0. Prereqs (hackathon to-dos)
- [ ] **Join the Slack Developer Program** (free) — required for RTS/MCP API access.
- [ ] **Claim your free Slack developer sandbox** (the Devpost to-do) OR create a free Slack workspace.
      Note: the hackathon says apps deploy to a *production* workspace and the sandbox is for
      testing/judging. For **Agent for Good** we don't need Marketplace/5-workspace install, so a
      single free workspace you control is fine for building + demoing.

## 1. Create the Slack app from our manifest
1. Go to <https://api.slack.com/apps> → **Create New App** → **From an app manifest**.
2. Pick your workspace → paste the contents of `manifest.yaml` (repo root) → Create.
   This pre-wires the two slash commands, Socket Mode, and bot scopes.

## 2. Socket Mode + app-level token (`xapp-`)
1. **Settings → Socket Mode → Enable**.
2. **Basic Information → App-Level Tokens → Generate** a token with scope `connections:write`.
3. Copy it → this is `SLACK_APP_TOKEN` (starts `xapp-`).

## 3. Install to workspace → bot token (`xoxb-`) + signing secret
1. **Install App → Install to Workspace** → allow.
2. **OAuth & Permissions → Bot User OAuth Token** → copy → `SLACK_BOT_TOKEN` (starts `xoxb-`).
3. **Basic Information → Signing Secret** → copy → `SLACK_SIGNING_SECRET`.

## 4. RTS API access — user token (`xoxp-`) + search scopes
The Real-Time Search API (`assistant.search.context`) searches YOUR workspace and needs a
user token (or bot token + action_token) with search scopes.
1. **OAuth & Permissions → User Token Scopes** → add: `search:read.public`
   (optional, richer grounding: `search:read.private`, `search:read.files`, `search:read.users`).
2. Reinstall the app → copy the **User OAuth Token** (`xoxp-`) → `RTS_API_KEY`.
3. Leave `RTS_API_BASE_URL` at the default Slack Web API base unless docs say otherwise.
   ⚠️ RTS is a newer API — if `assistant.search.context` returns `not_allowed`/`unknown_method`,
   check the Developer Program for RTS enablement, and keep `GRANTHAWK_DEMO_MODE=1` meanwhile.

## 5. Fill `.env`
Copy `.env.example` → `.env` and set:
```
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_SIGNING_SECRET=...
RTS_API_KEY=xoxp-...            # user token for RTS
ANTHROPIC_API_KEY=sk-ant-...    # for real fit-scoring + drafting
GRANTHAWK_CHANNEL_ID=C0XXXXXXX  # the channel GrantHawk posts cards into
# GRANTHAWK_DEMO_MODE=1         # set while RTS/live grants aren't wired yet
```

## 6. Seed the workspace so RTS has real context (DO NOT SKIP — this is the demo's soul)
GrantHawk's differentiator is drafting from your org's *own* Slack history. Create a channel
(e.g. `#grants` or `#program-updates`) and post ~6-8 realistic messages as the nonprofit, e.g.:
- A program recap with a hard number: *"Fall Code Club wrapped — served 240 kids across 6 rural schools."*
- A mission line: *"Reminder, our mission: close the digital divide for youth in rural/low-income communities."*
- A past-application note: *"We won the Digital Bridges Fund ($40k) last year — 1,900 students, 84% completion."*
- An impact-report file upload (`Impact_Report_2025.pdf`) or a message with the stats.
- A "what makes us fundable" post: *"We're a registered 501(c)(3), 4 years operating."*
(These mirror `tools/fixtures/workspace_context.json` so live + demo look consistent.)

## 7. Run it
```
./.venv/Scripts/python.exe -m granthawk.slack_app       # Socket Mode; no public URL needed
```
In Slack: `/grant-profile` (set mission) → `/grant-scan` (cards appear) → **Draft application** button.

## 8. Grant judges access (at submission time)
Invite **slackhack@salesforce.com** and **testing@devpost.com** to the sandbox, and include the
sandbox URL in the Devpost submission.

---

## Extras: seeding & digest (helper scripts)

Two standalone tools under `scripts/` make the demo reproducible. Both support
`--dry-run`, which works **fully offline with no token** — use it to preview
before posting anything live. Run them with `PYTHONPATH=src` and (on Windows)
`PYTHONIOENCODING=utf-8`.

### `scripts/seed_workspace.py` — seed the workspace for RTS
Posts the demo nonprofit's history (mission line, "240 kids across 6 rural
schools", the $40k Digital Bridges Fund award, the 501(c)(3) note, impact
report) into a channel so RTS grounds on **real** content on camera. Messages
are read from `src/granthawk/tools/fixtures/workspace_context.json`, so the live
workspace stays in sync with the offline RTS fallback.

Flags: `--channel C0...` (default `GRANTHAWK_CHANNEL_ID`), `--dry-run`,
`--delay SECONDS` (default 1.0), `--force` (skip the idempotency check).

Idempotency: the first seed message carries a hidden marker; a live re-run scans
recent history for it and skips unless `--force` is given (if the history read
fails, it warns and re-posts).

```
# Preview offline (no token needed):
PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/seed_workspace.py --dry-run

# Seed the sandbox for real (needs SLACK_BOT_TOKEN; invite the bot to the channel first):
PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/seed_workspace.py --channel C0XXXXXXX
```

### `scripts/deadline_digest.py` — "grants closing soon" digest
Queries `store.list_upcoming_deadlines(...)` and posts a Block Kit digest
(**🦅 Grants closing soon**) — one line per grant with title, funder, amount,
days-until-deadline, and fit score, soonest first. Friendly "nothing in the next
N days" note when empty.

Flags: `--within N` (default 30), `--channel C0...`, `--db PATH`, `--dry-run`.

Schedule it with OS cron / Windows Task Scheduler (see the module docstring for
exact lines), or post once and let Slack deliver later via
`chat.scheduleMessage`. The script itself is a simple run-now tool.

```
# Preview the digest offline (no token needed):
PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/deadline_digest.py --dry-run --within 30

# Post the digest to the channel (needs SLACK_BOT_TOKEN):
PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/deadline_digest.py --within 30
```

---
### Token cheat-sheet
| Env var | Starts | Where |
|---|---|---|
| `SLACK_BOT_TOKEN` | `xoxb-` | OAuth & Permissions |
| `SLACK_APP_TOKEN` | `xapp-` | Basic Info → App-Level Tokens (`connections:write`) |
| `SLACK_SIGNING_SECRET` | — | Basic Info → Signing Secret |
| `RTS_API_KEY` | `xoxp-` | OAuth & Permissions → User Token (`search:read.*`) |
