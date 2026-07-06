"""CLI harness — run the GrantHawk agent brain WITHOUT Slack.

Owner: agent-mcp-engineer (with qa-tester).

Critical for fast iteration and testing: the same `run_agent` the Bolt app
calls is exercised here from a terminal. No Slack tokens required.

Usage:
    python -m granthawk.cli search                 # full pipeline: cards + a chosen draft
    python -m granthawk.cli search --mission "youth literacy in rural Spain"
    python -m granthawk.cli draft <grant_id>       # draft one grant (DB grant_id, ext_id, or 1-based index)
    python -m granthawk.cli chat                    # interactive REPL against the agent

`search` persists discovered grants to SQLite (config.db_path) via store.py and
dedupes re-scans. `draft` resolves the grant from the store first (so the DB
grant_id lets the draft be saved), falling back to fresh MCP discovery.

Environment flags:
    GRANTHAWK_DEMO_MODE=1   Force the curated, on-mission grant fixtures instead
                            of the live Grants.gov query. Makes discovery
                            deterministic and clearly relevant for the demo/video,
                            regardless of network. (Read by tools/grant_sources_mcp.)
    ANTHROPIC_API_KEY       When absent, scoring/drafting use a sensible stub so
                            the pipeline still ranks and drafts convincingly.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

# Windows terminals default to cp1252; force UTF-8 so any non-ASCII grant text
# (funder names, summaries) prints without a UnicodeEncodeError killing the demo.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

from . import store
from .agent import AgentUpdate, run_agent
from .config import Config
from .tools import grant_sources_mcp

# A reasonable default demo profile so `search` runs with zero arguments.
_DEFAULT_PROFILE: dict[str, Any] = {
    "mission": "Improve digital literacy for youth in rural and underserved communities",
    "focus_areas": ["youth", "digital literacy", "education", "rural"],
    "budget_min": 10000,
    "budget_max": 100000,
    "geography": "rural EU and US",
}


def _print_update(u: AgentUpdate) -> None:
    """Render one AgentUpdate to stdout for the terminal (ASCII-safe)."""
    if u.kind == "grant_card":
        c = u.data or {}
        new_flag = "NEW" if c.get("is_new") else "seen"
        print()
        print(f"  +- [{c.get('fit_score')}/100] {c.get('title')}")
        print(f"  |  Funder:     {c.get('funder')}")
        print(f"  |  Amount:     {c.get('amount')}")
        print(f"  |  Deadline:   {c.get('deadline')}")
        print(f"  |  Eligible:   {c.get('eligible')}")
        print(f"  |  Grounding:  {c.get('workspace_hits')} Slack workspace hit(s)")
        print(f"  |  Why:        {c.get('fit_reason')}")
        print(f"  |  URL:        {c.get('url')}")
        print(f"  +- db grant_id: {c.get('grant_id')} ({new_flag})  ext_id: {c.get('ext_id')}")
    elif u.kind == "draft":
        d = u.data or {}
        print("\n" + "=" * 72)
        print(f"DRAFT - {d.get('title')}")
        print("=" * 72)
        print(d.get("markdown", ""))
        print("=" * 72)
    elif u.kind == "done":
        print(f"\n[done] {u.text}")
    elif u.kind == "error":
        print(f"\n[!] {u.text}", file=sys.stderr)
    elif u.kind in ("status", "tool_call", "tool_result"):
        marker = {"status": "*", "tool_call": ">", "tool_result": "<"}[u.kind]
        print(f"  {marker} {u.text}")


def _profile_from_args(args: argparse.Namespace) -> dict[str, Any]:
    profile = dict(_DEFAULT_PROFILE)
    if getattr(args, "mission", None):
        profile["mission"] = args.mission
    return profile


def _discover(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Discover grants for a profile via the MCP (focus-area + category scoped)."""
    focus = profile.get("focus_areas") or []
    if isinstance(focus, str):
        focus = [f.strip() for f in focus.split(",") if f.strip()]
    return grant_sources_mcp.discover_grants(
        query=str(profile.get("mission", "")),
        focus_areas=focus,
        mission=str(profile.get("mission", "")),
    )


def _resolve_grant(grant_id: str, profile: dict[str, Any]) -> tuple[dict[str, Any] | None, int | None]:
    """Resolve a grant + DB grant_id.

    Order: (1) a persisted store row by DB id; (2) a persisted row by ext_id;
    (3) fresh MCP discovery by ext_id or 1-based index (no DB id in that case).
    Returns (grant_dict | None, grant_id | None).
    """
    db = Config.from_env().db_path
    # (1)/(2): try the store first so drafts attach to the persisted grant_id.
    try:
        store.init_db(db)
        rows = store.list_grants(db, limit=200)
        if grant_id.isdigit():
            for r in rows:
                if int(r["id"]) == int(grant_id):
                    return dict(r), int(r["id"])
        for r in rows:
            if str(r.get("ext_id")) == str(grant_id):
                return dict(r), int(r["id"])
    except Exception:  # noqa: BLE001 — fall through to discovery
        pass

    # (3): fresh discovery from the MCP (Grants.gov), no persisted id.
    grants = _discover(profile)
    for g in grants:
        if str(g.get("ext_id")) == str(grant_id):
            return g, None
    if grant_id.isdigit():
        idx = int(grant_id) - 1
        if 0 <= idx < len(grants):
            return grants[idx], None
    return None, None


