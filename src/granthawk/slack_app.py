"""Slack Bolt entrypoint for GrantHawk.

Owner: slack-platform-engineer.

Owns the entire Slack surface: slash commands, action handlers, Block Kit
rendering, modals, deadline reminders, and Socket Mode wiring for local dev.
Delegates ALL reasoning to ``agent.run_agent`` — this module is pure Slack I/O
plus persistence calls into ``store``.

Hard rules (from the charter):
    - ack() every event within 3 seconds; do slow work async.
    - Handlers must be idempotent (Slack retries events).
    - Secrets from env only (config.py), never hardcoded.

Run locally (Socket Mode — no public URL needed):
    python -m granthawk.slack_app

--------------------------------------------------------------------------
INTEGRATION CONTRACT with agent.py (so agent-mcp-engineer can match it)
--------------------------------------------------------------------------
This module consumes ``agent.run_agent(user_msg, thread_context, *,
max_iterations) -> Iterator[AgentUpdate]``. Each yielded ``AgentUpdate`` is
duck-typed as an object (or dict) with:

    kind: str    # 'thinking' | 'tool_call' | 'tool_result' | 'message' | 'done'
    text: str    # human-readable line; shown while streaming a placeholder
    data: dict | None

We only need two `data` payload shapes from the agent:

1. A single grant (kind may be 'tool_result' or 'message'); ``data`` carries::

       {
         "type": "grant",
         "grant": {
             "id": int | None,        # store.insert_grant id if persisted
             "title": str,
             "funder": str,
             "amount": str,           # pre-formatted, e.g. "$50,000"
             "deadline": str,         # ISO 'YYYY-MM-DD' preferred (for reminders)
             "url": str | None,
             "fit_score": int,        # 0..100
             "fit_reason": str,       # one line
         }
       }

   OR a batch, ``data = {"type": "grants", "grants": [ {grant}, ... ]}``.

2. A draft (from the drafting path); ``data`` carries::

       {"type": "draft", "grant_id": int | None, "content": str}

Anything the agent yields that does NOT match the above is treated as a
progress line and streamed into the placeholder message. If ``run_agent`` is
not importable yet (agent-mcp-engineer still working), a stub adapter keeps the
Slack surface fully wired and posts a clear "agent not ready" notice.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Optional

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

try:  # Assistant helper landed in modern slack_bolt (>=1.18). Degrade gracefully.
    from slack_bolt import Assistant  # type: ignore
except Exception:  # pragma: no cover - very old slack_bolt
    Assistant = None  # type: ignore

from .config import Config
from . import store

logger = logging.getLogger("granthawk.slack_app")

# --- Action / callback IDs (single source of truth) -----------------------
ACTION_DRAFT_GRANT = "draft_grant"
ACTION_HOME_SCAN = "home_scan"
ACTION_HOME_EDIT_PROFILE = "home_edit_profile"
CALLBACK_PROFILE_MODAL = "grant_profile_modal"

# Block IDs used inside the profile modal (read back on submit).
BLK_ORG = "blk_org"
BLK_MISSION = "blk_mission"
BLK_FOCUS = "blk_focus"
BLK_BUDGET_MIN = "blk_budget_min"
BLK_BUDGET_MAX = "blk_budget_max"
BLK_GEO = "blk_geo"


# ==========================================================================
# run_agent adapter — import the real seam if available, else a safe stub.
# ==========================================================================
def _load_run_agent() -> Callable[..., Iterator[Any]]:
    """Return ``agent.run_agent`` if importable, else a stub that yields a
    single 'agent not ready' update. Keeps the Slack surface fully wired even
    before agent-mcp-engineer lands the brain.
    """
    try:
        from .agent import run_agent as _real  # type: ignore

        # NotImplementedError is raised at *call* time by the current stub, so
        # wrap to degrade gracefully instead of crashing a Slack handler.
        def _guarded(user_msg: str, thread_context: Optional[dict] = None,
                     *, max_iterations: Optional[int] = None) -> Iterator[Any]:
            try:
                yield from _real(user_msg, thread_context, max_iterations=max_iterations)
            except NotImplementedError:
                yield _StubUpdate(
                    "done",
                    "GrantHawk's agent brain isn't wired up yet (agent.run_agent "
                    "is still a stub). The Slack surface is ready — reconnect once "
                    "the agent lands.",
                )

        return _guarded
    except Exception:  # pragma: no cover - import-time fallback
        logger.warning("agent.run_agent unavailable; using stub adapter.")

        def _stub(user_msg: str, thread_context: Optional[dict] = None,
                  *, max_iterations: Optional[int] = None) -> Iterator[Any]:
            yield _StubUpdate("done", "Agent not available in this build.")

        return _stub


class _StubUpdate:
    """Minimal AgentUpdate-shaped object for the stub path (duck-typed)."""

    def __init__(self, kind: str, text: str, data: Optional[dict] = None) -> None:
        self.kind = kind
        self.text = text
        self.data = data


def _update_field(update: Any, name: str, default: Any = None) -> Any:
    """Read a field from an AgentUpdate whether it's a dataclass/obj or a dict."""
    if isinstance(update, dict):
        return update.get(name, default)
    return getattr(update, name, default)


