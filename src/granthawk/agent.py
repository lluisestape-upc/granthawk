"""The GrantHawk agent brain — a bounded plan/act/observe loop over Claude.

Owner: agent-mcp-engineer.

The agent is deliberately decoupled from Slack. `run_agent` takes a plain
message + context and yields update events, so it can be driven by either the
Bolt app (slack_app.py) OR the CLI harness (cli.py). This is the interface the
slack-platform-engineer plugs into.

Loop contract (bakes in the hackathon safety rules):
    - Hard cap on iterations (config.max_iterations). NEVER unbounded.
    - Hard cap on total output tokens (a token budget) for LLM scoring calls.
    - Every tool call and result is logged for deterministic debugging.
    - Tool outputs are treated as untrusted and sanitized before use.

Pipeline (corrected — see docs/RTS_MCP_SPEC.md):
    discover grants (Grants.gov MCP)
      -> for each grant: GROUND it with RTS Slack-workspace context
      -> fit-score 0-100 using profile + workspace evidence (a grant aligned
         with what the org ACTUALLY does scores higher; the workspace evidence
         goes into fit_reason)
      -> persist to SQLite (dedupe) and emit a grant_card (carrying grant_id)
    On draft intent: draft the application GROUNDED in workspace context, then
    persist the draft.

------------------------------------------------------------------------------
AgentUpdate schema (render contract for slack-platform-engineer / cli.py)
------------------------------------------------------------------------------
Each yielded event is an `AgentUpdate` dataclass:

    kind : str    one of:
             'status'      progress note (text = human-readable status)
             'tool_call'   a tool is about to run (data = {tool, input})
             'tool_result' a tool returned (data = {tool, summary})
             'grant_card'  a scored grant to render as a Block Kit card
                           (data = the grant dict + grant_id:int + fit_score:int
                            + fit_reason:str, where fit_reason includes the
                            RTS workspace-grounding evidence)
             'draft'       a generated application draft
                           (data = {ext_id, grant_id, title, markdown})
             'done'        terminal event; text = reason, data = {counts}
             'error'       a non-fatal error surfaced to the user
    text : str    human-readable line (safe to print / show in Slack)
    data : dict | None    structured payload for rich rendering

Renderers switch on `kind`. 'grant_card' and 'draft' carry everything needed to
build a Block Kit block (grant_card.data['grant_id'] lets the draft button call
store.save_draft); 'status'/'tool_call'/'tool_result' are the progress trace;
'done' always fires last.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from . import store
from .config import MAX_OUTPUT_TOKENS, Config
from .tools import drafting, grant_sources_mcp, rts_search

log = logging.getLogger("granthawk.agent")


@dataclass
class AgentUpdate:
    """A single streamed update from the agent loop.

    See the module docstring for the full `kind` vocabulary. `slack_app`
    renders these as message edits / Block Kit; `cli.py` prints them.
    """

    kind: str
    text: str
    data: dict[str, Any] | None = None


# --- Tool registry ---------------------------------------------------------
# name -> _Tool(schema, callable). The callable is what the loop invokes; the
# schema is what we'd advertise to Claude tool-use. Three tools, one per role:
#   grant_sources           -> MCP client: DISCOVER + enrich + eligibility (Grants.gov)
#   search_workspace_context-> RTS: ground scoring/drafting in Slack workspace history
#   draft_application       -> Claude-backed draft generator


@dataclass
class _Tool:
    schema: dict[str, Any]
    call: Callable[..., Any]


def build_tool_registry() -> dict[str, _Tool]:
    """Return the {tool_name: _Tool(schema, callable)} registry for the agent."""
    mcp_client = grant_sources_mcp.connect_mcp_client()
    return {
        # MCP server (Grants.gov): discovery + enrich + eligibility.
        "grant_sources": _Tool(
            grant_sources_mcp.TOOL_SCHEMA,
            lambda action, grant=None, profile=None, query="", max_results=8, focus_areas=None, mission="": mcp_client.call(
                action, grant=grant, profile=profile, query=query, max_results=max_results,
                focus_areas=focus_areas, mission=mission,
            ),
        ),
        # RTS (Slack workspace grounding).
        "search_workspace_context": _Tool(
            rts_search.TOOL_SCHEMA, rts_search.search_workspace_context
        ),
        # Claude draft generator.
        "draft_application": _Tool(drafting.TOOL_SCHEMA, drafting.draft_application),
    }


# --- Fit scoring -----------------------------------------------------------

_SCORE_SYSTEM = (
    "You score how well a grant fits a nonprofit on a 0-100 scale. 100 = perfect fit; "
    "0 = irrelevant. Weigh: mission/focus overlap, geography, funder priorities, "
    "eligibility, AND — importantly — the org's OWN Slack workspace history "
    "(past programs, impact numbers, prior applications). A grant aligned with what "
    "the org ACTUALLY does per its workspace history scores HIGHER. Respond with ONLY "
    'compact JSON: {"score": <int 0-100>, "reason": "<one short sentence citing the '
    'workspace evidence>"}.'
)


_SCORE_STOPWORDS = {
    "and", "for", "the", "with", "our", "your", "from", "that", "this", "into",
    "communities", "community", "services", "support", "program", "programs",
}


def _stub_score(
    grant: dict[str, Any],
    profile: dict[str, Any],
    eligibility: dict[str, Any],
    workspace_hits: list[dict[str, Any]],
) -> tuple[int, str]:
    """Deterministic scorer used when Claude is unavailable.

    Calibrated so a clearly on-mission grant lands 70-90 and an off-topic grant
    stays near 0: focus-area overlap is heavily weighted (it's the strongest
    relevance signal), then mission-keyword overlap, workspace-history overlap,
    and eligibility. Focus areas are tokenized so multi-word areas ("digital
    literacy") match on either token.
    """
    grant_text = " ".join(str(grant.get(k, "")) for k in ("title", "summary", "eligibility")).lower()

    focus = profile.get("focus_areas") or []
    if isinstance(focus, str):
        focus = [f.strip() for f in focus.split(",") if f.strip()]
    # Tokenize each focus area; an area "hits" if ANY of its significant tokens appears.
    focus_hits = 0
    for area in focus:
        tokens = [t for t in re.findall(r"[a-z]{4,}", str(area).lower()) if t not in _SCORE_STOPWORDS]
        if tokens and any(t in grant_text for t in tokens):
            focus_hits += 1
    focus_total = max(1, len([a for a in focus if a]))

    mission_words = {
        w for w in re.findall(r"[a-z]{4,}", str(profile.get("mission", "")).lower())
        if w not in _SCORE_STOPWORDS
    }
    mission_hits = sum(1 for w in mission_words if w in grant_text)

    # Workspace grounding: does the org's real history overlap this grant's topic?
    ws_text = " ".join(h.get("text", "") for h in workspace_hits).lower()
    grant_terms = {t for t in re.findall(r"[a-z]{4,}", grant_text) if t not in _SCORE_STOPWORDS}
    ws_overlap = sum(1 for t in grant_terms if t in ws_text)

    # Weighting: focus fraction dominates (up to ~50), mission + workspace add
    # supporting signal, eligibility nudges. Tuned so a clearly on-mission grant
    # lands in the high-70s to low-90s (with differentiation between top cards)
    # and an off-topic grant stays near 0.
    focus_component = round(50 * (focus_hits / focus_total))
    mission_component = min(18, mission_hits * 4)
    ws_component = min(15, ws_overlap * 2)
    base = 4
    score = base + focus_component + mission_component + ws_component
    if eligibility.get("eligible"):
        score += 6
    elif eligibility.get("missing"):
        score -= 5
    score = max(0, min(100, score))

    evidence = rts_search.context_evidence_snippet(workspace_hits)
    reason = (
        f"{focus_hits}/{focus_total} focus + {mission_hits} mission match(es), "
        f"{ws_overlap} workspace-history overlap(s); {evidence} "
        f"[{'eligible' if eligibility.get('eligible') else 'eligibility uncertain'}; stub scorer, no ANTHROPIC_API_KEY]"
    )
    return score, reason


def _score_fit(
    config: Config,
    grant: dict[str, Any],
    profile: dict[str, Any],
    enrichment: dict[str, Any],
    eligibility: dict[str, Any],
    workspace_hits: list[dict[str, Any]],
    token_budget: "_TokenBudget",
) -> tuple[int, str]:
    """Score one grant's fit (0-100 + one-line why). Claude when keyed, else stub.

    Workspace context is a first-class scoring signal so grants aligned with the
    org's real history score higher, and the evidence lands in fit_reason.
    """
    if not config.anthropic_api_key or token_budget.exhausted():
        return _stub_score(grant, profile, eligibility, workspace_hits)

    workspace_block = rts_search.summarize_context(workspace_hits)
    prompt = (
        "PROFILE:\n" + json.dumps(profile, default=str)[:1200] + "\n\n"
        "GRANT:\n" + json.dumps(grant, default=str)[:1200] + "\n\n"
        "ENRICHMENT (Grants.gov):\n" + json.dumps(enrichment, default=str)[:700] + "\n\n"
        "ELIGIBILITY:\n" + json.dumps(eligibility, default=str)[:500] + "\n\n"
        "ORG SLACK WORKSPACE HISTORY (RTS grounding):\n" + (workspace_block or "(none)") + "\n\n"
        "Score the fit now, citing the workspace evidence in your reason."
    )
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        resp = client.messages.create(
            model=config.model,
            max_tokens=256,
            system=_SCORE_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        token_budget.spend(getattr(resp.usage, "output_tokens", 0) or 0)
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        return _parse_score(text)
    except Exception as exc:  # noqa: BLE001 — fall back rather than crash
        log.warning("fit-score LLM call failed (%s); using stub scorer", exc)
        return _stub_score(grant, profile, eligibility, workspace_hits)


def _parse_score(text: str) -> tuple[int, str]:
    """Parse the model's JSON score; tolerate stray prose around it."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            obj = json.loads(match.group(0))
            score = int(obj.get("score", 0))
            reason = str(obj.get("reason", "")).strip() or "No reason given."
            return max(0, min(100, score)), reason
        except (ValueError, TypeError):
            pass
    return 50, "Could not parse model score; defaulted to 50."


# --- Budgets ---------------------------------------------------------------


@dataclass
class _TokenBudget:
    """A hard ceiling on cumulative LLM output tokens for one run."""

    limit: int
    spent: int = 0

    def spend(self, n: int) -> None:
        self.spent += max(0, int(n))

    def exhausted(self) -> bool:
        return self.spent >= self.limit


# --- Helpers ---------------------------------------------------------------


def _summarize_grant_for_log(g: dict[str, Any]) -> str:
    return f"{g.get('title', '?')} / {g.get('funder', '?')}"


def _grounding_query(grant: dict[str, Any], profile: dict[str, Any]) -> str:
    """Build the RTS query to ground a grant in the org's workspace history."""
    focus = profile.get("focus_areas") or []
    if isinstance(focus, list):
        focus = " ".join(focus)
    topic = str(grant.get("title", "")) + " " + str(focus)
    return topic.strip() or str(profile.get("mission", "grant"))


# --- The bounded loop ------------------------------------------------------


def run_agent(
    user_msg: str,
    thread_context: dict[str, Any] | None = None,
    *,
    max_iterations: int | None = None,
) -> Iterator[AgentUpdate]:
    """Run the bounded agent loop and yield updates.

    Args:
        user_msg: the triggering instruction (e.g. "find fresh grants for our mission").
        thread_context: {
            profile: {mission, focus_areas, geography, budget, ...},
            workspace_id, channel_id: persistence scope (default ""),
            intent: 'draft' to draft a single grant,
            grant / grant_id: the grant to draft (draft intent),
            thread_ts: optional Slack thread ts to attach a saved draft to,
        }.
        max_iterations: override the config cap (tests use a small number).

    Yields:
        AgentUpdate events until a natural stop or the iteration cap is hit.
        A 'done' event always fires last.
    """
    ctx = thread_context or {}
    config = Config.from_env()
    cap = max(1, int(max_iterations if max_iterations is not None else config.max_iterations))
    token_budget = _TokenBudget(limit=MAX_OUTPUT_TOKENS)
    registry = build_tool_registry()
    profile = ctx.get("profile") or {}
    workspace_id = str(ctx.get("workspace_id", "") or "")
    channel_id = str(ctx.get("channel_id", "") or "")

    counts = {"discovered": 0, "new": 0, "cards": 0, "iterations": 0}

    # Persistence is best-effort: a DB hiccup must never break the demo pipeline.
    db_path = config.db_path
    try:
        store.init_db(db_path)
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        log.warning("store.init_db failed (%s); running without persistence", exc)
        db_ok = False

    # --- Branch: draft a single grant (button action), grounded in workspace ---
    if ctx.get("intent") == "draft" or (ctx.get("grant") and "find" not in user_msg.lower()):
        grant = ctx.get("grant") or {}
        grant_id = ctx.get("grant_id")

        # Ground the draft in the org's real voice/evidence via RTS.
        gq = _grounding_query(grant, profile)
        yield AgentUpdate("status", "Grounding the draft in your Slack workspace history (RTS)...")
        yield AgentUpdate("tool_call", "search_workspace_context", {"tool": "search_workspace_context", "input": {"query": gq}})
        workspace_hits = registry["search_workspace_context"].call(query=gq)
        log.info("tool_result: RTS grounding -> %d workspace hit(s) for draft", len(workspace_hits))
        yield AgentUpdate("tool_result", f"grounded on {len(workspace_hits)} workspace hit(s)", {"tool": "search_workspace_context", "summary": f"{len(workspace_hits)} hits"})

        yield AgentUpdate("status", f"Drafting application for '{grant.get('title', 'grant')}'...")
        log.info("tool_call: draft_application grant=%s", _summarize_grant_for_log(grant))
        yield AgentUpdate("tool_call", "draft_application", {"tool": "draft_application", "input": {"title": grant.get("title")}})
        markdown = registry["draft_application"].call(grant=grant, profile=profile, workspace_hits=workspace_hits)
        log.info("tool_result: draft_application -> %d chars", len(markdown))
        yield AgentUpdate("tool_result", "draft ready", {"tool": "draft_application", "summary": f"{len(markdown)} chars"})

        # Persist the draft if we have a grant_id and a DB.
        if db_ok and grant_id is not None:
            try:
                store.save_draft(db_path, int(grant_id), markdown, thread_ts=ctx.get("thread_ts"))
                store.set_grant_status(db_path, int(grant_id), "drafted")
                log.info("store.save_draft: saved draft for grant_id=%s", grant_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("store.save_draft failed (%s)", exc)

        yield AgentUpdate(
            "draft",
            f"Draft for {grant.get('title', 'grant')}",
            {"ext_id": grant.get("ext_id"), "grant_id": grant_id, "title": grant.get("title"), "markdown": markdown},
        )
        yield AgentUpdate("done", "Draft complete.", {"counts": counts})
        return

    # --- Branch: full discovery pipeline ---
    mission = str(profile.get("mission") or user_msg)
    focus_list = profile.get("focus_areas") or []
    if isinstance(focus_list, str):
        focus_list = [f.strip() for f in focus_list.split(",") if f.strip()]

    # 1) DISCOVER external grants via the Grants.gov MCP server.
    # Pass structured focus_areas + mission so the MCP does per-focus queries,
    # category filtering, and relevance ranking (not one broad keyword blob).
    yield AgentUpdate("status", "Discovering fresh grants via the Grants.gov MCP server...")
    log.info("tool_call: grant_sources[discover] focus=%s", focus_list)
    yield AgentUpdate("tool_call", "grant_sources: discover", {"tool": "grant_sources", "input": {"action": "discover", "focus_areas": focus_list}})
    try:
        grants = registry["grant_sources"].call(
            action="discover", query=mission, focus_areas=focus_list, mission=mission, max_results=max(cap, 8)
        )
    except Exception as exc:  # noqa: BLE001 — degrade to "no grants" for the demo
        log.error("discovery failed: %s", exc)
        yield AgentUpdate("error", f"Grant discovery failed: {exc}")
        yield AgentUpdate("done", "No fresh grants (discovery failed).", {"counts": counts})
        return

    grants = [g for g in grants if isinstance(g, dict) and g.get("title")]
    counts["discovered"] = len(grants)
    log.info("tool_result: discover -> %d grant(s)", len(grants))
    yield AgentUpdate("tool_result", f"Discovered {len(grants)} grant(s) via MCP (Grants.gov).", {"tool": "grant_sources", "summary": f"{len(grants)} grants"})

    if not grants:
        yield AgentUpdate("status", "No fresh grants matched right now.")
        yield AgentUpdate("done", "No fresh grants found.", {"counts": counts})
        return

    scored: list[dict[str, Any]] = []
    # Iteration cap governs how many grants we ground+score — the anti-unbounded guard.
    for grant in grants:
        if counts["iterations"] >= cap:
            log.info("iteration cap (%d) reached; stopping processing", cap)
            yield AgentUpdate("status", f"Reached the {cap}-grant processing cap; stopping.")
            break
        counts["iterations"] += 1

        # 2a) Enrich + eligibility via MCP.
        enrichment = registry["grant_sources"].call(action="enrich", grant=grant)
        eligibility = registry["grant_sources"].call(action="eligibility", grant=grant, profile=profile)
        log.info("tool_result: enrich source=%s, eligible=%s", enrichment.get("enrichment_source"), eligibility.get("eligible"))

        # 2b) GROUND with RTS Slack workspace context (the org's own history).
        gq = _grounding_query(grant, profile)
        log.info("tool_call: search_workspace_context query=%r", gq)
        yield AgentUpdate("tool_call", "search_workspace_context", {"tool": "search_workspace_context", "input": {"query": gq}})
        workspace_hits = registry["search_workspace_context"].call(query=gq)
        log.info("tool_result: RTS grounding -> %d workspace hit(s)", len(workspace_hits))
        yield AgentUpdate("tool_result", f"grounded '{grant.get('title')}' on {len(workspace_hits)} workspace hit(s)", {"tool": "search_workspace_context", "summary": f"{len(workspace_hits)} hits"})

        # 3) Fit-score using profile + workspace evidence.
        score, reason = _score_fit(config, grant, profile, enrichment, eligibility, workspace_hits, token_budget)

        # 4) Persist (dedupe) so /grant-scan won't repost and the draft button can retrieve.
        grant_id: int | None = None
        is_new = True
        if db_ok:
            try:
                grant_id, is_new = store.record_grant(
                    db_path,
                    workspace_id=workspace_id,
                    channel_id=channel_id,
                    source=str(grant.get("source") or "grants.gov"),
                    ext_id=str(grant.get("ext_id") or grant.get("title")),
                    title=str(grant.get("title")),
                    funder=grant.get("funder") or None,
                    amount=grant.get("amount") or None,
                    deadline=grant.get("deadline") or None,
                    url=grant.get("url") or None,
                    fit_score=score,
                    fit_reason=reason,
                    status="new",
                )
                if is_new:
                    counts["new"] += 1
                log.info("store.record_grant: grant_id=%s is_new=%s (%s)", grant_id, is_new, grant.get("title"))
            except Exception as exc:  # noqa: BLE001
                log.warning("store.record_grant failed (%s)", exc)

        card = {
            **grant,
            "grant_id": grant_id,
            "is_new": is_new,
            "fit_score": score,
            "fit_reason": reason,
            "eligible": eligibility.get("eligible"),
            "enrichment": enrichment,
            "workspace_hits": len(workspace_hits),
        }
        scored.append(card)

    # Rank best-fit first and emit cards.
    scored.sort(key=lambda c: c.get("fit_score", 0), reverse=True)
    for card in scored:
        counts["cards"] += 1
        yield AgentUpdate(
            "grant_card",
            f"[{card['fit_score']}] {card.get('title')} — {card.get('funder')}",
            card,
        )

    top = scored[0] if scored else None
    done_text = (
        f"Scored {len(scored)} grant(s) ({counts['new']} new, deduped in SQLite). "
        f"Top fit: {top['fit_score']}/100 — {top.get('title')}."
        if top
        else "No grants scored."
    )
    yield AgentUpdate(
        "done",
        done_text,
        {"counts": counts, "top_ext_id": top.get("ext_id") if top else None, "top_grant_id": top.get("grant_id") if top else None},
    )
