"""Application-draft tool — Claude generates a tailored grant-application skeleton.

Owner: agent-mcp-engineer.

Triggered by the "Draft application" button in Slack (or the CLI `draft`
command). Takes the org's mission profile plus a specific grant AND the org's own
Slack workspace context (RTS hits: past programs, impact numbers, prior
applications) and produces a structured first-draft application in Markdown:
    summary · org fit · project plan · budget justification · outcomes.

The workspace context is the whole selling point: the application is written in
the nonprofit's REAL voice, citing their REAL past outcomes — not generic
boilerplate. That evidence is injected into the prompt (and the stub) below.

Uses Claude (config.model; config.model_heavy only if reasoning clearly earns
it). Degrades gracefully to a clearly-labelled stub skeleton when no
ANTHROPIC_API_KEY is present, so the pipeline still produces a usable draft.
"""

from __future__ import annotations

import logging
from typing import Any

from ..config import MAX_OUTPUT_TOKENS, Config

log = logging.getLogger("granthawk.drafting")

TOOL_SCHEMA: dict[str, Any] = {
    "name": "draft_application",
    "description": (
        "Draft a tailored grant-application skeleton for a specific grant, using "
        "the nonprofit's mission profile. Returns Markdown with sections: summary, "
        "org fit, project plan, budget justification, and outcomes — ready to post "
        "in a Slack thread."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "grant": {"type": "object", "description": "The grant record to apply for."},
            "profile": {"type": "object", "description": "The org's mission profile."},
            "workspace_hits": {
                "type": "array",
                "items": {"type": "object"},
                "description": "RTS Slack workspace context hits (past programs, impact numbers, prior applications) to write in the org's real voice.",
            },
        },
        "required": ["grant", "profile"],
    },
}

_SYSTEM_PROMPT = (
    "You are a seasoned grant writer for small nonprofits. Write a concise, tailored "
    "FIRST-DRAFT application skeleton for the given grant and organization. Be specific "
    "to the grant's funder, focus, and eligibility; ground every claim in the org's "
    "mission profile AND, crucially, in the ORG'S OWN SLACK WORKSPACE HISTORY provided "
    "below — reuse their real program names, impact numbers, and phrasing so the draft "
    "reads in the organization's authentic voice with their real past outcomes. Do not "
    "invent hard figures — use bracketed placeholders like [INSERT ANNUAL BUDGET] where "
    "the org must supply data the workspace context does not already provide. Output "
    "GitHub-flavored Markdown only, with exactly these H2 sections in order: "
    "## Summary, ## Organizational Fit, ## Project Plan, ## Budget Justification, ## Expected Outcomes."
)


def _grant_lines(grant: dict[str, Any]) -> str:
    return "\n".join(
        f"- {label}: {grant.get(key) or 'N/A'}"
        for label, key in [
            ("Title", "title"),
            ("Funder", "funder"),
            ("Amount", "amount"),
            ("Deadline", "deadline"),
            ("Summary", "summary"),
            ("Eligibility", "eligibility"),
        ]
    )


def _profile_lines(profile: dict[str, Any]) -> str:
    focus = profile.get("focus_areas")
    if isinstance(focus, list):
        focus = ", ".join(focus)
    return "\n".join(
        f"- {label}: {value or 'N/A'}"
        for label, value in [
            ("Mission", profile.get("mission")),
            ("Focus areas", focus),
            ("Budget range", f"{profile.get('budget_min', '')}-{profile.get('budget_max', '')}".strip("-")),
            ("Geography", profile.get("geography")),
        ]
    )


def _workspace_lines(workspace_hits: list[dict[str, Any]] | None) -> str:
    """Render RTS workspace hits as an evidence block for the prompt/stub."""
    if not workspace_hits:
        return "(no workspace history available)"
    lines = []
    for h in workspace_hits:
        text = (h.get("text") or "").strip()
        if text:
            where = h.get("channel") or ""
            lines.append(f"- ({where}) {text}")
    return "\n".join(lines) or "(no workspace history available)"