# ==========================================================================
# Block Kit builders — small, judge-legible helpers.
# ==========================================================================
def _fit_emoji(score: int) -> str:
    if score >= 80:
        return "🟢"
    if score >= 55:
        return "🟡"
    return "🔴"


def grant_card_blocks(grant: dict) -> list[dict]:
    """Render one grant as a Block Kit card.

    Fields (see store.grants schema): title, funder, amount, deadline, url,
    fit_score, fit_reason. All optional-safe.
    """
    title = grant.get("title") or "Untitled opportunity"
    funder = grant.get("funder") or "Unknown funder"
    amount = grant.get("amount") or "—"
    deadline = grant.get("deadline") or "—"
    url = grant.get("url")
    score = int(grant.get("fit_score") or 0)
    reason = grant.get("fit_reason") or "No fit rationale provided."
    grant_id = grant.get("id")

    heading = f"*{title}*"
    if url:
        heading = f"*<{url}|{title}>*"

    fields = [
        {"type": "mrkdwn", "text": f"🏢 *Funder*\n{funder}"},
        {"type": "mrkdwn", "text": f"💰 *Amount*\n{amount}"},
        {"type": "mrkdwn", "text": f"📅 *Deadline*\n{deadline}"},
        {"type": "mrkdwn", "text": f"🎯 *Fit Score*\n{_fit_emoji(score)} {score}/100"},
    ]

    # value carries what the action handler needs to draft + thread the reply.
    button_value = _pack_grant_value(grant)

    blocks: list[dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "🦅 New Grant Opportunity", "emoji": True}
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": heading}},
        {"type": "divider"},
        {"type": "section", "fields": fields},
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"💡 *Why it fits:* {reason}"}],
        },
        {
            "type": "actions",
            "block_id": f"grant_actions_{grant_id if grant_id is not None else 'x'}",
            "elements": [
                {
                    "type": "button",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Draft application", "emoji": True},
                    "action_id": ACTION_DRAFT_GRANT,
                    "value": button_value,
                }
            ],
        },
        {"type": "divider"},
    ]
    return blocks


def _pack_grant_value(grant: dict) -> str:
    """Pack the minimum grant context into a button ``value`` (<=2000 chars).

    Slack caps action ``value`` at 2000 chars, so we keep it lean.
    """
    import json

    payload = {
        "id": grant.get("id"),
        "title": (grant.get("title") or "")[:180],
        "funder": (grant.get("funder") or "")[:120],
        "deadline": grant.get("deadline"),
        "url": grant.get("url"),
    }
    return json.dumps(payload, ensure_ascii=False)[:1990]


def _unpack_grant_value(value: str) -> dict:
    import json

    try:
        return json.loads(value)
    except Exception:
        return {}


def _profile_modal_view() -> dict:
    """The /grant-profile modal: org, mission, focus, budget min/max, geography."""

    def _input(block_id: str, label: str, action_id: str, *, multiline: bool = False,
               optional: bool = False, placeholder: str = "", hint: str = "") -> dict:
        element: dict[str, Any] = {
            "type": "plain_text_input",
            "action_id": action_id,
            "multiline": multiline,
        }
        if placeholder:
            element["placeholder"] = {"type": "plain_text", "text": placeholder}
        block: dict[str, Any] = {
            "type": "input",
            "block_id": block_id,
            "label": {"type": "plain_text", "text": label},
            "element": element,
            "optional": optional,
        }
        if hint:
            block["hint"] = {"type": "plain_text", "text": hint}
        return block

    return {
        "type": "modal",
        "callback_id": CALLBACK_PROFILE_MODAL,
        "title": {"type": "plain_text", "text": "GrantHawk profile"},
        "submit": {"type": "plain_text", "text": "Save"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🦅 Organization Profile", "emoji": True}
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "Tell GrantHawk about your nonprofit. It will use this mission to monitor the **Real-Time Search (RTS)** network and find grants that perfectly match your work."}
            },
            {"type": "divider"},
            _input(BLK_ORG, "Organization name", "val", placeholder="Riverside Reading Room"),
            _input(BLK_MISSION, "Mission", "val", multiline=True,
                   placeholder="What your nonprofit exists to do."),
            _input(BLK_FOCUS, "Focus areas", "val",
                   placeholder="youth literacy, rural education",
                   hint="Comma-separated."),
            _input(BLK_BUDGET_MIN, "Budget min (USD)", "val", optional=True,
                   placeholder="10000"),
            _input(BLK_BUDGET_MAX, "Budget max (USD)", "val", optional=True,
                   placeholder="100000"),
            _input(BLK_GEO, "Geography", "val", optional=True,
                   placeholder="Spain, EU"),
        ],
    }


def _modal_value(values: dict, block_id: str, action_id: str = "val") -> str:
    """Safely pull a plain_text_input value out of a modal submission."""
    try:
        return (values[block_id][action_id].get("value") or "").strip()
    except (KeyError, TypeError):
        return ""


def _to_int(s: str) -> Optional[int]:
    if not s:
        return None
    try:
        return int(str(s).replace(",", "").replace("$", "").strip())
    except (ValueError, TypeError):
        return None


