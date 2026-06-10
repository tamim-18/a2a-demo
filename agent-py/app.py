"""FastAPI app that mounts all A2A peer agents + the copilot, and serves the
browser-facing endpoints (REST + WebSocket).

URLs:
  /time/                              → Time Agent A2A JSON-RPC
  /time/.well-known/agent-card.json   → Time card
  /reports/...                        → Reports Agent
  /storefront/...                     → Storefront Agent
  /copilot/...                        → Copilot Agent
  GET /api/peers                       → JSON list of discovered peers (for sidebar)
  POST /api/rescan                     → re-run discovery
  WS   /ws                             → browser chat: {type:'prompt', text} ↔ {type:'reply'|'trace'|...}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import (
    add_a2a_routes_to_fastapi,
    create_agent_card_routes,
    create_jsonrpc_routes,
)
from a2a.server.tasks import InMemoryTaskStore

# Agents
from time_agent.agent import TimeAgentExecutor
from time_agent.card import build_card as build_time_card
from reports_agent.agent import ReportsAgentExecutor
from common.card_from_yaml import build_card_from_yaml_file
from storefront_agent.agent import StorefrontAgentExecutor
from storefront_agent.card import build_card as build_storefront_card
from copilot.agent import CopilotAgentExecutor
from copilot.card import build_card as build_copilot_card
from copilot.discovery import AgentRegistry, load_peers_urls
from copilot.router import load_faqs, route as copilot_route
from common.warmup import warm_google_sheets_cache

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("a2a-demo.app")

HERE = Path(__file__).parent
PEERS_FILE = HERE / "peers.yaml"
FAQ_FILE = HERE / "copilot" / "faq.yaml"
REPORTS_AGENT_YAML = HERE.parent / "temp" / "reports_agent.yaml"

PUBLIC_BASE = os.environ.get("A2A_PUBLIC_BASE", "http://localhost:9000")

# ---------------------------------------------------------------------------
# Shared registry — single instance the copilot reads from.
# ---------------------------------------------------------------------------
registry = AgentRegistry()


def _mount_agent(parent: FastAPI, *, prefix: str, base_url: str, executor, card_builder) -> None:
    sub = FastAPI(title=f"A2A: {prefix}")
    card = card_builder(base_url=base_url)
    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    add_a2a_routes_to_fastapi(
        sub,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/"),
    )
    parent.mount(f"/{prefix}", sub)


def create_app() -> FastAPI:
    app = FastAPI(title="A2A demo — agent host")

    # CORS — the Next.js dev server lives on :3000.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Load FAQs once at boot.
    if FAQ_FILE.exists():
        load_faqs(FAQ_FILE)

    # Three peer agents.
    _mount_agent(app, prefix="time", base_url=f"{PUBLIC_BASE}/time",
                 executor=TimeAgentExecutor(), card_builder=build_time_card)
    _mount_agent(
        app,
        prefix="reports",
        base_url=f"{PUBLIC_BASE}/reports",
        executor=ReportsAgentExecutor(),
        card_builder=lambda base_url: build_card_from_yaml_file(
            REPORTS_AGENT_YAML, face_id="business", base_url=base_url,
        ),
    )
    _mount_agent(app, prefix="storefront", base_url=f"{PUBLIC_BASE}/storefront",
                 executor=StorefrontAgentExecutor(), card_builder=build_storefront_card)

    # Copilot — shares the registry instance.
    copilot_executor = CopilotAgentExecutor(registry=registry)
    _mount_agent(app, prefix="copilot", base_url=f"{PUBLIC_BASE}/copilot",
                 executor=copilot_executor, card_builder=build_copilot_card)

    @app.on_event("startup")
    async def _startup() -> None:
        # Defer initial discovery: the sub-apps aren't reachable from inside this
        # process until uvicorn finishes binding. Schedule it as a background
        # task with a short grace period.
        async def _deferred() -> None:
            await asyncio.sleep(0.5)
            urls = load_peers_urls(PEERS_FILE)
            log.info("discovering %d peers from %s", len(urls), PEERS_FILE)
            await registry.discover(urls)
            log.info("discovery done: %d peer(s) found", len(registry.peers))
            # Pre-warm dssgraph-server's Google Sheets Redis cache so the
            # Reports Agent's `connector_id`-only header path works on the
            # very first call. Non-fatal if it fails.
            log.info("warming Google Sheets Redis cache...")
            ok = await warm_google_sheets_cache()
            log.info("Google Sheets cache warm-up: %s", "ok" if ok else "skipped/failed")
        asyncio.create_task(_deferred())

    @app.get("/")
    async def root() -> dict:
        return {
            "service": "a2a-demo",
            "agents": ["time", "reports", "storefront", "copilot"],
            "peers_discovered": len(registry.peers),
            "endpoints": [
                "/<agent>/.well-known/agent-card.json",
                "GET /api/peers",
                "POST /api/rescan",
                "WS /ws",
            ],
        }

    @app.get("/api/peers")
    async def list_peers() -> dict:
        return {"peers": registry.for_browser()}

    @app.post("/api/rescan")
    async def rescan_peers() -> dict:
        urls = load_peers_urls(PEERS_FILE)
        await registry.discover(urls)
        return {"peers": registry.for_browser()}

    @app.websocket("/ws")
    async def chat_ws(ws: WebSocket) -> None:
        """Browser chat bridge.

        Browser → server: {"type":"prompt", "text":"..."}
        Server → browser:
          - {"type":"trace", "kind": "...", ...}
          - {"type":"reply", "text": "..."}
          - {"type":"error", "message": "..."}
        """
        await ws.accept()
        # Per-connection trace queue → forwarded to browser as soon as events land.
        trace_q: asyncio.Queue = asyncio.Queue()

        async def pump_traces() -> None:
            while True:
                evt = await trace_q.get()
                if evt is None:
                    return
                try:
                    await ws.send_text(json.dumps({"type": "trace", **evt}))
                except Exception:
                    return

        pump_task = asyncio.create_task(pump_traces())

        # Use a per-connection executor that shares the registry but has its own trace sink.
        local_copilot = CopilotAgentExecutor(registry=registry, trace_sink=trace_q)

        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except Exception:
                    await ws.send_text(json.dumps({"type": "error", "message": "bad JSON"}))
                    continue

                if msg.get("type") != "prompt":
                    continue
                user_text = msg.get("text", "")

                # Step: registry status (so the UI can show what discovery yielded)
                await trace_q.put({
                    "kind": "registry_status",
                    "peers": [{"url": p.url, "name": p.name} for p in registry.peers],
                })

                # Step: router runs.
                await trace_q.put({"kind": "router_start"})

                # Run the same router the A2A copilot uses (so the browser sees identical behavior).
                decision = await copilot_route(user_text, registry)
                await trace_q.put({
                    "kind": "router_decision",
                    "decision": decision.kind,
                    "reason": decision.reason,
                    "peer_url": decision.peer_url,
                    "peer_name": (registry.by_url(decision.peer_url).name
                                  if decision.peer_url and registry.by_url(decision.peer_url)
                                  else None),
                })

                if decision.kind in ("faq", "chitchat"):
                    await ws.send_text(json.dumps({"type": "reply", "text": decision.text or "(empty)"}))
                    continue

                # peer: delegate using a fresh httpx client per turn
                peer = registry.by_url(decision.peer_url or "")
                if not peer or not peer.card:
                    await ws.send_text(json.dumps({"type": "error",
                                                    "message": f"peer {decision.peer_url} not in registry"}))
                    continue

                await trace_q.put({
                    "kind": "peer_call_start",
                    "peer_url": decision.peer_url,
                    "peer_name": peer.name,
                })

                import httpx
                from a2a.client import ClientConfig, ClientFactory
                from a2a.types import (Message, Part, Role,
                                       SendMessageConfiguration, SendMessageRequest)

                try:
                    async with httpx.AsyncClient(timeout=60.0) as http:
                        factory = ClientFactory(config=ClientConfig(httpx_client=http))
                        peer_client = factory.create(peer.card)
                        req = SendMessageRequest(
                            message=Message(
                                message_id=uuid.uuid4().hex,
                                role=Role.ROLE_USER,
                                parts=[Part(text=user_text)],
                            ),
                            configuration=SendMessageConfiguration(accepted_output_modes=["text/plain"]),
                        )
                        final_text = ""
                        async for evt in peer_client.send_message(req):
                            wh = evt.WhichOneof("payload") if hasattr(evt, "WhichOneof") else None
                            if wh == "status_update":
                                m = evt.status_update.status.message
                                if m and m.parts:
                                    txt = " ".join(p.text for p in m.parts if p.text)
                                    if txt:
                                        final_text = txt
                            elif wh == "message":
                                if evt.message.parts:
                                    txt = " ".join(p.text for p in evt.message.parts if p.text)
                                    if txt:
                                        final_text = txt
                    await trace_q.put({
                        "kind": "peer_call_done",
                        "peer_url": decision.peer_url,
                        "peer_name": peer.name,
                        "preview": final_text[:140],
                    })
                    await ws.send_text(json.dumps({"type": "reply",
                                                    "text": final_text or "(peer returned no text)"}))
                except Exception as e:
                    log.exception("delegation failed")
                    await trace_q.put({
                        "kind": "peer_call_failed",
                        "peer_url": decision.peer_url,
                        "peer_name": peer.name,
                        "error": str(e),
                    })
                    await ws.send_text(json.dumps({"type": "error", "message": str(e)}))

        except WebSocketDisconnect:
            log.info("ws disconnected")
        finally:
            await trace_q.put(None)
            try:
                await pump_task
            except Exception:
                pass

    return app


app = create_app()
