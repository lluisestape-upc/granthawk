# GrantHawk — Demo Video Script (shot-by-shot, ~3 min)

> Tied to the REAL running app. Every card, number, and click below is what the built
> GrantHawk actually produces on screen in demo mode. The narrative storyboard (arc + rationale)
> lives in `docs/DEMO_STORY.md`; this file is the recordable shot list.

**Track:** Agent for Good · **Target length:** 2:50–3:00. Never run long.
**Persona (canonical):** Riverside Reading Room — Maria (Program Director & Founder, tutors +
runs ops), Devon Miller (Operations, half-time). 240 kids across 6 rural schools; prior $40k
Digital Bridges Fund award (1,900 students reached over 3 years, 84% completion); registered
501(c)(3) for 4 years; annual budget under $180,000; kids ages 6–12. Goal: a ~$25k grant =
a second tutor + 40 more kids.

**Two on-screen props:**
1. `web/index.html` — the Riverside Reading Room landing page (establishes the nonprofit).
2. The Slack workspace running GrantHawk (the product).

---

## SHOT 1 — Hook + establishing shot (0:00–0:12)

**On screen:** Open **`web/index.html`** full-screen. The Riverside Reading Room page:
hero "Closing the digital divide for rural youth," the stat cards (**1,900+** students,
**240** kids, **84%** completion, **6** rural schools), and the "Small Team. Massive Impact."
section naming the **$40,000 Digital Bridges Fund** award and the **2.5-staff / under-$180k**
reality. Slow pan down to the team cards — **Maria** and **Devon Miller**.

**Voiceover (hook):**
> "Riverside Reading Room teaches 240 rural kids to read and code — on two and a half people and
> no grant writer. The grant that could hire their second tutor opens today. By the time Maria
> finishes her coffee, she'll have a first draft. Watch."

Cut on "Watch" — hard cut into Slack. The promise is set; the rest of the video pays it off.

---

## SHOT 2 — The problem (0:12–0:35)

**On screen:** A simple lower-third or a quiet shot of Maria at a laptop, late. Optionally a
stat card: "~1.5 million US nonprofits. Most: <$500k, few or no full-time staff."

**Voiceover:**
> "A professional grant writer costs $50 to $120 an hour — impossible on Riverside's budget. So
> grants get hunted at 10pm, between tutoring and everything else. Maria has found the perfect
> grant twice — both times after it closed. The money is there. Nobody has the hours to go get it."

Land on: "So they added a teammate that never sleeps." → cut to the GrantHawk App Home tab.

---

## SHOT 3 — App Home: the profile is already set (0:35–0:58)

*Feature: App Home tab + mission profile. Surface: Slack.*