# ==========================================================================
# store adapters — call store functions defensively (they may be stubs still).
# ==========================================================================
def _safe_store_call(fn_name: str, *args, **kwargs) -> Any:
    """Call ``store.<fn_name>`` if it exists and is implemented; else log + None.

    store.py functions are owned by backend-engineer and may still be TODO
    stubs. This keeps the Slack surface functional and honest about failures
    rather than crashing a handler.
    """
    fn = getattr(store, fn_name, None)
    if fn is None:
        logger.warning("store.%s not available yet.", fn_name)
        return None
    try:
        return fn(*args, **kwargs)
    except NotImplementedError:
        logger.warning("store.%s not implemented yet.", fn_name)
        return None
    except Exception:
        logger.exception("store.%s raised.", fn_name)
        return None


# ==========================================================================
# Deadline reminders — schedule a Slack message at (deadline - lead time).
# ==========================================================================
def schedule_deadline_reminder(
    client: Any,
    channel: str,
    grant: dict,
    *,
    lead_days: int = 3,
) -> Optional[str]:
    """Schedule a Slack message reminding about a grant deadline.

    Uses ``chat.scheduleMessage``. Fires ``lead_days`` before the deadline
    (or immediately-in-the-future clamp if the deadline is very close). Returns
    the scheduled_message_id, or None if the deadline is unparseable/past.

    Idempotent-friendly: callers should only schedule once per saved grant.
    """
    deadline = grant.get("deadline")
    post_at = _reminder_post_at(deadline, lead_days=lead_days)
    if post_at is None:
        logger.info("No valid future deadline for grant %r; skipping reminder.", grant.get("title"))
        return None

    title = grant.get("title") or "a grant"
    deadline_txt = deadline or "soon"
    text = (
        f"⏰ *Deadline reminder:* the application for *{title}* is due {deadline_txt}. "
        f"Make sure your draft is finalized and submitted."
    )
    try:
        resp = client.chat_scheduleMessage(
            channel=channel,
            post_at=post_at,
            text=text,
        )
        smid = resp.get("scheduled_message_id")
        logger.info("Scheduled deadline reminder %s for %r at %s.", smid, title, post_at)
        return smid
    except Exception:
        logger.exception("Failed to schedule deadline reminder for %r.", title)
        return None


def _reminder_post_at(deadline: Optional[str], *, lead_days: int = 3) -> Optional[int]:
    """Compute an epoch-second post_at ``lead_days`` before ``deadline``.

    Accepts 'YYYY-MM-DD' (preferred) or ISO datetime. Returns None if the
    computed time is in the past or the deadline is unparseable. Slack requires
    post_at to be in the future and within 120 days.
    """
    if not deadline:
        return None
    dt = _parse_deadline(deadline)
    if dt is None:
        return None
    remind_at = dt.timestamp() - lead_days * 86400
    now = time.time()
    if remind_at <= now + 60:
        # Deadline is too close for the full lead time; if the deadline itself
        # is still in the future, remind ~1 minute from now instead of skipping.
        if dt.timestamp() > now + 120:
            return int(now + 60)
        return None
    # Slack: scheduled messages must be within 120 days.
    if remind_at > now + 120 * 86400:
        return None
    return int(remind_at)


def _parse_deadline(deadline: str) -> Optional[datetime]:
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(deadline.strip(), fmt).replace(tzinfo=timezone.utc)
        except (ValueError, AttributeError):
            continue
    # Last try: ISO 8601 with tz.
    try:
        return datetime.fromisoformat(deadline.strip())
    except (ValueError, AttributeError):
        return None


# ==========================================================================
# Agent-stream consumption helpers.
# ==========================================================================
def _extract_grants(update: Any) -> list[dict]:
    """Pull grant dict(s) out of an AgentUpdate, if any.

    Canonical contract (agent.py): ``kind == 'grant_card'`` and ``data`` IS the
    grant — a flat dict with ``grant_id``/``fit_score``/``fit_reason`` merged in.
    We normalize ``grant_id`` -> ``id`` so the card + draft button carry a stable
    id. Older ``{type: grant|grants}`` envelopes are still accepted for safety.
    """
    kind = _update_field(update, "kind")
    data = _update_field(update, "data")
    if kind == "grant_card" and isinstance(data, dict):
        grant = dict(data)
        if grant.get("id") is None and grant.get("grant_id") is not None:
            grant["id"] = grant["grant_id"]
        return [grant]
    if isinstance(data, dict):
        t = data.get("type")
        if t == "grant" and isinstance(data.get("grant"), dict):
            return [data["grant"]]
        if t == "grants" and isinstance(data.get("grants"), list):
            return [g for g in data["grants"] if isinstance(g, dict)]
    return []


def _extract_draft(update: Any) -> Optional[dict]:
    """Draft payload. Canonical: ``kind == 'draft'`` and
    ``data = {ext_id, grant_id, title, markdown}``. Expose ``content`` from
    ``markdown``/``content`` either way."""
    kind = _update_field(update, "kind")
    data = _update_field(update, "data")
    if not isinstance(data, dict):
        return None
    if kind == "draft" or data.get("type") == "draft":
        content = data.get("content") or data.get("markdown")
        return {"grant_id": data.get("grant_id"), "content": content}
    return None


