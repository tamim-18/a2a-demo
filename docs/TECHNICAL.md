# A2A Multi-Agent Demo — Technical Walkthrough

A reference implementation of [Agent2Agent (A2A)](https://a2a-protocol.org) — the open protocol that lets agents discover each other and delegate work, regardless of who built them or what framework they use.

This demo proves the **orchestrator-subagent pattern**: a copilot agent finds peer agents at runtime via their public cards, inspects their skills, and routes user requests to the right one.

**Backed by real systems**: the subagents connect to existing MCP servers in `dssgraph-server` (Karbar storefront, Google Sheets), so the demo runs against actual data, not toys.

---

## 1. What problem A2A solves

| | MCP (Model Context Protocol) | A2A (Agent2Agent) |
|---|---|---|
| **Standardizes** | model ↔ tool | agent ↔ agent |
| **Use case** | "give my LLM new abilities" | "let my LLM hand work to another LLM (possibly built by someone else)" |
| **Coupling** | tight (tool exposes function signatures) | loose (peer is opaque — only its card is visible) |
| **Transport** | stdio / HTTP | HTTP + JSON-RPC + SSE |
| **Discovery** | tool list | **agent card** at `/.well-known/agent-card.json` |

MCP and A2A are **complementary**, not competing. In this demo, the subagents are A2A servers AND MCP clients.

---

## 2. System architecture

```mermaid
graph TB
    subgraph Browser["Browser (Next.js · :3000)"]
        UI[Chat UI + Discovered-Peers Sidebar]
    end

    subgraph Host["Python A2A Host (FastAPI · :9000)"]
        Copilot["<b>Copilot Agent</b><br/>A2A server + client<br/>Router + Discovery"]
        Time["<b>Time Agent</b><br/>pure code, no MCP"]
        Reports["<b>Reports Agent</b><br/>OpenAI ReAct + MCP client"]
        Storefront["<b>Storefront Agent</b><br/>OpenAI ReAct + MCP client"]
    end

    subgraph DSS["dssgraph-server (:8080)"]
        GSheetsMCP["/google_sheets/mcp<br/>(MCP server)"]
        KarbarMCP["/karbar/mcp<br/>(MCP server)"]
        TokenStore["token_store<br/>Redis cache + OAuth refresh"]
    end

    External1["Google Sheets API"]
    External2["Karbar storefront API<br/>admin.karbar.shop"]

    UI -- WebSocket /ws --> Copilot
    UI -- "REST /api/peers · /api/rescan" --> Copilot

    Copilot -- "A2A (JSON-RPC over HTTP)" --> Time
    Copilot -- A2A --> Reports
    Copilot -- A2A --> Storefront

    Reports -- "MCP (streamable_http)<br/>header: connector_id" --> GSheetsMCP
    Storefront -- "MCP (streamable_http)<br/>header: access_token=base_url" --> KarbarMCP

    GSheetsMCP --> TokenStore
    TokenStore -. OAuth refresh .-> External1
    GSheetsMCP --> External1
    KarbarMCP --> External2
```

**Why one Python process for all 4 agents?**
For a demo, mounting 4 A2A servers in one FastAPI app + 1 port keeps the story simple. In production each peer would typically be its own deployment.

---

## 3. The agent card — A2A's discovery primitive

Every A2A server publishes a JSON document at `GET <base>/.well-known/agent-card.json` describing **who it is and what it can do**.

Example (`http://localhost:9000/time/.well-known/agent-card.json`):

```json
{
  "name": "Time Agent",
  "description": "Tells the current time and today's date...",
  "version": "0.1.0",
  "supportedInterfaces": [
    {
      "url": "http://localhost:9000/time/",
      "protocolBinding": "JSONRPC",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": { "streaming": true },
  "defaultInputModes": ["text/plain"],
  "defaultOutputModes": ["text/plain"],
  "skills": [
    {
      "id": "time.now",
      "name": "Current time",
      "description": "Returns the current time in ISO 8601 format.",
      "tags": ["time", "clock", "now"],
      "examples": ["what time is it?", "current time", "now"]
    },
    {
      "id": "date.today",
      "name": "Today's date",
      "description": "Returns today's date in YYYY-MM-DD format.",
      "tags": ["date", "today", "calendar"],
      "examples": ["what is today's date?", "today"]
    }
  ]
}
```

**Why this matters:** a card is the only contract between agents. A client agent can decide whether to talk to a peer based on its `skills[]` — no shared SDK, no shared codebase, no shared org required.

---

## 4. The discovery flow

```mermaid
sequenceDiagram
    autonumber
    participant App as Copilot (startup hook)
    participant File as peers.yaml
    participant T as Time Agent<br/>(:9000/time)
    participant R as Reports Agent<br/>(:9000/reports)
    participant S as Storefront Agent<br/>(:9000/storefront)
    participant Reg as AgentRegistry

    App->>File: load peer URLs
    File-->>App: [time, reports, storefront]

    par fetch cards concurrently
        App->>T: GET /.well-known/agent-card.json
        T-->>App: AgentCard (name, skills[])
    and
        App->>R: GET /.well-known/agent-card.json
        R-->>App: AgentCard
    and
        App->>S: GET /.well-known/agent-card.json
        S-->>App: AgentCard
    end

    App->>Reg: store 3 peers + their skill metadata
    Note over Reg: in-memory registry<br/>{name, url, description, skills[]}
```

Code path: `copilot/discovery.py:AgentRegistry.discover()` uses the A2A SDK's `A2ACardResolver` to fetch each peer's card via standard HTTP.

The browser fetches the same registry on page load via `GET /api/peers`. The sidebar reflects what the copilot can see. **Click "Rescan"** to re-run discovery without restarting — proves discovery is dynamic.

---

## 5. The full request lifecycle

What happens when the user types **"list my spreadsheets"** in the chat:

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Browser UI
    participant Copilot as Copilot WS handler
    participant Router as router.route()
    participant LLM as OpenAI gpt-4o-mini
    participant Reports as Reports Agent (A2A server)
    participant ReAct as Reports ReAct loop
    participant GS as Google Sheets MCP<br/>(dssgraph-server)
    participant TS as token_store
    participant Google as Google Sheets API

    User->>UI: types message
    UI->>Copilot: WS {type:"prompt", text}

    Copilot->>UI: trace: registry_status (3 peers)
    Copilot->>UI: trace: router_start
    Copilot->>Router: route(text, registry)

    Router->>Router: stage 1: FAQ keyword match
    Note right of Router: no match

    Router->>LLM: "given these skills [...], which peer?"
    LLM-->>Router: {peer_url, reason}
    Router-->>Copilot: RouteDecision(kind=peer, reason)
    Copilot->>UI: trace: router_decision (peer=Reports)

    Copilot->>Reports: a2a.SendMessage(text)
    Copilot->>UI: trace: peer_call_start

    Reports->>ReAct: LangGraph ReAct with MCP tools
    ReAct->>GS: tool call: list_spreadsheets
    GS->>TS: get_access_token_by_cid(connector_id)
    TS->>TS: Redis lookup (hot path)
    alt token expired
        TS->>Google: POST /token (refresh_token grant)
        Google-->>TS: new access_token + expires_in
        TS->>TS: write to Firestore + Redis
    end
    TS-->>GS: fresh access_token
    GS->>Google: GET /drive/v3/files?q=mimeType=spreadsheet
    Google-->>GS: list of spreadsheets
    GS-->>ReAct: tool result
    ReAct->>LLM: summarize for user
    LLM-->>ReAct: human-friendly text
    ReAct-->>Reports: final text
    Reports-->>Copilot: A2A SendMessage response (Task COMPLETED + message)

    Copilot->>UI: trace: peer_call_done
    Copilot->>UI: {type:"reply", text}
    UI->>User: renders step-cards + answer
```

Every numbered arrow above corresponds to a visible **step card** in the UI's chat (router_decision, peer_call_start, peer_call_done…).

---

## 6. The routing decision

The copilot's router has 3 stages, in order. The first that succeeds wins:

```mermaid
flowchart TD
    Start[User message arrives] --> FAQ{"Stage 1<br/>FAQ keyword match"}
    FAQ -- matched --> ServeFAQ[Return canned answer]
    FAQ -- no match --> LLMRouter

    LLMRouter{"Stage 2<br/>LLM peer-picker<br/>(see prompt below)"}
    LLMRouter -- chose peer --> Delegate[A2A SendMessage<br/>to chosen peer]
    LLMRouter -- chose null --> Chitchat

    Chitchat{"Stage 3<br/>Local chitchat<br/>(LLM, no tools)"}
    Chitchat --> ServeChat[Return LLM reply]

    Delegate --> Stream[Stream peer's reply<br/>back to caller]

    style FAQ fill:#1a3a1a,stroke:#5fd17a
    style LLMRouter fill:#1a2a4a,stroke:#79b8ff
    style Chitchat fill:#3a3a1a,stroke:#d4b85b
```

The Stage 2 prompt is deliberately simple — `copilot/router.py:_llm_choose_peer`:

```
You are the router inside a Business Copilot agent.
Given the user's message and the list of available peer agents (each with their skills),
decide which peer (if any) should handle this message.

Respond with STRICT JSON of the form:
  {"peer_url": "<url>", "reason": "<short reason mentioning the matched skill id>"}
OR if no peer fits:
  {"peer_url": null, "reason": "<short reason>"}

Available peers:
- URL: http://localhost:9000/time
  Name: Time Agent
  Description: Tells the current time and today's date...
  Skill time.now: Returns the current time in ISO 8601 format... (e.g. what time is it?, current time, now)
  Skill date.today: ...
- URL: http://localhost:9000/reports
  ...

User message: <user text>
JSON:
```

Why this design:
- **FAQ first** — no LLM call, no peer round-trip for trivial questions. Cheap + instant.
- **LLM second** — uses the *skill metadata advertised in cards* as routing context. Cards are the contract; the router doesn't hard-code peer names.
- **Chitchat last** — when no peer fits, the copilot still answers (instead of "I don't know").

---

## 7. Delegation — A2A SendMessage

When the router picks a peer, the copilot acts as an **A2A client**:

```mermaid
sequenceDiagram
    autonumber
    participant Copilot as Copilot<br/>(A2A client)
    participant Peer as Storefront Agent<br/>(A2A server)
    participant Exec as StorefrontExecutor
    participant Q as EventQueue

    Copilot->>Peer: POST / {jsonrpc:"2.0", method:"a2a.SendStreamingMessage", params:{message, configuration}}
    Peer->>Exec: execute(context, event_queue)

    Exec->>Q: enqueue Task (state=SUBMITTED)
    Q-->>Peer: stream → Copilot
    Peer-->>Copilot: SSE: {task, state:SUBMITTED, ...}

    Exec->>Q: TaskStatusUpdate(state=WORKING)
    Q-->>Peer: stream
    Peer-->>Copilot: SSE: {status_update, state:WORKING}

    Note over Exec: runs LangGraph ReAct<br/>against MCP tools

    Exec->>Q: TaskStatusUpdate(state=COMPLETED, message=AgentMessage(parts=[text]))
    Q-->>Peer: stream
    Peer-->>Copilot: SSE: {status_update, state:COMPLETED, message:{parts:[text]}}
    Note over Copilot: Copilot extracts final text<br/>and returns it to the WS bridge
```

The wire format is **JSON-RPC 2.0 over HTTP with SSE** for streaming. The A2A SDK handles all of this; our code just implements the `AgentExecutor.execute()` method per peer.

---

## 8. The OAuth-refresh path through MCP

The Reports Agent never sees a Google access token. The flow is fully encapsulated:

```mermaid
sequenceDiagram
    autonumber
    participant Reports as Reports Agent
    participant MCP as Google Sheets MCP<br/>(dssgraph-server)
    participant TS as token_store
    participant Redis as Redis cache
    participant FS as Firestore
    participant Google as Google OAuth

    Reports->>MCP: tool call (header: connector_id=0b4fe5c6-…)
    MCP->>TS: get_access_token_by_cid("0b4fe5c6-…")
    TS->>Redis: GET oauth:gs:0b4fe5c6-…

    alt cache HIT and fresh
        Redis-->>TS: {access_token, expires_at}
        TS-->>MCP: token (no Google call)
    else cache MISS or near expiry
        TS->>Redis: SET NX lock:gs:0b4fe5c6-… (single-flight)
        TS->>FS: read connector doc<br/>(refresh_token, uid, bid)
        FS-->>TS: refresh_token

        TS->>Google: POST /token (grant=refresh_token)
        alt success
            Google-->>TS: new {access_token, expires_in}
            TS->>FS: write back (access_token, expires_at)
            TS->>Redis: write (token, expires_at, uid, bid)
            TS-->>MCP: token
        else invalid_grant (revoked)
            Google-->>TS: 400 invalid_grant
            TS->>FS: mark status=revoked
            TS->>Redis: evict
            TS-->>MCP: raise ConnectionRevokedError
            MCP-->>Reports: ValueError("...revoked...")
            Reports-->>Reports: humanize_mcp_error(...)
            Note over Reports: "Reconnect Google Sheets..."
        end
    end
```

This is the demo's most interesting piece of leverage: the Reports Agent gets **OAuth refresh for free** because dssgraph-server already built it. We just send the right header.

---

## 9. Why the Time Agent exists

To prove a point: **A2A doesn't require MCP**. The Time Agent has no LLM, no tools, no external API. It's ~30 lines of Python that:

1. Reads `context.message` text
2. Keyword-classifies it as `time.now` or `date.today`
3. Returns the answer

But to A2A clients (the copilot), it looks identical to the Reports Agent — same `.well-known/agent-card.json` shape, same `SendMessage` endpoint, same lifecycle. **Any HTTP service can be an A2A peer.**

---

## 10. Code structure

```mermaid
graph LR
    subgraph agent-py
        AppPy[app.py<br/>FastAPI + WS bridge]

        subgraph copilot
            CopilotAgent[agent.py<br/>A2A executor]
            Card[card.py]
            Discovery[discovery.py<br/>AgentRegistry]
            Router[router.py<br/>3-stage routing]
            FAQ[faq.yaml]
        end

        subgraph time_agent
            TimeAgent[agent.py<br/>pure Python]
            TCard[card.py]
        end

        subgraph reports_agent
            ReportsAgent[agent.py<br/>ReAct over GSheets MCP]
            RCard[card.py]
        end

        subgraph storefront_agent
            StorefrontAgent[agent.py<br/>ReAct over Karbar MCP]
            SCard[card.py]
        end

        subgraph common
            MCPReact[mcp_react.py<br/>LangGraph + MCP loop]
            Helpers[a2a_helpers.py<br/>Task lifecycle helpers]
            Warmup[warmup.py<br/>pre-warm Redis cache]
        end
    end

    subgraph copilot-web
        Page[app/page.tsx<br/>chat + sidebar + steps]
        Types[lib/types.ts]
        Next[next.config.ts<br/>proxy /api/agent/*]
    end

    AppPy --> CopilotAgent
    AppPy --> TimeAgent
    AppPy --> ReportsAgent
    AppPy --> StorefrontAgent
    CopilotAgent --> Discovery
    CopilotAgent --> Router
    Router --> FAQ
    ReportsAgent --> MCPReact
    StorefrontAgent --> MCPReact
    ReportsAgent --> Helpers
    StorefrontAgent --> Helpers
    TimeAgent --> Helpers
    AppPy --> Warmup
    Page -->|WS + REST| AppPy
```

| Module | Responsibility |
|---|---|
| `app.py` | mounts all 4 A2A agents on FastAPI sub-apps; serves `/ws`, `/api/peers`, `/api/rescan` |
| `copilot/discovery.py` | reads `peers.yaml` → fetches each `.well-known/agent-card.json` via `A2ACardResolver` → builds `AgentRegistry` |
| `copilot/router.py` | 3-stage router: FAQ (keyword) → LLM peer-picker → chitchat fallback |
| `copilot/agent.py` | A2A executor: runs router, delegates to chosen peer via A2A client |
| `time_agent/agent.py` | pure-Python A2A executor (no LLM, no MCP) |
| `reports_agent/agent.py` | A2A executor that runs LangGraph ReAct over Google Sheets MCP |
| `storefront_agent/agent.py` | same shape, Karbar MCP |
| `common/mcp_react.py` | shared LangGraph + OpenAI + MultiServerMCPClient helper |
| `common/a2a_helpers.py` | Task lifecycle boilerplate (enqueue Task → start_work → complete) |
| `common/warmup.py` | optional pre-warm of dssgraph-server's Redis cache so Google Sheets works on first request |

---

## 11. What the team gets from adopting this pattern

| Capability | Today (no A2A) | With A2A |
|---|---|---|
| **Adding a new agent to the org** | hard-code into orchestrator's tool list, redeploy orchestrator | drop URL into `peers.yaml`, click rescan |
| **3rd-party agent integration** | custom adapter per vendor | discover via `.well-known/agent-card.json` |
| **Skill discovery** | "ask docs" | inspect `skills[]` programmatically |
| **Cross-team collaboration** | shared SDK / monorepo | each team owns one A2A server |
| **Vendor lock-in** | one orchestrator framework | swappable — anyone speaking A2A |
| **Multi-region / multi-platform** | per-region orchestrator | one card per service, route by region tag |

---

## 12. Live demo script (5 minutes)

| Step | Demo action | Talking point |
|---|---|---|
| 1 | Open `http://localhost:3000`. Show the **sidebar** with 3 discovered peers + their skills. | "The copilot just discovered these 3 agents by fetching their public cards. Each card lists what skills it offers." |
| 2 | Send **"hi"**. | Step cards show `router_decision: chitchat`. "No peer matched — copilot handles it locally with its own LLM. No round-trip cost." |
| 3 | Send **"what is your return policy?"**. | Step cards show `router_decision: faq`. "FAQ keyword match — no LLM call at all. The copilot has its own knowledge for cheap queries." |
| 4 | Send **"what time is it?"**. | Step cards show: `discovery → router_decision: peer (Time Agent) → peer_call_start → peer_call_done`. "The copilot inspected the cards, the LLM picked the Time Agent because of the `time.now` skill, then delegated via A2A `SendMessage`. The Time Agent is plain Python — no LLM, no MCP, just 30 lines. **Proves A2A doesn't require MCP.**" |
| 5 | Send **"what categories do we have?"**. | Step cards show route → Storefront Agent → real Karbar response. "Now we went through the same A2A protocol but the Storefront Agent ran an OpenAI ReAct loop, called Karbar's MCP, and hit the real `admin.karbar.shop` API. Same protocol, totally different implementation — that's the win." |
| 6 | Edit `peers.yaml` to add a new entry → click **Rescan**. | "The new peer appears in the sidebar without restarting. **Discovery is dynamic.** This is how you onboard agents from other teams without coordinating deploys." |
| 7 | Show `agent-card.json` JSON directly: `curl http://localhost:9000/time/.well-known/agent-card.json`. | "This is the entire contract between agents. Public. Inspectable. Machine-readable. No SDK required to consume." |

---

## 13. Open follow-ups (not in scope of this demo)

- **Auth between agents** — A2A supports `securityRequirements` in the card. For production, each peer would advertise required auth methods (Bearer, mTLS, OAuth).
- **Push-notification callbacks** — A2A has `pushNotifications` capability for long-running tasks that should report back asynchronously.
- **True streaming through to the UI** — current copilot waits for the peer's `COMPLETED` message before replying. The protocol supports token-by-token via `TaskArtifactUpdate`; trivial to add later.
- **Recursive delegation** — the copilot's own card is published. Another copilot could discover it and delegate to it. Untested in the demo but architecturally supported.
- **Multi-tenant isolation** — currently a single user's connectors are hard-coded for Google Sheets. Real deployments would carry tenant/user context as part of the A2A message metadata.

---

## 14. References

- A2A protocol spec: <https://a2a-protocol.org/latest/>
- Python SDK: <https://pypi.org/project/a2a-sdk/>
- TypeScript SDK: <https://github.com/a2aproject/a2a-js>
- MCP protocol: <https://modelcontextprotocol.io/>
- Microsoft on the orchestrator-subagent pattern: <https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/architecture/multi-agent-orchestrator-sub-agent>
- awesome-a2a: <https://github.com/ai-boost/awesome-a2a>
