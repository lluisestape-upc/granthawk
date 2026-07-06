#!/usr/bin/env python
"""seed_workspace.py — one-command Slack workspace seeder for GrantHawk.

Owner: backend-engineer.

WHY THIS EXISTS
---------------
GrantHawk's differentiator is that RTS (``assistant.search.context``) grounds
fit-scoring and drafting in the org's OWN Slack history. For the demo to show
REAL workspace hits on camera — and for judges (testing@devpost.com) to
reproduce it — the target channel must actually contain that history.

This script posts the demo nonprofit's history into a channel so RTS has real
content to index. The messages are read FROM the same fixture the RTS fallback
path grounds on (``src/granthawk/tools/fixtures/workspace_context.json``) so the
live workspace and the offline demo stay in sync — same numbers, same phrasing
("served 240 kids across 6 rural schools", the $40k Digital Bridges Fund award,
the 501(c)(3) note, the mission line).

USAGE
-----
Dry run (offline, no token needed — prints the full seed plan):
    PYTHONPATH=src PYTHONIOENCODING=utf-8 \
        ./.venv/Scripts/python.exe scripts/seed_workspace.py --dry-run

Live seed into the configured channel (needs SLACK_BOT_TOKEN in env/.env):
    PYTHONPATH=src PYTHONIOENCODING=utf-8 \
        ./.venv/Scripts/python.exe scripts/seed_workspace.py

Live seed into a specific channel:
    PYTHONPATH=src PYTHONIOENCODING=utf-8 \
        ./.venv/Scripts/python.exe scripts/seed_workspace.py --channel C0XXXXXXX

FLAGS
-----
    --channel C0...   target channel (default: Config.channel_id from env)
    --dry-run         print what would be posted; makes NO API calls and needs
                      NO token (works fully offline for testing)
    --delay SECONDS   pause between posts (default 1.0) so RTS indexes each
                      message as a distinct hit and to be gentle on rate limits
    --force           skip the idempotency check and seed even if the marker is
                      already present (re-posts the whole set)

IDEMPOTENCY
-----------
The bot's first post is a hidden marker (``SEED_MARKER``). On a live run the
script scans recent channel history for that marker and, unless ``--force`` is
given, refuses to double-seed. If the history read fails (missing scope, etc.)
it warns and proceeds — so worst case a re-run re-posts the full set.

SECURITY
--------
No secrets in code. The bot token comes only from the environment via
``Config.from_env()``. With no token and not ``--dry-run`` the script prints a
clear instruction and exits non-zero.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

# --- Locate the fixture and config regardless of CWD ----------------------
# scripts/ is a sibling of src/; make the package importable without install.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from granthawk.config import Config  # noqa: E402  (after sys.path shim)

FIXTURE_PATH = _SRC / "granthawk" / "tools" / "fixtures" / "workspace_context.json"

# A zero-width-space sentinel appended to the first seed message so we can detect
# a prior seeding run without cluttering the visible text. Kept obscure on
# purpose; matched by substring in the history scan.
SEED_MARKER = "​[granthawk-seed]"


def load_seed_messages(fixture_path: Path = FIXTURE_PATH) -> list[dict[str, Any]]:
    """Read seed messages from the RTS fixture and shape them for posting.

    The fixture's ``hits`` are ContextHit-shaped records (type/channel/user/
    text/...). We map each to a postable message that preserves the real
    numbers/phrasing and attributes the source channel + author inline, since a
    single seed channel can't reproduce the original per-channel layout.
    """
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    hits = data.get("hits", [])
    messages: list[dict[str, Any]] = []
    for hit in hits:
        text = (hit.get("text") or "").strip()
        if not text:
            continue
        origin_channel = hit.get("channel") or ""
        user = hit.get("user") or ""
        hit_type = hit.get("type") or "message"

        # Build a lightly-attributed message so the seeded channel reads like a
        # real recap thread while keeping the fixture's exact evidence intact.
        prefix_bits = []
        if origin_channel:
            prefix_bits.append(origin_channel)
        if user:
            prefix_bits.append(user)
        header = " · ".join(prefix_bits)

        if hit_type == "file":
            body = f":page_facing_up: {text}"
        else:
            body = text
        display = f"*{header}*\n{body}" if header else body

        messages.append(
            {
                "text": display,
                "origin_channel": origin_channel,
                "user": user,
                "type": hit_type,
            }
        )
    return messages


def _already_seeded(client: Any, channel: str, *, scan_limit: int = 200) -> bool:
    """Return True if the seed marker is already present in recent history.

    Best-effort: on any API/scope error we warn and return False so seeding can
    still proceed (a re-run then re-posts, which is documented behavior).
    """
    try:
        resp = client.conversations_history(channel=channel, limit=scan_limit)
    except Exception as exc:  # noqa: BLE001 — degrade gracefully
        print(
            f"  ! Could not read channel history for the idempotency check "
            f"({exc}). Proceeding; a re-run may re-post the seed set.",
            file=sys.stderr,
        )
        return False
    for msg in resp.get("messages", []):
        if SEED_MARKER in (msg.get("text") or ""):
            return True
    return False


def print_plan(channel: str, messages: list[dict[str, Any]], *, delay: float) -> None:
    """Print the full seed plan (used by --dry-run and as a live preamble)."""
    target = channel or "(none — pass --channel or set GRANTHAWK_CHANNEL_ID)"
    print("=" * 72)
    print("GrantHawk workspace seeder — seed plan")
    print("=" * 72)
    print(f"Target channel : {target}")
    print(f"Messages       : {len(messages)}")
    print(f"Delay between  : {delay}s")
    print(f"Fixture source : {FIXTURE_PATH}")
    print("-" * 72)
    for i, msg in enumerate(messages, start=1):
        marker = "  (+ hidden seed marker)" if i == 1 else ""
        print(f"\n[{i}/{len(messages)}] type={msg['type']}{marker}")
        for line in msg["text"].splitlines():
            print(f"    {line}")
    print("\n" + "-" * 72)
    print(f"Total: {len(messages)} messages would be posted to {target}.")
    print("=" * 72)


def seed(
    client: Any,
    channel: str,
    messages: list[dict[str, Any]],
    *,
    delay: float,
) -> int:
    """Post the seed messages to ``channel``. Returns the count posted."""
    posted = 0
    for i, msg in enumerate(messages, start=1):
        text = msg["text"]
        if i == 1:
            # Append the hidden marker to the first message for idempotency.
            text = f"{text}{SEED_MARKER}"
        resp = client.chat_postMessage(channel=channel, text=text)
        ts = resp.get("ts", "?")
        print(f"  [{i}/{len(messages)}] posted (ts={ts})")
        posted += 1
        if i < len(messages) and delay > 0:
            time.sleep(delay)
    return posted


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Seed a Slack channel with the demo nonprofit's history so "
        "RTS grounds on real workspace content.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--channel",
        default=None,
        help="Target channel ID (default: GRANTHAWK_CHANNEL_ID from env).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the seed plan without calling Slack. Works offline, no token.",
    )
    p.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds to pause between posts (default: 1.0).",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Seed even if the channel already appears seeded.",
    )
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)

    messages = load_seed_messages()
    if not messages:
        print("No seed messages found in the fixture — nothing to do.", file=sys.stderr)
        return 1

    cfg = Config.from_env()
    channel = args.channel or cfg.channel_id

    # --- Dry run: fully offline, no token required -------------------------
    if args.dry_run:
        print_plan(channel, messages, delay=args.delay)
        print("\n[dry-run] No messages were posted.")
        return 0

    # --- Live run: require a channel and a bot token -----------------------
    if not channel:
        print(
            "ERROR: no target channel. Pass --channel C0XXXXXXX or set "
            "GRANTHAWK_CHANNEL_ID in your environment/.env.",
            file=sys.stderr,
        )
        return 2

    if not cfg.slack_bot_token:
        print(
            "ERROR: no Slack bot token. Set SLACK_BOT_TOKEN (xoxb-...) in your "
            "environment or .env, then re-run. To preview offline without a "
            "token, use --dry-run.",
            file=sys.stderr,
        )
        return 2

    # Import the SDK only on the live path so --dry-run never needs it.
    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    client = WebClient(token=cfg.slack_bot_token)

    print_plan(channel, messages, delay=args.delay)
    print()

    if not args.force and _already_seeded(client, channel):
        print(
            f"Channel {channel} already contains the GrantHawk seed marker — "
            "skipping to avoid double-seeding. Use --force to seed anyway."
        )
        return 0

    print(f"Seeding {len(messages)} messages into {channel} ...")
    try:
        posted = seed(client, channel, messages, delay=args.delay)
    except SlackApiError as exc:
        err = exc.response.get("error", "unknown_error")
        print(f"ERROR: Slack API call failed: {err}", file=sys.stderr)
        if err in ("not_in_channel", "channel_not_found"):
            print(
                "  Hint: invite the bot to the channel first "
                "(/invite @GrantHawk) and confirm the channel ID.",
                file=sys.stderr,
            )
        return 3

    print(f"\nDone — seeded {posted} messages into {channel}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
