"""Copilot's A2A executor — also acts as an A2A *client* to delegate to peers.

Sources of truth:
  - copilot.router.route(...)   — decides what to do
  - copilot.discovery.AgentRegistry — populated at app startup by app.py
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Optional

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import Message, Part, Role, SendMessageConfiguration, SendMessageRequest

from common.a2a_helpers import emit_failure, emit_simple_reply
from copilot.discovery import AgentRegistry
from copilot.router import RouteDecision, route

log = logging.getLogger(__name__)


class CopilotAgentExecutor(AgentExecutor):
    """A2A executor for the copilot. Holds a reference to the shared registry."""

    def __init__(self, registry: AgentRegistry, trace_sink: Optional[asyncio.Queue] = None) -> None:
        self.registry = registry
        # Optional out-of-band trace sink — the WS bridge can subscribe to see
        # routing decisions live. None means no tracing.
        self.trace_sink = trace_sink

    async def _trace(self, kind: str, **fields) -> None:
        if self.trace_sink is None:
            return
        try:
            await self.trace_sink.put({"kind": kind, **fields})
        except Exception:
            pass

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_text = context.get_user_input() or ""
        log.info("copilot received: %r", user_text)
        await self._trace("router_start", user_text=user_text)

        try:
            decision: RouteDecision = await route(user_text, self.registry)
        except Exception as e:
            log.exception("router failed")
            await emit_failure(
                context=context, event_queue=event_queue,
                error_text=f"Router error: {e}",
            )
            return

        await self._trace("router_decision", kind=decision.kind, reason=decision.reason,
                          peer_url=decision.peer_url)
        log.info("router decision: kind=%s reason=%s", decision.kind, decision.reason)

        if decision.kind in ("faq", "chitchat"):
            await emit_simple_reply(
                context=context, event_queue=event_queue,
                answer_text=decision.text or "(no answer)",
            )
            return

        # decision.kind == "peer" → delegate via A2A
        peer = self.registry.by_url(decision.peer_url or "")
        if not peer or not peer.card:
            await emit_failure(
                context=context, event_queue=event_queue,
                error_text=f"Internal: peer {decision.peer_url} not in registry.",
            )
            return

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
                        msg = evt.status_update.status.message
                        if msg and msg.parts:
                            txt = " ".join(p.text for p in msg.parts if p.text)
                            if txt:
                                final_text = txt
                    elif wh == "message":
                        if evt.message.parts:
                            txt = " ".join(p.text for p in evt.message.parts if p.text)
                            if txt:
                                final_text = txt
            await self._trace("peer_done", peer_url=decision.peer_url, text_preview=final_text[:200])
        except Exception as e:
            log.exception("delegation to %s failed", decision.peer_url)
            await emit_failure(
                context=context, event_queue=event_queue,
                error_text=f"Delegation to {peer.name} failed: {e}",
            )
            return

        await emit_simple_reply(
            context=context, event_queue=event_queue,
            answer_text=final_text or "(peer returned no text)",
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        log.info("copilot cancel: no-op (single-turn)")
