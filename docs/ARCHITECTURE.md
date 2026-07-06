# GrantHawk — Architecture

GrantHawk is a Slack agent for small nonprofits. It stores a **mission profile**,
uses the **Real-Time Search (RTS) API** to catch newly-opened grants, scores each
grant's fit against the mission with **Claude**, posts **Block Kit** cards to a
channel, drafts a tailored application on a button press, and tracks deadlines with
scheduled Slack reminders.

## Showcase tech — where each judged capability lives

| Capability | Where it appears | Module |
|---|---|---|
| **Real-Time Search (RTS) API** | The agent's grant-discovery tool: finds fresh, newly-opened grant listings. | `tools/rts_search.py` |
| **MCP server + client** | Structured grant-source enrichment (funder profiles, grant details, eligibility) exposed as an MCP server; the agent loop connects as an MCP client. | `tools/grant_sources_mcp.py` |
| **Slack AI / Slack surface** | Slash commands, Block Kit cards, modals, in-thread drafting, scheduled reminders. Claude drafting is surfaced natively in Slack; Slack AI features used where available with LLM fallback. | `slack_app.py` (+ `tools/drafting.py`) |

All three required capabilities are exercised on the demo happy-path, so judges see each one working on screen.

## System diagram

```mermaid
flowchart LR
    User([Nonprofit user]) -->|/grant-profile, /grant-scan, buttons| Slack[Slack Workspace]

    subgraph App["GrantHawk Bolt app (Python, Socket Mode)"]
        SlackApp["slack_app.py<br/>slash cmds · Block Kit · actions · reminders"]
        Agent["agent.py<br/>bounded plan→act→observe loop<br/>(iteration + token cap)"]
        Config["config.py<br/>env-driven config"]
        Store["store.py<br/>SQLite"]
    end

    subgraph Tools["Agent tools (agent-mcp-engineer)"]
        RTS["tools/rts_search.py<br/>Real-Time Search API"]
        MCP["tools/grant_sources_mcp.py<br/>MCP server + client"]
        Draft["tools/drafting.py<br/>Claude draft skeleton"]
    end

    Slack <-->|Socket Mode events / Web API| SlackApp
    SlackApp -->|run_agent(msg, ctx)| Agent
    Agent -->|tool call| RTS
    Agent -->|tool call| MCP
    Agent -->|tool call| Draft

    RTS -->|HTTPS| RTSAPI[(RTS API)]
    MCP -->|MCP protocol| MCPServer[(Grant-source MCP server)]
    Draft -->|Anthropic API| Claude[(Claude claude-sonnet-5)]
    Agent -->|Anthropic API| Claude

    SlackApp <--> Store
    Agent <--> Store
    App --- Config
```

## Module boundaries (so specialists work in parallel without colliding)

Each file has **one owner**. Modules talk only through the interfaces below, so
work can proceed in parallel and merge cleanly.

- **`slack_app.py`** — *slack-platform-engineer.* The only file that imports
  `slack_bolt`. Renders Block Kit, handles slash commands / button actions /
  modals, schedules reminders. Calls `agent.run_agent(...)` and the `store`
  functions. Contains **no** LLM or tool logic.

- **`agent.py`** — *agent-mcp-engineer.* The bounded agent loop. Exposes the
  single integration seam: `run_agent(user_msg, thread_context) -> Iterator[AgentUpdate]`.
  Enforces the iteration + token cap. Imports the tools; imports `store` for
  reads/writes. Knows nothing about Slack.

- **`tools/rts_search.py`**, **`tools/grant_sources_mcp.py`**, **`tools/drafting.py`**
  — *agent-mcp-engineer.* Each exposes a tool schema + a callable. Self-contained;
  no cross-imports between tools.

- **`store.py`** — *backend-engineer.* The only file that opens SQLite. Everyone
  else calls its typed functions. Swappable for Postgres later.

- **`config.py`** — *backend-engineer.* The only file that reads `os.environ`.
  Everyone imports `Config` / constants from here.

- **`cli.py`** — *agent-mcp-engineer + qa-tester.* Drives `run_agent` without
  Slack. The fast-iteration and test entrypoint.

- **`manifest.yaml`** — *slack-platform-engineer.* Slack app definition.

- **`tests/`** — *qa-tester.* Targets `run_agent` via the CLI seam; mocks tools + Claude.

## Key interfaces (the contracts that let parallel work merge)

```python
# agent.py — the seam between Slack/CLI and the brain
def run_agent(user_msg: str, thread_context: dict | None = None,
              *, max_iterations: int | None = None) -> Iterator[AgentUpdate]: ...

@dataclass
class AgentUpdate:  # kind: thinking|tool_call|tool_result|message|done
    kind: str; text: str; data: dict | None = None

# every tool module exposes:
TOOL_SCHEMA: dict          # Claude tool-use schema
def <callable>(...): ...   # validated Python function

# store.py — typed persistence, the only DB door
init_db(db_path); upsert_profile(...); get_profile(workspace_id)
insert_grant(...); list_grants(...); set_grant_status(...); save_draft(...)
```

## Data flow — the happy path

1. `/grant-profile` → modal → `store.upsert_profile`.
2. `/grant-scan` → `run_agent("find fresh grants for <mission>")`:
   - agent calls **RTS** (`find_grants`) → fresh listings;
   - optionally enriches via **MCP** (`grant_details` / `eligibility_check`);
   - agent scores fit with Claude; `store.insert_grant` with `fit_score`/`fit_reason`.
3. `slack_app` posts Block Kit cards (title, funder, amount, deadline, fit + why).
4. **Draft application** button → `run_agent` drafts via `tools/drafting.py` →
   posted in-thread; `store.save_draft`.
5. Deadlines → scheduled Slack reminders.

## Safety invariants (non-negotiable)

- **No unbounded loops.** `agent.run_agent` stops at `config.max_iterations`.
- **No secrets in code.** Only `config.py` reads env; `.env` is git-ignored.
- **3-second ack.** Slack handlers `ack()` first, then work async.
- **Graceful degradation.** Every external call (RTS, MCP, Claude) has a timeout +
  retry and a defined fallback so the live demo survives a flaky network.

## Rendering the diagram for the submission

A polished, on-brand vector diagram has been rendered at [`assets/granthawk_architecture.svg`](file:///C:/Users/luigi/Desktop/Llluis/SlackAgentChallenge/assets/granthawk_architecture.svg) based on the Mermaid code above.

The Mermaid block above renders on GitHub automatically. For the Devpost
architecture-diagram deliverable, export a PNG/SVG via the
[Mermaid Live Editor](https://mermaid.live) (paste the block, Export) or use the provided branded SVG (`assets/granthawk_architecture.svg`) directly.
Owner for the final image: **demo-producer**.
