"""Real-Time Search (RTS) API tool — Slack WORKSPACE context grounding.

Owner: agent-mcp-engineer.

CORRECTION (see docs/RTS_MCP_SPEC.md): the Real-Time Search API
(`assistant.search.context`) searches the org's OWN Slack workspace — messages,
files, threads — permission-aware. It does NOT discover external grants.
Grant DISCOVERY lives in tools/grant_sources_mcp.py (Grants.gov). This tool
GROUNDS fit-scoring and drafting in the nonprofit's real workspace history:
mission language, past programs, prior applications, and impact numbers.

Design (O-1): a CLEAN ADAPTER. `search_workspace_context(query, channel_types,
content_types)` calls `assistant.search.context` when an RTS token is present in
config; otherwise it FALLS BACK to bundled fixtures that simulate real workspace
hits so the pipeline + demo run headless. The live request is isolated in
`_rts_request` and the per-record mapping in `_map_rts_record`, both with a
TODO(O-1) for the confirmed Slack response schema.

All HTTP goes through httpx with a timeout + retry (tenacity) so a flaky network
never kills the demo. The token comes from config (env), never hardcoded.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config import Config

log = logging.getLogger("granthawk.rts")

# Fixtures bundled with the package so grounding runs with no RTS token.
_FIXTURES_PATH = Path(__file__).parent / "fixtures" / "workspace_context.json"

# Slack Web API method for Real-Time Search.
_RTS_URL = "https://slack.com/api/assistant.search.context"
_HTTP_TIMEOUT_S = 8.0

# The canonical "context hit" shape every downstream consumer relies on.
_HIT_KEYS = ("type", "channel", "channel_type", "user", "ts", "permalink", "text")

# Sensible defaults for a nonprofit grounding search.
_DEFAULT_CHANNEL_TYPES = ["public_channel", "private_channel"]
_DEFAULT_CONTENT_TYPES = ["messages", "files"]


# --- Tool schema for Claude tool-use ---
TOOL_SCHEMA: dict[str, Any] = {
    "name": "search_workspace_context",
    "description": (
        "Search the nonprofit's OWN Slack workspace (messages, files, threads) via the "
        "Real-Time Search API to ground grant work in the org's real history: mission "
        "language, past programs, prior applications, and impact numbers. Use this to "
        "sharpen fit-scoring and to draft in the organization's authentic voice. Does NOT "
        "search the public web or discover external grants."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural-language question (triggers semantic search) or keywords about the grant's topic/focus.",
            },
            "channel_types": {
                "type": "array",
                "items": {"type": "string", "enum": ["public_channel", "private_channel", "mpim", "im"]},
                "description": "Which channel types to search. Defaults to public + private channels.",
            },
            "content_types": {
                "type": "array",
                "items": {"type": "string", "enum": ["messages", "files", "channels", "users"]},
                "description": "Which content types to search. Defaults to messages + files.",
            },
            "limit": {"type": "integer", "default": 20},
        },
        "required": ["query"],
    },
}


def _load_fixtures() -> list[dict[str, Any]]:
    """Load and normalize the bundled workspace-context fixtures (offline path)."""
    with _FIXTURES_PATH.open(encoding="utf-8") as fh:
        raw = json.load(fh)
    hits = raw.get("hits", []) if isinstance(raw, dict) else []
    return [_normalize(h) for h in hits if isinstance(h, dict)]


def _normalize(rec: dict[str, Any]) -> dict[str, Any]:
    """Coerce a record into the canonical context-hit shape; every key present."""
    return {k: rec.get(k, "") for k in _HIT_KEYS}


def _fixture_matches(hits: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Rank fixture hits by keyword overlap with the query (best-effort relevance)."""
    terms = {t for t in query.lower().split() if len(t) > 3}
    if not terms:
        return hits
    scored = [
        (sum(1 for t in terms if t in h.get("text", "").lower()), h) for h in hits
    ]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    ranked = [h for score, h in scored if score > 0]
    # Always return something to ground on; fall back to all hits if no overlap.
    return ranked or hits