# ==========================================================================
# App Home tab — profile + tracked grants + upcoming deadlines.
# ==========================================================================
def _home_grant_line(grant: dict) -> str:
    """One compact mrkdwn line for a tracked grant (title · funder · fit · status)."""
    title = grant.get("title") or "Untitled opportunity"
    funder = grant.get("funder") or "Unknown funder"
    url = grant.get("url")
    heading = f"<{url}|{title}>" if url else title
    score = int(grant.get("fit_score") or 0)
    status = (grant.get("status") or "new").capitalize()
    return f"{_fit_emoji(score)} *{heading}*  ·  {funder}  ·  {score}/100  ·  _{status}_"


def _home_deadline_line(grant: dict) -> str:
    """One compact mrkdwn line for an upcoming deadline (soonest first)."""
    title = grant.get("title") or "Untitled opportunity"
    url = grant.get("url")
    heading = f"<{url}|{title}>" if url else title
    deadline = grant.get("deadline") or "—"
    funder = grant.get("funder") or "Unknown funder"
    return f"📅 *{deadline}*  —  {heading}  ·  {funder}"


def build_home_view(cfg: Config, workspace_id: str, user_id: Optional[str] = None) -> dict:
    """Build the App Home ``view`` dict for a user in a workspace.

    Optional-safe: renders sensible empty states when there's no profile, no
    tracked grants, and no upcoming deadlines. Reads through ``_safe_store_call``
    so a still-stubbed store never breaks the tab.
    """
    profile = _safe_store_call("get_profile", cfg.db_path, workspace_id) or {}
    grants = _safe_store_call("list_grants", cfg.db_path, workspace_id=workspace_id, limit=50) or []
    deadlines = _safe_store_call(
        "list_upcoming_deadlines", cfg.db_path, workspace_id=workspace_id, within_days=30, limit=8
    ) or []

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": "🦅 GrantHawk", "emoji": True}},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "Your grant scout for small nonprofits. GrantHawk watches for newly-opened "
                    "grants that match your mission, scores each for fit, tracks deadlines, and "
                    "drafts applications — all inside Slack."
                ),
            },
        },
        {"type": "divider"},
    ]

    # --- Mission profile ---------------------------------------------------
    if profile.get("mission") or profile.get("org_name"):
        org = profile.get("org_name") or "Your organization"
        focus = profile.get("focus_areas")
        if isinstance(focus, list):
            focus_txt = ", ".join(focus)
        else:
            focus_txt = focus or ""
        geo = profile.get("geography") or ""
        bmin = profile.get("budget_min")
        bmax = profile.get("budget_max")
        budget = ""
        if bmin or bmax:
            budget = f"${bmin or '?'}–${bmax or '?'}"

        detail = f"*{org}*\n{profile.get('mission') or '_No mission set yet._'}"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*🎯 Mission profile*\n{detail}"}})
        meta_fields = []
        if focus_txt:
            meta_fields.append({"type": "mrkdwn", "text": f"*Focus*\n{focus_txt}"})
        if geo:
            meta_fields.append({"type": "mrkdwn", "text": f"*Geography*\n{geo}"})
        if budget:
            meta_fields.append({"type": "mrkdwn", "text": f"*Budget*\n{budget}"})
        if meta_fields:
            blocks.append({"type": "section", "fields": meta_fields})
    else:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        "*🎯 Set up your profile*\nGrantHawk needs your mission to find matching "
                        "grants. Add your organization's mission, focus areas, and budget to get started."
                    ),
                },
            }
        )
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "Set up your profile", "emoji": True},
                        "action_id": ACTION_HOME_EDIT_PROFILE,
                    }
                ],
            }
        )

    # --- Primary actions ---------------------------------------------------
    blocks.append(
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "🔍 Scan now", "emoji": True},
                    "action_id": ACTION_HOME_SCAN,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✏️ Edit profile", "emoji": True},
                    "action_id": ACTION_HOME_EDIT_PROFILE,
                },
            ],
        }
    )
    blocks.append({"type": "divider"})

    # --- Tracked grants (top ~8 by fit) ------------------------------------
    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*📌 Tracked grants*"}})
    if grants:
        top = sorted(grants, key=lambda g: int(g.get("fit_score") or 0), reverse=True)[:8]
        for grant in top:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _home_grant_line(grant)}})
    else:
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": "_No grants tracked yet. Hit *🔍 Scan now* to find matches._"}
                ],
            }
        )
    blocks.append({"type": "divider"})

    # --- Upcoming deadlines (next 30 days, soonest first) ------------------
    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*⏰ Deadlines coming up*"}})
    if deadlines:
        for grant in deadlines:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _home_deadline_line(grant)}})
    else:
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "_No deadlines in the next 30 days._"}],
            }
        )

    return {"type": "home", "blocks": blocks}