**On screen:** Click into the **GrantHawk app → Home tab**. It shows:
- Header **🦅 GrantHawk** and the one-line pitch.
- **🎯 Mission profile** — *Riverside Reading Room*, mission line ("Improve digital literacy for
  youth in rural and underserved communities"), **Focus:** youth, digital literacy, education,
  rural · **Geography** · **Budget** $10,000–$50,000.
- **📌 Tracked grants** (empty state on a fresh run: "_No grants tracked yet. Hit 🔍 Scan now._").
- **⏰ Deadlines coming up**.
- Buttons: **🔍 Scan now** and **✏️ Edit profile**.

**Voiceover:**
> "Maria set Riverside's mission once. GrantHawk keeps it — the focus areas, the budget range,
> the geography — right here in Slack, next to everything else the team already does."

**Optional (5s):** click **✏️ Edit profile** to flash the `/grant-profile` modal (org, mission,
focus, budget min/max, geography), then Cancel. Proves it's a real Slack modal, set once.

> Recording note: run `scripts/seed_workspace.py` and set the profile BEFORE recording so the Home
> tab is populated and the workspace history exists for RTS to ground on (see RECORDING SETUP).

---

## SHOT 4 — Scan: fresh grants stream in, scored (0:58–1:45)

*Features: Grants.gov MCP discovery · RTS workspace grounding · Claude fit-scoring · Block Kit
cards. This is the tech-proof beat.*

**On screen:** In the grants channel, type **`/grant-scan`** (or click **🔍 Scan now** on Home).
A placeholder posts — "🦅 GrantHawk is scanning for fresh grants…" — then updates as the agent
works, and **Block Kit grant cards stream in, best-fit first.** Cards carry: header
**🦅 New Grant Opportunity**, title, **🏢 Funder / 💰 Amount / 📅 Deadline / 🎯 Fit Score**, a
**💡 Why it fits** context line, and a primary **Draft application** button.

**The top card (deterministic in demo mode):**
> **Rural Youth Digital Literacy & Coding Fund** — U.S. Department of Education
> 💰 $25,000 – $75,000 · 📅 2026-09-15 · 🎯 🟢 **93/100**
> 💡 *Why it fits:* cites Riverside's OWN workspace history — the 501(c)(3) status, "digital
> divide" mission, and past program numbers pulled from their Slack.

Cards 2–6 follow, scores descending (**88 / 79 / 75 / 75 / 62**) — NSF Broadening Participation
in Computing, IMLS Community Digital Inclusion, FCC Youth Connectivity, ED After-School STEM,
USDA Rural Community Technology-Access.

**Voiceover:**
> "One command. GrantHawk pulls fresh federal opportunities, then — and this is the part that
> matters — it reads Riverside's OWN Slack history: the 240 kids, the $40k Digital Bridges award,
> the mission in their own words. It scores each grant against who they *actually* are. The Rural
> Youth Digital Literacy Fund lands 93 out of 100, and it *tells you why*, in their own evidence.
> Three grants worth Maria's time — not three hundred to triage."

**TECH-PROOF — make these visible on screen in this shot:**
- **Point at the "Why it fits" line and read the workspace quote aloud.** That quoted evidence
  ("registered 501(c)(3), 4 years operating…" / the "digital divide" mission / the program
  numbers) is Riverside's real Slack content — the on-screen proof that **RTS
  (`assistant.search.context`) actually grounded the score.**
- **Show the agent progress trace** as cards stream (the placeholder line cycles through
  "Discovering fresh grants via the Grants.gov MCP server…" and "grounded on N workspace hit(s)").
  For an unmistakable receipt, cut for ~2s to a terminal running
  `granthawk.cli search --verbose` (or the app logs), which prints the named tool calls:
  `grant_sources: discover` (**Grants.gov MCP**), `search_workspace_context` (**RTS**), and the
  score. That trace is the judge-facing evidence the required stack ran.

---

## SHOT 5 — One-click draft, in Riverside's real voice (1:45–2:25)

*Features: Claude drafting grounded in RTS context · in-thread Block Kit draft. Pays off the hook.*

**On screen:** Click **Draft application** on the 93/100 card. A placeholder posts in-thread
("✍️ Drafting an application skeleton for *Rural Youth Digital Literacy & Coding Fund*…"), then
resolves into a **📄 Application Draft** card with the five H2 sections:
**Summary · Organizational Fit · Project Plan · Budget Justification · Expected Outcomes.**

**Scroll slowly through the draft and land on the grounded specifics** — the draft reuses
Riverside's REAL numbers pulled via RTS: the **240 kids across 6 rural schools**, the **$40k
Digital Bridges Fund** track record, the **501(c)(3)** status, the "digital divide" mission — and
tailors the ask to the **U.S. Department of Education** funder and the $25k–$75k range.

**Voiceover:**
> "One click. Not a blank page — a first draft that already argues Riverside's case: their 240
> kids, their 84% completion rate, the $40,000 they've already delivered on. Written in their
> voice because it's built from their own words. This is the weekend Maria gets back."

**TECH-PROOF — the grounded draft is the receipt for two techs at once:**
- The real numbers in the draft came from **RTS workspace context** feeding the draft prompt —
  the same evidence that scored the grant now writes the application.
- The prose itself is **Claude (Slack AI drafting)** turning that context into a tailored skeleton.
  Call out one sentence that clearly reuses a Riverside number to prove the grounding on camera.

> Recording note: for the most impressive prose, record with a real `ANTHROPIC_API_KEY` so Claude
> writes the draft and the natural-language "Why it fits". Do a dry run right before rolling
> (Claude output varies run-to-run). The deterministic stub is a labelled, always-works fallback —
> it still produces the full 5-section draft grounded in the real numbers if the API hiccups.

---

## SHOT 6 — Deadlines tracked + Assistant pane (2:25–2:40)

*Features: scheduled deadline reminders · Slack Assistant pane (first-class agent surface).*

**On screen (pick the stronger of the two, or show both quickly):**
- **Deadlines:** flash the **⏰ Deadline reminder** message GrantHawk schedules for the grant
  ("the application for *Rural Youth Digital Literacy & Coding Fund* is due 2026-09-15…"), and/or
  the **⏰ Deadlines coming up** section on the Home tab now populated.
- **Assistant pane:** open GrantHawk in the Slack **Assistant / AI pane**. It greets ("🦅 Hi! I'm
  GrantHawk…") with **suggested prompts** — *Find matching grants · Upcoming deadlines · Draft an
  application*. Click **"Find matching grants"** to show the same agent answering natively in the
  AI pane with an "is searching…" status.

**Voiceover:**
> "It tracks every deadline so the ones you found don't slip away — and it's a first-class Slack
> assistant: ask it anything, right in the AI pane."

---

## SHOT 7 — Payoff + impact close (2:40–3:00)

**On screen:** Back to Maria — calm, daytime, coffee in hand (not 10pm). End card:
**GrantHawk** logo + tagline **"Find the grant. Draft the ask. Never miss the deadline."** +
**Agent for Good** badge + the Slack sandbox URL.

**Voiceover:**
> "The morning a grant opened, a two-and-a-half-person nonprofit already had it found, scored, and
> drafted — work that used to need a grant writer they could never afford, done before the coffee
> cooled. That's GrantHawk. Built for the 1.5 million small nonprofits doing the most with the least."

---

## TECH-PROOF CHECKLIST (judges verify the stack — hit every box on camera)

| Required tech | Where it's implemented | On-screen proof in this script |
|---|---|---|
| **RTS API** (`assistant.search.context`) — grounds scoring/drafting in the org's OWN Slack workspace | `tools/rts_search.py` | SHOT 4: the **"Why it fits"** line quotes Riverside's real Slack history (501(c)(3), "digital divide", program numbers). SHOT 5: the draft reuses those real numbers. SHOT 4 trace: `search_workspace_context` call + "grounded on N workspace hit(s)". |
| **MCP server integration** — our Grants.gov MCP server does discovery/enrich/eligibility | `tools/grant_sources_mcp.py` | SHOT 4: cards appear from the scan; the progress line / `--verbose` trace shows **"Discovering fresh grants via the Grants.gov MCP server…"** and the `grant_sources: discover` tool call. |
| **Slack AI / Claude** — fit-scoring + application drafting, surfaced natively in Slack | `agent.py` (scoring) + `tools/drafting.py` | SHOT 4: the 93/100 score + natural-language *why*. SHOT 5: the tailored 5-section draft. SHOT 6: the Assistant pane answering with suggested prompts + "is …" status. |
| **Native Slack surface** (supporting) | `slack_app.py` | Throughout: App Home tab (SHOT 3), `/grant-profile` modal, `/grant-scan`, Block Kit cards + **Draft application** button (SHOT 4–5), scheduled reminders + Assistant pane (SHOT 6). |

**The single strongest proof to linger on:** the **"Why it fits"** line and the **draft** both
contain Riverside's real, specific numbers. Generic scoring can't produce those — they only exist
because RTS pulled the org's own Slack history and Claude wrote from it. Read one such number aloud.

---

## RECORDING SETUP

**Environment (from repo root; Windows venv shown):**
```
# Deterministic, on-mission discovery — the top card is reliably 93/100.
GRANTHAWK_DEMO_MODE=1

# Recommended for the demo: real Claude for prose scoring/drafts (see caveat below).
ANTHROPIC_API_KEY=<key>          # omit to force the deterministic stub fallback

# For the LIVE RTS proof (best): a seeded sandbox + RTS token.
SLACK_BOT_TOKEN=xoxb-...   SLACK_APP_TOKEN=xapp-...   GRANTHAWK_CHANNEL_ID=C0...
RTS_API_KEY=<xoxp- or bot+action token with search:read.public>   # omit -> RTS uses bundled fixtures
```

**Before rolling:**
1. **Seed the workspace so RTS has real history to ground on** (this is the on-camera RTS proof):
   `PYTHONPATH=src PYTHONIOENCODING=utf-8 ./.venv/Scripts/python.exe scripts/seed_workspace.py`
   (dry-run first with `--dry-run` to preview; it posts the org's history — 240 kids/6 schools,
   the $40k Digital Bridges award, the 501(c)(3) note, the mission line — into the channel).
2. **Set Riverside's profile** via `/grant-profile` (org "Riverside Reading Room"; mission
   "Improve digital literacy for youth in rural and underserved communities"; focus "youth,
   digital literacy, education, rural"; budget 10000–50000) so the Home tab is populated.
3. **Delete `granthawk.db` (+ `-wal`/`-shm`)** for a clean run so cards show as **NEW** and the
   Tracked-grants list starts empty, then fills.
4. **Keep the scan snappy:** set `max_iterations` modest (**3–4**). Each grant does enrich + RTS +
   score; a smaller cap keeps the on-camera scan to a few seconds and still shows the top 3–4 cards.
5. **Dry-run the whole happy-path once** right before recording (esp. if using live Claude, whose
   output varies). The CLI mirror is `GRANTHAWK_DEMO_MODE=1 … granthawk.cli search --verbose`.

**Known demo-latency caveat (from QA):** even in demo mode, `enrich_grant` currently makes a live
Grants.gov call per grant (~1s each, retried), so a flaky venue network can stall the scan a few
seconds before it degrades to fixtures. It never crashes, but for a buttery scan record on a solid
connection (or with the modest `max_iterations` cap), and consider a pre-warmed run.

**Fallbacks that keep the demo alive:** no `ANTHROPIC_API_KEY` → deterministic stub scorer/draft
(labelled, full 5-section draft, top card still 93/100). No `RTS_API_KEY` → RTS grounds on the
bundled `workspace_context.json` (same numbers as the live seed). Grants.gov unreachable → curated
on-mission fixtures. The happy-path survives every single-point failure.
