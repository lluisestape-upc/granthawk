#!/usr/bin/env python
"""deadline_digest.py — "grants closing soon" digest for GrantHawk.

Owner: backend-engineer.

WHY THIS EXISTS
---------------
Reinforces the autonomous "hawk watching for you" story: a scheduled summary of
upcoming grant deadlines posted straight into the channel. It queries the grants
GrantHawk already tracks and renders a clean Block Kit digest so a 2-person
nonprofit sees "these three grants close this week" without lifting a finger.

USAGE
-----
Dry run (offline, prints the digest blocks — no token needed):
    PYTHONPATH=src PYTHONIOENCODING=utf-8 \
        ./.venv/Scripts/python.exe scripts/deadline_digest.py --dry-run

Post the digest into the configured channel (needs SLACK_BOT_TOKEN):
    PYTHONPATH=src PYTHONIOENCODING=utf-8 \
        ./.venv/Scripts/python.exe scripts/deadline_digest.py

FLAGS
-----
    --within N        look-ahead window in days (default 30)
    --channel C0...   target channel (default: Config.channel_id from env)
    --db PATH         SQLite path (default: Config.db_path from env)
    --dry-run         print the digest blocks; makes NO API calls, needs NO token

SCHEDULING (this script stays a simple run-now tool; schedule it externally)
----------------------------------------------------------------------------
* Linux/macOS cron — daily at 08:00:
      0 8 * * *  cd /path/to/GrantHawk && \
          PYTHONPATH=src ./.venv/bin/python scripts/deadline_digest.py --within 30
* Windows Task Scheduler — a daily Basic Task running:
      powershell -Command "cd C:\\path\\to\\GrantHawk; \
          $env:PYTHONPATH='src'; .\\.venv\\Scripts\\python.exe \
          scripts\\deadline_digest.py --within 30"
* Slack-native — instead of running daily, post ONCE and let Slack deliver it
  later via chat.scheduleMessage (WebClient.chat_scheduleMessage(post_at=...))
  from your own scheduler; this tool posts immediately with chat_postMessage.

SECURITY
--------
No secrets in code. The bot token comes only from the environment via
``Config.from_env()``. ``--dry-run`` works fully offline with no token.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

# --- Make the package importable without install --------------------------
_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from granthawk import store  # noqa: E402
from granthawk.config import Config  # noqa: E402

# Reuse the app's fit emoji for visual consistency with the grant cards, if
# available. Fall back to a local copy so this script never hard-depends on the
# slack surface (which is another engineer's module).
try:  # pragma: no cover - trivial import guard
    from granthawk.slack_app import _fit_emoji as fit_emoji  # type: ignore
except Exception:  # noqa: BLE001

    def fit_emoji(score: int) -> str:
        if score >= 80:
            return "🟢"
        if score >= 55:
            return "🟡"
        return "🔴"


def _days_until(deadline: str) -> Optional[int]:
    """Whole days from today until an ISO ``deadline`` (YYYY-MM-DD), or None."""
    if not deadline:
        return None
    try:
        d = datetime.strptime(deadline[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    return (d - date.today()).days


def _urgency_emoji(days: Optional[int]) -> str:
    if days is None:
        return "🗓️"
    if days <= 3:
        return "🚨"
    if days <= 7:
        return "⏰"
    return "🗓️"


def _grant_line(grant: dict[str, Any]) -> str:
    """One mrkdwn line for a grant: title, funder, amount, days-left, fit."""
    title = grant.get("title") or "Untitled opportunity"
    funder = grant.get("funder") or "Unknown funder"
    amount = grant.get("amount") or "—"
    url = grant.get("url")
    deadline = grant.get("deadline") or ""
    score = int(grant.get("fit_score") or 0)

    days = _days_until(deadline)
    if days is None:
        when = f"deadline {deadline}" if deadline else "no deadline"
    elif days == 0:
        when = "*closes today*"
    elif days == 1:
        when = "*1 day left*"
    else:
        when = f"*{days} days left*"

    title_md = f"<{url}|{title}>" if url else title
    urgency = _urgency_emoji(days)
    fit = f"{fit_emoji(score)} {score}/100"
    return (
        f"{urgency} *{title_md}* — {funder} · {amount} · {when} · fit {fit}"
    )


def build_digest_blocks(
    grants: list[dict[str, Any]], *, within_days: int
) -> list[dict[str, Any]]:
    """Build the Block Kit digest. Friendly note when there are no grants."""
    header = {
        "type": "header",
        "text": {"type": "plain_text", "text": "🦅 Grants closing soon", "emoji": True},
    }
    blocks: list[dict[str, Any]] = [header]

    if not grants:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"No tracked grant deadlines in the next *{within_days}* "
                        "days. GrantHawk will keep watching. 👀"
                    ),
                },
            }
        )
        return blocks

    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        f"{len(grants)} grant(s) with deadlines in the next "
                        f"*{within_days}* days, soonest first:"
                    ),
                }
            ],
        }
    )
    blocks.append({"type": "divider"})
    for grant in grants:
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _grant_line(grant)},
            }
        )
    blocks.append({"type": "divider"})
    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "GrantHawk deadline digest · click a grant to open it",
                }
            ],
        }
    )
    return blocks


def _fallback_text(grants: list[dict[str, Any]], *, within_days: int) -> str:
    """Plain-text summary for notifications / clients without Block Kit."""
    if not grants:
        return f"🦅 No grant deadlines in the next {within_days} days."
    return f"🦅 Grants closing soon — {len(grants)} in the next {within_days} days."


def print_digest(blocks: list[dict[str, Any]]) -> None:
    """Render the digest to stdout for --dry-run (readable, not raw JSON)."""
    print("=" * 72)
    for block in blocks:
        btype = block.get("type")
        if btype == "header":
            print(f"\n## {block['text']['text']}")
        elif btype == "divider":
            print("-" * 72)
        elif btype == "section":
            print(block["text"]["text"])
        elif btype == "context":
            for el in block.get("elements", []):
                print(f"  {el.get('text', '')}")
    print("=" * 72)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Post a Block Kit digest of grants closing within N days.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--within", type=int, default=30, help="Look-ahead window in days (default 30).")
    p.add_argument("--channel", default=None, help="Target channel ID (default: GRANTHAWK_CHANNEL_ID).")
    p.add_argument("--db", default=None, help="SQLite DB path (default: GRANTHAWK_DB_PATH).")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the digest without calling Slack. Works offline, no token.",
    )
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    cfg = Config.from_env()

    db_path = args.db or cfg.db_path
    channel = args.channel or cfg.channel_id

    # Query the grants GrantHawk tracks for this channel scope. workspace_id and
    # channel_id default to "" in the store; the demo scope uses those defaults.
    grants = store.list_upcoming_deadlines(
        db_path,
        channel_id=channel or "",
        within_days=args.within,
    )
    # If nothing matched the scoped channel, fall back to the unscoped default
    # so a freshly-seeded demo DB still renders something.
    if not grants and channel:
        grants = store.list_upcoming_deadlines(db_path, within_days=args.within)

    blocks = build_digest_blocks(grants, within_days=args.within)
    text = _fallback_text(grants, within_days=args.within)

    # --- Dry run: fully offline, no token ----------------------------------
    if args.dry_run:
        print(f"[db={db_path}] [channel={channel or '(unset)'}] [within={args.within}d]")
        print_digest(blocks)
        print(f"\n[dry-run] Would post the above to {channel or '(no channel set)'}.")
        return 0

    # --- Live run ----------------------------------------------------------
    if not channel:
        print(
            "ERROR: no target channel. Pass --channel C0XXXXXXX or set "
            "GRANTHAWK_CHANNEL_ID. To preview offline, use --dry-run.",
            file=sys.stderr,
        )
        return 2

    if not cfg.slack_bot_token:
        print(
            "ERROR: no Slack bot token. Set SLACK_BOT_TOKEN (xoxb-...) in your "
            "environment or .env, then re-run. To preview offline, use --dry-run.",
            file=sys.stderr,
        )
        return 2

    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    client = WebClient(token=cfg.slack_bot_token)
    try:
        resp = client.chat_postMessage(channel=channel, text=text, blocks=blocks)
    except SlackApiError as exc:
        err = exc.response.get("error", "unknown_error")
        print(f"ERROR: Slack API call failed: {err}", file=sys.stderr)
        if err in ("not_in_channel", "channel_not_found"):
            print(
                "  Hint: invite the bot to the channel (/invite @GrantHawk) "
                "and confirm the channel ID.",
                file=sys.stderr,
            )
        return 3

    print(f"Posted digest to {channel} (ts={resp.get('ts', '?')}, {len(grants)} grant(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