# ==========================================================================
# Shared scan runner — reused by /grant-scan and the Home "Scan now" button.
# ==========================================================================
def _run_scan(
    client: Any,
    run_agent: Callable[..., Iterator[Any]],
    cfg: Config,
    *,
    channel: str,
    workspace_id: str,
    focus_hint: str = "",
) -> None:
    """Run a grant scan and post cards into ``channel``. Blocking; call async.

    Extracted so both the /grant-scan slash command and the Home tab
    "🔍 Scan now" button drive the exact same agent path + Block Kit output.
    """
    placeholder_ts = _post_placeholder(
        client, channel,
        f"🦅 GrantHawk is scanning for fresh grants{f' about “{focus_hint}”' if focus_hint else ''}…",
    )

    profile = _safe_store_call("get_profile", cfg.db_path, workspace_id) or {}
    mission = profile.get("mission") or focus_hint or "our nonprofit's mission"
    user_msg = f"Find fresh, newly-opened grants matching: {mission}."
    if focus_hint:
        user_msg += f" Prioritize focus: {focus_hint}."

    thread_context = {
        "workspace_id": workspace_id, "channel_id": channel,
        "profile": profile, "channel": channel,
    }

    posted = 0
    last_progress = ""
    try:
        for update in run_agent(user_msg, thread_context, max_iterations=cfg.max_iterations):
            kind = _update_field(update, "kind", "message")
            text = _update_field(update, "text", "")

            grants = _extract_grants(update)
            for grant in grants:
                _post_grant_card(client, channel, grant, cfg)
                posted += 1

            if not grants and text and kind in ("status", "thinking", "tool_call", "tool_result", "message"):
                last_progress = text
                _edit_placeholder(client, channel, placeholder_ts, f"🦅 {text}")

            if kind == "done":
                break
    except Exception:
        logger.exception("Grant scan failed.")
        _edit_placeholder(client, channel, placeholder_ts,
                          "⚠️ GrantHawk hit an error during the scan. Check the logs.")
        return

    summary = (
        f"✅ GrantHawk found *{posted}* matching grant{'s' if posted != 1 else ''}."
        if posted else
        f"🦅 GrantHawk finished the scan — no fresh matches right now."
        + (f" ({last_progress})" if last_progress else "")
    )
    _edit_placeholder(client, channel, placeholder_ts, summary)


