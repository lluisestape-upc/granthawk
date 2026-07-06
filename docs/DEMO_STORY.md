# GrantHawk — Demo Video Storyboard (~3 min)

> This is the narrative storyboard: the arc, the beats, and what each beat must prove.
> The shot-by-shot `DEMO_SCRIPT.md` — tied to the real running app, exact clicks and timings —
> gets written once the app is built and QA has locked the happy-path. Keep this honest: every
> beat maps to a feature GrantHawk is actually designed to do.

**Track:** Agent for Good · **Required tech to show on screen:** RTS API · MCP · Slack AI
**Target length:** 2:45–3:00. Never run long.

---

## The hook (0:00–0:10) — land the wow first

**Hook line (voiceover, cold open):**

> "A grant that could hire a second tutor just opened this morning. This nonprofit has no grant
> writer — and by lunchtime they'll have a first draft. Watch."

On screen: a Slack channel. A GrantHawk opportunity card animates in — **"New State Early
Literacy Grant · $25,000 · Fit 92/100."** A finger taps **Draft application**. Cut before the
draft finishes rendering. That unfinished tap is the promise; the whole video pays it off.

*Why this hook:* it's the single most moving concrete moment — money found in time, by an org
that couldn't afford to find it — and it shows the product working in the first ten seconds, not
a logo or a talking head.

---

## The problem (0:10–0:35) — earn the stakes fast

Voiceover over a simple visual (Maria at a laptop at 10pm; a stat card):

> "There are about 1.5 million nonprofits in the US. Most run on a shoestring with two or three
> people and no grant writer — those cost $50–120 an hour. So grants get found by luck, late at
> night, and half the time the deadline beats the draft. The money is there. Nobody has time to
> go get it."

Keep it to ~25 seconds. One human, one number, one pain. Then: "So we built GrantHawk."

---

## Demo beats (0:35–2:30)

### Beat 1 — Set the mission once (0:35–1:00) · *Feature: `/grant-profile` + Slack AI*
- Type `/grant-profile` in Slack. A modal opens.
- Fill in: mission ("youth literacy, ages 6–12"), focus areas, budget range ($10k–$50k),
  geography (county). Submit.
- Payoff line: "Tell it who you are once. It remembers forever."
- **Proves Slack AI / native surface:** real Slack slash command + modal, not a web app in a
  Slack skin.

### Beat 2 — Catch fresh grants (1:00–1:35) · *Feature: RTS-powered discovery + fit scoring*
- Trigger a search. GrantHawk posts 2–3 Block Kit opportunity cards into the channel.
- Highlight one card: title, funder, **amount, deadline, Fit 92/100**, and the one-line *why*
  ("direct match: K–6 reading intervention, your county, award in range").
- Voiceover: "GrantHawk searches for grants the hour they open — live results, not a stale
  database — and Claude scores each one against *your* mission. You get the three worth your
  time, not three hundred."
- **Proves RTS + MCP + Claude, and judges verify tech here — make it visible:**
  - Show the card carrying a **"just opened" / freshness timestamp** so the *live* nature of RTS
    is on screen, not just asserted.
  - Briefly show the agent trace / log panel (or a tooltip) where the `search_grants` **MCP
    tool call → RTS** and `score_fit` step are named. One or two seconds is enough — it's the
    receipt that the required tech actually ran.

### Beat 3 — One-click first draft (1:35–2:10) · *Feature: Claude drafts the skeleton*
- Pay off the hook: tap **Draft application** on the 92/100 card.
- Claude writes a tailored skeleton **in-thread**: need statement, program summary, alignment to
  the funder's priorities, budget outline — visibly shaped to the literacy mission from Beat 1.
- Voiceover: "Not a blank page. A tailored first draft — the part that used to eat a weekend, or
  cost a grant writer they don't have."
- **Proves Claude judgment + that the profile actually flows through:** call out one sentence in
  the draft that clearly reflects the mission profile set in Beat 1.

### Beat 4 — Never miss a deadline (2:10–2:30) · *Feature: scheduled Slack reminders*
- Quick shot: GrantHawk drops a scheduled reminder in the channel — "⏳ Early Literacy Grant
  closes in 5 days. Draft is in-thread."
- Voiceover: "And it tracks every deadline, so the ones you found don't slip away."
- Keep this beat tight — it's the closer of the loop, not a feature tour.

---

## The payoff / close (2:30–3:00)

Return to Maria (or her stand-in) — calm, not at 10pm.

> "The morning a grant opens, a two-person nonprofit already has it scored and drafted — before
> the coffee's cold. Work that used to need a grant writer they could never afford. That's
> GrantHawk: the grant-writing teammate that lives in Slack. Built for the 1.5 million small
> nonprofits doing the most with the least."

End card: **GrantHawk** logo + tagline **"Find the grant. Draft the ask. Never miss the
deadline."** + track badge **Agent for Good** + the sandbox URL.

---

## Tech-verification checklist (so judges can confirm the required stack)

Judges verify the tech was actually used. These moments must be visibly on screen somewhere:

- [ ] **RTS API** — Beat 2: a freshness/"just opened" timestamp on a card **and** a glimpse of
      the `search_grants → RTS` call in the agent trace. Live results, not seeded fixtures.
- [ ] **MCP** — Beat 2/3: the agent-trace panel naming the MCP tool calls
      (`search_grants`, `score_fit`, `draft_application`).
- [ ] **Slack AI / native surface** — Beat 1 & throughout: real slash command, modal, Block Kit
      cards, interactive buttons, threaded output, scheduled reminders — all inside Slack.
- [ ] **Anthropic Claude** — Beat 2 (scoring + *why*) and Beat 3 (the tailored draft).

## Production notes

- Record the happy-path clean; if RTS returns something odd on the day, re-run before rolling —
  do not narrate around a broken result.
- Pre-seed the profile off-camera if the modal is slow, but **show it being set** in Beat 1 so
  the "set once" claim is earned on screen.
- Keep voiceover under the visuals — the product doing the work is the star, not the narration.
- One human face at open and close bookends the impact; the middle is all product.
