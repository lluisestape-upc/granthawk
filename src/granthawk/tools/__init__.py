"""GrantHawk agent tools.

Owner: agent-mcp-engineer.

Each tool module exposes (a) a JSON tool schema for Claude's tool-use API and
(b) a plain Python callable the agent loop invokes. The three tools map to the
three judged capabilities:

    rts_search        -> Real-Time Search (RTS) API
    grant_sources_mcp -> MCP server + client integration
    drafting          -> Claude generation (Slack AI-adjacent drafting)
"""