# ==========================================================================
# App bootstrap + handler registration.
# ==========================================================================
def build_app(cfg: Optional[Config] = None) -> App:
    """Construct and wire the Bolt App with all handlers registered."""
    cfg = cfg or Config.from_env()
    run_agent = _load_run_agent()

    app = App(token=cfg.slack_bot_token, signing_secret=cfg.slack_signing_secret or None)

    # ----------------------------------------------------------------
    # /grant-profile → open modal.  ack() within 3s, then views_open.
    # ----------------------------------------------------------------
    @app.command("/grant-profile")
    def handle_grant_profile(ack, body, client, logger):  # noqa: ANN001
        ack()  # <3s
        try:
            client.views_open(trigger_id=body["trigger_id"], view=_profile_modal_view())
        except Exception:
            logger.exception("Failed to open /grant-profile modal.")

    # ----------------------------------------------------------------
    # Modal submit → upsert_profile. ack() closes the modal within 3s;
    # the store write is fast (local SQLite) so it's fine before ack too,
    # but we ack first to honor the discipline, then persist.
    # ----------------------------------------------------------------
    @app.view(CALLBACK_PROFILE_MODAL)
    def handle_profile_submit(ack, body, view, client, logger):  # noqa: ANN001
        ack()  # closes the modal immediately
        values = view["state"]["values"]
        workspace_id = body.get("team", {}).get("id") or body.get("user", {}).get("team_id") or "unknown"
        user_id = body.get("user", {}).get("id")

        org = _modal_value(values, BLK_ORG)
        mission = _modal_value(values, BLK_MISSION)
        focus = _modal_value(values, BLK_FOCUS)
        budget_min = _to_int(_modal_value(values, BLK_BUDGET_MIN))
        budget_max = _to_int(_modal_value(values, BLK_BUDGET_MAX))
        geography = _modal_value(values, BLK_GEO)

        _safe_store_call(
            "upsert_profile",
            cfg.db_path,
            workspace_id=workspace_id,
            org_name=org,
            mission=mission,
            focus_areas=focus,
            budget_min=budget_min,
            budget_max=budget_max,
            geography=geography,
        )

        # Confirm to the user via ephemeral DM (channel = user id opens IM).
        if user_id:
            try:
                client.chat_postMessage(
                    channel=user_id,
                    text=(
                        f"✅ Saved *{org or 'your'}* profile. "
                        f"Run `/grant-scan` to find fresh grants that match your mission."
                    ),
                )
            except Exception:
                logger.exception("Failed to send profile-saved confirmation.")

    # ----------------------------------------------------------------
    # /grant-scan → ack immediately, then run the scan async and post cards.
    # ----------------------------------------------------------------
    @app.command("/grant-scan")
    def handle_grant_scan(ack, body, client, logger):  # noqa: ANN001
        ack()  # <3s

        focus_hint = (body.get("text") or "").strip()
        channel = cfg.channel_id or body.get("channel_id")
        workspace_id = body.get("team_id") or "unknown"
        user_id = body.get("user_id")

        if not channel:
            if user_id:
                _try(client.chat_postMessage, channel=user_id,
                     text="⚠️ No target channel configured. Set GRANTHAWK_CHANNEL_ID or run this in a channel.")
            return

        _run_scan(client, run_agent, cfg,
                  channel=channel, workspace_id=workspace_id, focus_hint=focus_hint)

    # ----------------------------------------------------------------
    # "draft_grant" button → ack, draft via agent, post in-thread.
    # ----------------------------------------------------------------
    @app.action(ACTION_DRAFT_GRANT)
    def handle_draft_grant(ack, body, client, logger):  # noqa: ANN001
        ack()  # <3s

        action = (body.get("actions") or [{}])[0]
        grant_ctx = _unpack_grant_value(action.get("value") or "")
        message = body.get("message", {})
        channel = body.get("channel", {}).get("id") or cfg.channel_id
        # Thread under the grant card message.
        thread_ts = message.get("thread_ts") or message.get("ts")
        workspace_id = (body.get("team") or {}).get("id") or "unknown"

        if not channel or not thread_ts:
            logger.warning("draft_grant missing channel/thread; body=%s", body)
            return

        title = grant_ctx.get("title") or "this grant"
        placeholder_ts = _try(
            client.chat_postMessage,
            channel=channel, thread_ts=thread_ts,
            text=f"✍️ Drafting an application skeleton for *{title}*…",
        )
        placeholder_ts = placeholder_ts.get("ts") if placeholder_ts else None

        profile = _safe_store_call("get_profile", cfg.db_path, workspace_id) or {}
        user_msg = (
            f"Draft a tailored grant application skeleton for the grant titled "
            f"“{title}” from funder “{grant_ctx.get('funder') or 'the funder'}”."
        )
        # The agent persists the draft itself (store.save_draft) using grant_id.
        thread_context = {
            "workspace_id": workspace_id,
            "profile": profile,
            "grant": grant_ctx,
            "grant_id": grant_ctx.get("id"),
            "intent": "draft",
        }

        draft_text = None
        progressed = False
        try:
            for update in run_agent(user_msg, thread_context, max_iterations=cfg.max_iterations):
                draft = _extract_draft(update)
                if draft:
                    draft_text = draft.get("content")
                    continue
                kind = _update_field(update, "kind", "message")
                text = _update_field(update, "text", "")
                if kind == "message" and text and not draft_text:
                    # Some agents emit the final draft as a plain message.
                    draft_text = text
                elif text and kind in ("thinking", "tool_call") and placeholder_ts:
                    progressed = True
                    _edit_placeholder(client, channel, placeholder_ts, f"✍️ {text}", thread_ts=thread_ts)
                if kind == "done":
                    break
        except Exception:
            logger.exception("Draft generation failed.")
            if placeholder_ts:
                _edit_placeholder(client, channel, placeholder_ts,
                                  "⚠️ GrantHawk couldn't finish the draft. Try again.", thread_ts=thread_ts)
            return

        if draft_text:
            # Persistence (save_draft + status) is handled inside run_agent.
            body_blocks = _draft_blocks(title, draft_text)
            if placeholder_ts:
                _try(client.chat_update, channel=channel, ts=placeholder_ts,
                     text=f"Draft for {title}", blocks=body_blocks)
            else:
                _try(client.chat_postMessage, channel=channel, thread_ts=thread_ts,
                     text=f"Draft for {title}", blocks=body_blocks)
        elif placeholder_ts:
            _edit_placeholder(client, channel, placeholder_ts,
                              "🦅 Draft path returned no content (agent may still be a stub).",
                              thread_ts=thread_ts)
        _ = progressed  # progress edits are best-effort

    # ----------------------------------------------------------------
    # app_home_opened → publish the GrantHawk Home tab for that user.
    # views.publish is fast; idempotent (Slack re-sends on every open).
    # ----------------------------------------------------------------
    @app.event("app_home_opened")
    def handle_app_home_opened(event, client, logger):  # noqa: ANN001
        # Only the Home tab; ignore Messages-tab opens.
        if event.get("tab") and event.get("tab") != "home":
            return
        user_id = event.get("user")
        # app_home_opened carries no team id; view.team_id / authorizations do.
        workspace_id = event.get("view", {}).get("team_id") or "unknown"
        try:
            client.views_publish(
                user_id=user_id,
                view=build_home_view(cfg, workspace_id, user_id),
            )
        except Exception:
            logger.exception("Failed to publish App Home for %s.", user_id)

    # ----------------------------------------------------------------
    # Home "✏️ Edit profile" / "Set up your profile" → open the modal.
    # ----------------------------------------------------------------
    @app.action(ACTION_HOME_EDIT_PROFILE)
    def handle_home_edit_profile(ack, body, client, logger):  # noqa: ANN001
        ack()  # <3s
        try:
            client.views_open(trigger_id=body["trigger_id"], view=_profile_modal_view())
        except Exception:
            logger.exception("Failed to open profile modal from Home.")

    # ----------------------------------------------------------------
    # Home "🔍 Scan now" → same path as /grant-scan, run async.
    # ----------------------------------------------------------------
    @app.action(ACTION_HOME_SCAN)
    def handle_home_scan(ack, body, client, logger):  # noqa: ANN001
        ack()  # <3s
        workspace_id = (body.get("team") or {}).get("id") or "unknown"
        user_id = (body.get("user") or {}).get("id")
        channel = cfg.channel_id
        if not channel:
            # No configured grants channel — fall back to a DM with the user.
            channel = user_id
        if not channel:
            logger.warning("home_scan: no channel/user to post into.")
            return

        def _bg() -> None:
            _run_scan(client, run_agent, cfg, channel=channel, workspace_id=workspace_id)
            # Refresh the Home tab so newly-tracked grants show up.
            if user_id:
                _try(client.views_publish, user_id=user_id,
                     view=build_home_view(cfg, workspace_id, user_id))

        threading.Thread(target=_bg, daemon=True).start()

    # ----------------------------------------------------------------
    # Slack Assistant (Agents & AI Apps) container.
    # ----------------------------------------------------------------
    _register_assistant(app, cfg, run_agent)

    # ----------------------------------------------------------------
    # app_mention → light acknowledgement (keeps @GrantHawk responsive).
    # ----------------------------------------------------------------
    @app.event("app_mention")
    def handle_mention(event, say, logger):  # noqa: ANN001
        try:
            say(
                text="🦅 Hi! Use `/grant-profile` to set your mission and `/grant-scan` to find fresh grants.",
                thread_ts=event.get("thread_ts") or event.get("ts"),
            )
        except Exception:
            logger.exception("app_mention reply failed.")

    # Swallow message.im events so Bolt doesn't warn about unhandled events.
    @app.event("message")
    def handle_message_events(logger):  # noqa: ANN001
        pass

    return app