def _map_rts_record(item: dict[str, Any]) -> dict[str, Any]:
    """Map ONE raw `assistant.search.context` result to the canonical hit shape.

    TODO(agent-mcp-engineer, O-1): update the right-hand keys once the exact
    Slack response schema is confirmed. Per the spec the response is
    `{ ok, results: { messages: [], files: [], users: [], channels: [] } }`;
    the mapping below reads message-shaped records. Everything else in this
    module is schema-agnostic.
    """
    return _normalize(
        {
            "type": item.get("type") or "message",
            "channel": item.get("channel") or item.get("channel_name") or "",
            "channel_type": item.get("channel_type") or "",
            "user": item.get("username") or item.get("user") or "",
            "ts": item.get("ts") or "",
            "permalink": item.get("permalink") or "",
            "text": item.get("text") or item.get("content") or "",
        }
    )


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, max=4), reraise=True)
def _rts_request(config: Config, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Call the live `assistant.search.context` API with timeout + retry.

    TODO(agent-mcp-engineer, O-1): confirm the auth story — a user token
    (`xoxp-`) OR a bot token WITH an `action_token`, plus the RTS scopes
    (`search:read.public` and friends). This uses `config.rts_api_key` as the
    bearer token. `rts_base_url` (if set) overrides the Slack endpoint.
    """
    url = (config.rts_base_url.rstrip("/") + "/assistant.search.context") if config.rts_base_url else _RTS_URL
    headers = {
        "Authorization": f"Bearer {config.rts_api_key}",
        "Content-Type": "application/json; charset=utf-8",
    }
    resp = httpx.post(url, json=payload, headers=headers, timeout=_HTTP_TIMEOUT_S)
    resp.raise_for_status()
    body = resp.json()
    if not isinstance(body, dict) or not body.get("ok"):
        raise RuntimeError(f"RTS returned not-ok: {body.get('error') if isinstance(body, dict) else body!r}")
    results = body.get("results", {}) if isinstance(body.get("results"), dict) else {}
    # Flatten messages + files into one list of hits (untrusted -> dicts only).
    items: list[dict[str, Any]] = []
    for bucket in ("messages", "files", "channels", "users"):
        items.extend(it for it in results.get(bucket, []) if isinstance(it, dict))
    return items


def search_workspace_context(
    query: str,
    channel_types: list[str] | None = None,
    content_types: list[str] | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Clean adapter: ground a query in the org's Slack workspace history.

    Uses the live RTS API when an RTS token is configured, otherwise the bundled
    fixtures. Always returns a list of normalized context-hit dicts (keys in
    `_HIT_KEYS`); never raises for network reasons — degrades to fixtures/[]
    so the agent can still score + draft (graceful degradation for the demo).
    """
    config = Config.from_env()
    channel_types = channel_types or _DEFAULT_CHANNEL_TYPES
    content_types = content_types or _DEFAULT_CONTENT_TYPES

    if config.rts_api_key:
        payload = {
            "query": query,
            "channel_types": channel_types,
            "content_types": content_types,
            "include_context_messages": True,
            "limit": int(limit),
        }
        try:
            raw = _rts_request(config, payload)
            hits = [_map_rts_record(it) for it in raw][: int(limit)]
            log.info("RTS live path: %d workspace hit(s) for query=%r", len(hits), query)
            return hits
        except Exception as exc:  # noqa: BLE001 — resilience over precision for the demo
            log.warning("RTS live call failed (%s); falling back to workspace fixtures", exc)

    hits = _fixture_matches(_load_fixtures(), query)[: int(limit)]
    log.info("RTS fixture path: %d workspace hit(s) (no RTS token configured)", len(hits))
    return hits


def summarize_context(hits: list[dict[str, Any]], max_chars: int = 1400) -> str:
    """Compact the workspace hits into a plain-text evidence block for prompts."""
    lines: list[str] = []
    for h in hits:
        who = h.get("user") or "someone"
        where = h.get("channel") or ""
        text = (h.get("text") or "").strip()
        if text:
            lines.append(f"- ({where}, {who}) {text}")
    block = "\n".join(lines)
    return block[:max_chars]


def context_evidence_snippet(hits: list[dict[str, Any]], max_len: int = 90) -> str:
    """One short phrase of the strongest workspace evidence, for a fit_reason."""
    for h in hits:
        text = (h.get("text") or "").strip()
        if text:
            snippet = text[:max_len].rsplit(" ", 1)[0]
            return f'workspace evidence: "{snippet}..."'
    return "no matching workspace history"


# Back-compat alias: the tool-registry entry name matches the schema.
find_workspace_context = search_workspace_context