def _stub_draft(
    grant: dict[str, Any],
    profile: dict[str, Any],
    reason: str,
    workspace_hits: list[dict[str, Any]] | None = None,
) -> str:
    """Deterministic fallback skeleton when Claude is unavailable.

    Still injects the org's real workspace evidence so the stub demonstrates the
    grounding even without an API key.
    """
    title = grant.get("title", "the grant")
    funder = grant.get("funder", "the funder")
    mission = profile.get("mission", "[INSERT MISSION]")
    evidence = _workspace_lines(workspace_hits)
    return (
        f"> _LLM disabled: {reason}. Structured stub, grounded in your workspace history — fill the brackets._\n\n"
        f"## Summary\n"
        f"[ORG NAME] requests support from {funder} under **{title}**. "
        f"Our mission: {mission}. This project advances that mission by [INSERT 1-2 SENTENCE HOOK].\n\n"
        f"## Organizational Fit\n"
        f"- Mission alignment: {mission}\n"
        f"- Focus areas: {profile.get('focus_areas', '[INSERT FOCUS AREAS]')}\n"
        f"- Geography served: {profile.get('geography', '[INSERT GEOGRAPHY]')}\n"
        f"- Track record (from your Slack workspace history):\n{evidence}\n\n"
        f"## Project Plan\n"
        f"1. [INSERT ACTIVITY 1] — [timeline]\n"
        f"2. [INSERT ACTIVITY 2] — [timeline]\n"
        f"3. [INSERT ACTIVITY 3] — [timeline]\n\n"
        f"## Budget Justification\n"
        f"- Requested amount: {grant.get('amount', '[INSERT AMOUNT]')}\n"
        f"- Personnel: [INSERT]\n- Program costs: [INSERT]\n- Overhead: [INSERT]\n\n"
        f"## Expected Outcomes\n"
        f"- [INSERT MEASURABLE OUTCOME 1 — reuse the impact numbers above]\n"
        f"- [INSERT MEASURABLE OUTCOME 2]\n"
        f"- Evaluation: [INSERT HOW YOU WILL MEASURE SUCCESS]\n"
    )


def draft_application(
    grant: dict[str, Any],
    profile: dict[str, Any],
    workspace_hits: list[dict[str, Any]] | None = None,
) -> str:
    """Generate a first-draft application skeleton as Markdown.

    `workspace_hits` are RTS Slack-workspace context records (the org's own past
    programs, impact numbers, prior applications) so the draft is written in the
    nonprofit's authentic voice. Calls Claude when ANTHROPIC_API_KEY is
    configured; otherwise returns a clearly-labelled stub (still grounded) so the
    pipeline never blocks on a missing key.
    """
    grant = grant if isinstance(grant, dict) else {}
    profile = profile if isinstance(profile, dict) else {}
    workspace_hits = workspace_hits if isinstance(workspace_hits, list) else []
    config = Config.from_env()

    if not config.anthropic_api_key:
        return _stub_draft(grant, profile, "no ANTHROPIC_API_KEY", workspace_hits)

    user_prompt = (
        "GRANT:\n" + _grant_lines(grant) + "\n\n"
        "ORGANIZATION PROFILE:\n" + _profile_lines(profile) + "\n\n"
        "ORG SLACK WORKSPACE HISTORY (write in this voice, reuse these real outcomes):\n"
        + _workspace_lines(workspace_hits) + "\n\n"
        "Write the first-draft application skeleton now."
    )

    try:
        import anthropic  # imported lazily so no key => no import cost

        client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        resp = client.messages.create(
            model=config.model,
            max_tokens=MAX_OUTPUT_TOKENS,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        log.info("drafting: generated %d chars via %s (grounded on %d workspace hit(s))", len(text), config.model, len(workspace_hits))
        return text.strip() or _stub_draft(grant, profile, "empty model response", workspace_hits)
    except Exception as exc:  # noqa: BLE001 — never break the pipeline on a draft
        log.warning("drafting: Claude call failed (%s); using stub", exc)
        return _stub_draft(grant, profile, f"Claude call failed: {exc}", workspace_hits)