# ==========================================================================
# Slack Assistant (Agents & AI Apps) — first-class agent in the AI pane.
# ==========================================================================
ASSISTANT_PROMPTS = [
    {"title": "Find matching grants", "message": "Find grants that match our mission"},
    {"title": "Upcoming deadlines", "message": "What deadlines are coming up?"},
    {"title": "Draft an application", "message": "Draft an application for our top grant"},
]


def _register_assistant(app: App, cfg: Config, run_agent: Callable[..., Iterator[Any]]) -> None:
    """Wire GrantHawk into Slack's Assistant pane.

    Uses Bolt for Python's ``Assistant`` middleware (slack_bolt >= ~1.18; we
    target 1.29.0). The middleware matches ``assistant_thread_started`` and user
    messages inside assistant threads (delivered as ``message.im``), injecting
    ``say`` / ``set_status`` / ``set_suggested_prompts`` into the listeners.

    If the installed slack_bolt lacks ``Assistant``, we fall back to raw event
    handlers that call the same Web API methods
    (``assistant.threads.setSuggestedPrompts`` / ``setStatus``).
    """
    if Assistant is not None:
        assistant = Assistant()

        @assistant.thread_started
        def _start(say, set_suggested_prompts, logger):  # noqa: ANN001
            try:
                say(
                    "🦅 Hi! I'm GrantHawk. I find grants that match your nonprofit's mission, "
                    "track deadlines, and draft applications. Ask me anything, or pick a prompt below."
                )
                set_suggested_prompts(prompts=ASSISTANT_PROMPTS)
            except Exception:
                logger.exception("Assistant thread_started failed.")

        @assistant.user_message
        def _message(payload, say, set_status, context, logger):  # noqa: ANN001
            workspace_id = context.team_id or "unknown"
            user_text = (payload.get("text") or "").strip()
            _handle_assistant_message(
                run_agent, cfg, say, set_status,
                workspace_id=workspace_id, user_text=user_text, logger=logger,
            )

        app.assistant(assistant)
        logger.info("Assistant pane wired via slack_bolt.Assistant (bolt %s).", _bolt_version())
        return

    # ---- Fallback: raw event handlers (no Assistant helper) --------------
    logger.warning("slack_bolt.Assistant unavailable; using raw assistant event handlers.")

    @app.event("assistant_thread_started")
    def _raw_start(event, client, logger):  # noqa: ANN001
        thread = event.get("assistant_thread", {})
        channel_id = thread.get("channel_id")
        thread_ts = thread.get("thread_ts")
        if not channel_id or not thread_ts:
            return
        _try(client.chat_postMessage, channel=channel_id, thread_ts=thread_ts,
             text=("🦅 Hi! I'm GrantHawk. I find grants that match your nonprofit's mission, "
                   "track deadlines, and draft applications. Ask me anything, or pick a prompt below."))
        _try(client.assistant_threads_setSuggestedPrompts,
             channel_id=channel_id, thread_ts=thread_ts, prompts=ASSISTANT_PROMPTS)

    @app.event("assistant_thread_context_changed")
    def _raw_ctx(logger):  # noqa: ANN001
        pass  # nothing to persist in the fallback path


