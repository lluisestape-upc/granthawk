"""GrantHawk — a Slack agent that finds and drafts grant applications for small nonprofits.

Package layout (module owners in parentheses):
    slack_app.py           — Bolt entrypoint, slash commands, actions, Block Kit  (slack-platform-engineer)
    agent.py               — the bounded agent loop: plan -> tool -> observe        (agent-mcp-engineer)
    tools/rts_search.py    — Real-Time Search API tool                             (agent-mcp-engineer)
    tools/grant_sources_mcp.py — MCP server/client for grant-source tools          (agent-mcp-engineer)
    tools/drafting.py      — Claude-backed application-draft tool                   (agent-mcp-engineer)
    store.py               — SQLite persistence (profiles, grants, drafts)          (backend-engineer)
    config.py              — env-driven config + constants                          (backend-engineer)
    cli.py                 — no-Slack CLI harness for the agent brain               (agent-mcp-engineer / qa-tester)
"""

__version__ = "0.1.0"