def _startup_notes() -> None:
    """Print unambiguous notes about demo mode / LLM availability for the demo."""
    import os

    if os.getenv("GRANTHAWK_DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        print("[demo] GRANTHAWK_DEMO_MODE=1 — using curated on-mission grant fixtures (deterministic).")
    if not Config.from_env().anthropic_api_key:
        print("[note] ANTHROPIC_API_KEY not set — using stub scorer/draft (LLM disabled).")
    print()


def _cmd_search(args: argparse.Namespace) -> int:
    if getattr(args, "demo", False):
        import os

        os.environ["GRANTHAWK_DEMO_MODE"] = "1"
    profile = _profile_from_args(args)
    _startup_notes()
    print(f"GrantHawk :: search  (mission: {profile['mission']!r})\n")

    top_card: dict[str, Any] | None = None
    saw_card = False
    for u in run_agent("find fresh grants for our mission", {"profile": profile}):
        _print_update(u)
        if u.kind == "grant_card":
            saw_card = True
            if top_card is None:  # cards arrive best-first
                top_card = u.data

    if not saw_card:
        print("\n(No grant cards produced.)")
        return 0

    # Draft the chosen (top-fit) grant to show the full pipeline end-to-end.
    if top_card and not args.no_draft:
        print(f"\nDrafting the top-fit grant: {top_card.get('title')} ...")
        for u in run_agent(
            "draft application",
            {"intent": "draft", "profile": profile, "grant": top_card, "grant_id": top_card.get("grant_id")},
        ):
            _print_update(u)
    return 0


def _cmd_draft(args: argparse.Namespace) -> int:
    profile = _profile_from_args(args)
    grant, grant_id = _resolve_grant(args.grant_id, profile)
    if grant is None:
        print(f"No grant found for id {args.grant_id!r}. "
              f"Run `search` first to persist grants (then use the db grant_id or ext_id).", file=sys.stderr)
        return 1
    ctx = {"intent": "draft", "profile": profile, "grant": grant, "grant_id": grant_id}
    for u in run_agent("draft application", ctx):
        _print_update(u)
    return 0


def _cmd_chat(args: argparse.Namespace) -> int:
    profile = _profile_from_args(args)
    print("GrantHawk chat — type a message, 'draft <id>' to draft, or 'quit'.\n")
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line.lower() in ("quit", "exit"):
            return 0
        if not line:
            continue
        if line.lower().startswith("draft "):
            grant, grant_id = _resolve_grant(line.split(None, 1)[1].strip(), profile)
            ctx = {"intent": "draft", "profile": profile, "grant": grant or {}, "grant_id": grant_id}
        else:
            ctx = {"profile": profile}
        for u in run_agent(line, ctx):
            _print_update(u)


def main(argv: list[str] | None = None) -> int:
    """Parse args and drive the agent loop, printing each AgentUpdate."""
    parser = argparse.ArgumentParser(prog="granthawk", description="GrantHawk agent CLI harness")
    parser.add_argument("--verbose", "-v", action="store_true", help="enable INFO logging (tool trace)")
    sub = parser.add_subparsers(dest="command")

    p_search = sub.add_parser("search", help="run the full discovery pipeline")
    p_search.add_argument("--mission", help="override the org mission for this run")
    p_search.add_argument("--no-draft", action="store_true", help="skip drafting the top grant")
    p_search.add_argument("--demo", action="store_true", help="force GRANTHAWK_DEMO_MODE (curated on-mission fixtures)")
    p_search.set_defaults(func=_cmd_search)

    p_draft = sub.add_parser("draft", help="draft one grant by id (ext_id or 1-based index)")
    p_draft.add_argument("grant_id", help="grant ext_id (e.g. RTS-2026-0731) or 1-based index")
    p_draft.add_argument("--mission", help="override the org mission for this run")
    p_draft.set_defaults(func=_cmd_draft)

    p_chat = sub.add_parser("chat", help="interactive REPL against the agent")
    p_chat.add_argument("--mission", help="override the org mission for this run")
    p_chat.set_defaults(func=_cmd_chat)

    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if not args.command:
        # Default to search so a bare invocation demonstrates the pipeline.
        args = parser.parse_args(["search"])
        args.verbose = False
        return _cmd_search(args)

    # `search` prints its own startup notes (it may flip --demo on); for the
    # other commands, surface demo/LLM state here.
    if args.command != "search":
        _startup_notes()

    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