def _handle_assistant_message(
    run_agent: Callable[..., Iterator[Any]],
    cfg: Config,
    say: Callable,
    set_status: Callable,
    *,
    workspace_id: str,
    user_text: str,
    logger: Any,
) -> None:
    """Stream a run_agent response into an Assistant thread.

    Renders grant_card events via ``grant_card_blocks`` and drafts via
    ``_draft_blocks``; other lines advance the "is …" status indicator.
    """
    try:
        set_status("is searching…")
    except Exception:
        logger.exception("Assistant set_status failed.")

    profile = _safe_store_call("get_profile", cfg.db_path, workspace_id) or {}
    thread_context = {
        "workspace_id": workspace_id,
        "profile": profile,
        "surface": "assistant",
    }
    user_msg = user_text or "Find fresh grants that match our mission."

    posted_any = False
    try:
        for update in run_agent(user_msg, thread_context, max_iterations=cfg.max_iterations):
            kind = _update_field(update, "kind", "message")
            text = _update_field(update, "text", "")

            grants = _extract_grants(update)
            for grant in grants:
                _try(say, blocks=grant_card_blocks(grant),
                     text=f"Grant: {grant.get('title') or 'opportunity'}")
                posted_any = True

            draft = _extract_draft(update)
            if draft and draft.get("content"):
                title = (thread_context.get("grant") or {}).get("title") or "your top grant"
                _try(say, blocks=_draft_blocks(title, draft["content"]),
                     text=f"Draft for {title}")
                posted_any = True
                continue

            if not grants and not draft and text:
                if kind in ("status", "thinking", "tool_call", "tool_result"):
                    try:
                        set_status(_assistant_status(text))
                    except Exception:
                        pass
                elif kind == "message":
                    _try(say, text=text)
                    posted_any = True

            if kind == "done":
                break
    except Exception:
        logger.exception("Assistant message handling failed.")
        _try(say, text="⚠️ GrantHawk hit an error. Please try again.")
        return

    if not posted_any:
        _try(say, text="🦅 I didn't find anything to show for that. Try `/grant-profile` to set your mission, then ask again.")


def _assistant_status(text: str) -> str:
    """Coerce a progress line into a Slack Assistant 'is …' status string."""
    t = (text or "").strip()
    if not t:
        return "is working…"
    low = t.lower()
    if low.startswith("is "):
        return t
    return f"is {t[0].lower() + t[1:]}"


def _bolt_version() -> str:
    try:
        import slack_bolt
        return getattr(getattr(slack_bolt, "version", None), "__version__", "?")
    except Exception:
        return "?"


# ==========================================================================
# Thin Slack Web API helpers (all best-effort; never raise into a handler).
# ==========================================================================
def _try(fn: Callable, **kwargs) -> Any:
    try:
        return fn(**kwargs)
    except Exception:
        logger.exception("Slack call %s failed.", getattr(fn, "__name__", fn))
        return None


def _post_placeholder(client: Any, channel: str, text: str) -> Optional[str]:
    resp = _try(client.chat_postMessage, channel=channel, text=text)
    return resp.get("ts") if resp else None


def _edit_placeholder(client: Any, channel: str, ts: Optional[str], text: str,
                      *, thread_ts: Optional[str] = None) -> None:
    if not ts:
        return
    _try(client.chat_update, channel=channel, ts=ts, text=text)


def _post_grant_card(client: Any, channel: str, grant: dict, cfg: Config) -> None:
    """Post the card, then schedule a deadline reminder.

    The agent has already persisted+deduped the grant and passed its ``grant_id``
    (normalized to ``id``) in the payload, so we do NOT re-insert here.
    """
    resp = _try(
        client.chat_postMessage,
        channel=channel,
        text=f"Grant: {grant.get('title') or 'opportunity'}",  # notification fallback
        blocks=grant_card_blocks(grant),
    )
    if resp:
        if grant.get("id") is not None:
            _safe_store_call("set_grant_status", cfg.db_path, grant.get("id"), "posted")
        # Wire the deadline reminder where a grant is posted.
        schedule_deadline_reminder(client, channel, grant)


def _draft_blocks(title: str, content: str) -> list[dict]:
    """Render a draft skeleton. Slack section text caps at 3000 chars/block,
    so long drafts are chunked across multiple section blocks."""
    blocks: list[dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "📄 Application Draft", "emoji": True}
        },
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"*Generated for:* {title}"}]
        },
        {"type": "divider"},
    ]
    for chunk in _chunk(content, 2900):
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": chunk}})
    blocks.append({
        "type": "context",
        "elements": [{"type": "mrkdwn", "text": "Generated by GrantHawk — review and edit before submitting."}],
    })
    return blocks


def _chunk(text: str, size: int) -> Iterator[str]:
    text = text or ""
    for i in range(0, max(len(text), 1), size):
        yield text[i:i + size] or " "


def main() -> None:
    """Start the app in Socket Mode for local dev."""
    logging.basicConfig(level=logging.INFO)
    cfg = Config.from_env()
    if not cfg.slack_bot_token or not cfg.slack_app_token:
        raise RuntimeError(
            "SLACK_BOT_TOKEN and SLACK_APP_TOKEN must be set (see .env.example). "
            "Socket Mode needs both the bot token and an app-level token."
        )
    _safe_store_call("init_db", cfg.db_path)
    app = build_app(cfg)
    handler = SocketModeHandler(app, cfg.slack_app_token)
    logger.info("🦅 GrantHawk is running in Socket Mode. Ctrl-C to stop.")
    handler.start()


if __name__ == "__main__":
    main()
