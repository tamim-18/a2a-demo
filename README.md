# A2A Multi-Agent Demo

A learning demo of [Agent2Agent (A2A)](https://a2a-protocol.org) protocol:
a copilot agent discovers peer agents via their `.well-known/agent-card.json`
cards and delegates queries it can't handle locally.

```
            Browser (Next.js, :3000)
                   │ WebSocket /ws
                   ▼
       Copilot Agent (Python, A2A server + client) ──┐
            │                                         │
            │ A2A (JSON-RPC over HTTP)               (also exposes its own card)
            │                                         │
   ┌────────┴──────┐  ┌───────────┐  ┌──────────────┐
   │ Storefront    │  │ Reports    │  │ Time Agent    │
   │ (Karbar MCP)  │  │ (GSheets   │  │ (pure code,   │
   │               │  │  MCP)      │  │  no MCP)      │
   └───────┬───────┘  └─────┬─────┘  └──────────────┘
           │ MCP            │ MCP
           ▼                ▼
       dssgraph-server (:8080)
       /karbar/mcp     /google_sheets/mcp
```

The demo's value is making A2A discovery + delegation **visible**:
- Sidebar lists each discovered peer + its skills
- Every routing decision appears inline in chat (`[router] peer → URL — reason`)
- `Rescan` button re-runs discovery on demand

## Layout

```
a2a-demo/
  agent-py/         # Python A2A host (all 4 agents in one FastAPI process)
    app.py          #   mounts /time, /reports, /storefront, /copilot + /ws + /api/peers
    time_agent/
    reports_agent/  # uses dssgraph-server's google_sheets MCP
    storefront_agent/  # uses dssgraph-server's karbar MCP
    copilot/        # discovery + routing + delegation
    common/         # shared LLM/MCP/A2A helpers + cache warmup
    peers.yaml      # what peers the copilot discovers
    .env            # OPENAI_API_KEY, DSSGRAPH_BASE, connector IDs
  copilot-web/      # Next.js chat UI (:3000)
```

## Prerequisites

- Python 3.11+ with `uv`
- Node 20+
- A running **dssgraph-server** on `:8080` (provides the Karbar + Google Sheets MCP endpoints)

## Run

### 1. Start dssgraph-server (terminal A)

```powershell
cd ../dssgraph-server
uv run python -m main
# → http://localhost:8080
```

### 2. Start the A2A agent host (terminal B)

```powershell
cd a2a-demo/agent-py
uv run uvicorn app:app --port 9000 --host 127.0.0.1
# → http://localhost:9000
# Logs: discovery results + cache warm-up status
```

### 3. Start the Next.js UI (terminal C)

```powershell
cd a2a-demo/copilot-web
npm install   # first run only
npm run dev
# → http://localhost:3000
```

Open http://localhost:3000.

## Demo prompts

| Type | What happens |
|---|---|
| `hi` | Local chitchat — copilot's LLM, no peers |
| `what is your return policy?` | Local FAQ match (`copilot/faq.yaml`), no LLM call |
| `what time is it?` | A2A delegate → **Time Agent** (pure Python) |
| `what categories do we have?` | A2A delegate → **Storefront Agent** → Karbar MCP → real categories |
| `show top selling products` | A2A delegate → **Storefront Agent** → Karbar MCP |
| `list my spreadsheets` | A2A delegate → **Reports Agent** → Google Sheets MCP (requires valid OAuth connector) |

Each delegation shows `[router] peer → http://localhost:9000/<agent> — reason` inline.

## How routing works

`copilot/router.py` runs three stages on each user message:

1. **FAQ** — keyword match against `copilot/faq.yaml`. If hit, answered locally.
2. **LLM peer-picker** — prompt the LLM with all discovered peers' skills; LLM
   returns a peer URL or `null`. If a peer is chosen, copilot calls
   `a2a.SendMessage` against that peer's card.
3. **Chitchat fallback** — LLM-generated reply, no tools, no peers.

## Adding a new peer at runtime

1. Edit `agent-py/peers.yaml` and add a URL (any A2A server that publishes
   `/.well-known/agent-card.json`).
2. Click **Rescan** in the UI sidebar.
3. The new peer appears with its skills; subsequent prompts the LLM judges to
   match that peer's skills will be routed there.

No agent restart needed. This is the whole point of A2A.

## Files of interest

- `agent-py/copilot/discovery.py` — `peers.yaml` → fetch cards → `AgentRegistry`
- `agent-py/copilot/router.py` — three-stage routing
- `agent-py/copilot/agent.py` — A2A executor that delegates to peers
- `agent-py/common/mcp_react.py` — shared LangGraph ReAct loop with MCP tools
- `agent-py/common/warmup.py` — pre-warms dssgraph-server's Google Sheets Redis cache (so the Reports Agent's `connector_id`-only header works without going through autotask boot)
- `agent-py/app.py` — FastAPI app, mounts all 4 agents + the browser WS bridge
