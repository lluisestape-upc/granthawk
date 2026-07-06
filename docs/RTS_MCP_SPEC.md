# RTS + MCP — real API facts and GrantHawk's corrected use (resolves O-1, O-2)

**Source of truth:** Slack docs — RTS API (`docs.slack.dev/apis/web-api/real-time-search-api`),
Slack MCP Server (`docs.slack.dev/ai/slack-mcp-server/`). Captured 2026-07-05.

## What RTS actually is (CORRECTION)
The Real-Time Search API searches the **Slack workspace's own** messages, files, threads, users —
NOT the public web. Permission-aware: returns only what the calling user can see.

- **Method:** `assistant.search.context` (Slack Web API).
- **Auth:** user token (`xoxp-`), or bot token **with an `action_token`**.
- **Scopes:** `search:read.public` (min); optional `search:read.private`, `.mpim`, `.im`, `.files`, `.users`.
- **Request (core):**
  ```json
  { "query": "What is project gizmo?",
    "channel_types": ["public_channel","private_channel","mpim","im"],
    "content_types": ["messages","files","channels","users"],
    "include_context_messages": true, "limit": 20 }
  ```
- **Semantic search** triggers when the query is a natural-language question (starts with a
  question word or ends with "?"); otherwise keyword search (stemming, no synonyms).
- **Response:** `{ "ok": true, "results": { "messages": [], "users": [], "channels": [] } }`.

## What the Slack MCP Server is
Hosted by Slack at `https://mcp.slack.com/mcp` (JSON-RPC 2.0 over Streamable HTTP; no SSE).
OAuth 2.0 user tokens; app must have a fixed app ID and be directory-published or internal.
Exposes tools: search, messaging, canvases, user management. We do NOT run it ourselves.

## GrantHawk's corrected architecture
Two distinct search jobs — keep them separate:

1. **Discover external grants → Grants.gov API** (real public data). This is our OWN MCP server
   (`tools/grant_sources_mcp.py`) → satisfies "MCP server integration." Finds NEW grants.
2. **Ground fit-scoring + drafting → RTS** (`tools/rts_search.py` via `assistant.search.context`).
   Pull the org's OWN context from Slack: mission language, past programs, prior applications,
   impact numbers. Used to (a) sharpen the fit score and (b) draft in the org's real voice/evidence.

Agent loop (`agent.py`) becomes:
`discover grants (Grants.gov MCP) → for each: ground with RTS workspace context → fit-score (0-100 + why) → yield card → on request, draft (grounded in RTS context)`.

### rts_search.py adapter (keep the fixtures fallback)
`search_workspace_context(query, channel_types, content_types) -> list[ContextHit]`.
- Live path: POST `assistant.search.context` with the config token + scopes above.
- Fallback (no token / local harness): bundled fixtures simulating workspace hits
  (past-program messages, impact-number posts) so the pipeline + demo run headless.
- Isolate the response mapping in one function; real vs. fixture path logged.

## Manifest impact (slack-platform-engineer)
Add RTS scopes: `search:read.public` (+ optional private/files/users). Note the RTS token/action-token
requirement. Slack AI drafting/summarization is surfaced via Claude in the app.

## Demo prep implication
Seed the dev sandbox with realistic nonprofit channel history (mission chatter, past program
recaps, impact stats, a prior application) so RTS returns REAL workspace hits on camera —
this is the on-screen proof that RTS actually ran.

## Still needed from the human
- A Slack app + dev sandbox with the RTS scopes granted, and a user token (`xoxp-`) or
  bot-token+action-token, to exercise the LIVE RTS path (fixtures cover dev until then).
