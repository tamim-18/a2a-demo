"""Tiny A2A client: discover Time Agent, send a message, print the reply.

Smoke-test for Step 1 — proves the A2A server pattern works end-to-end
before we move on to MCP-backed agents.
"""
from __future__ import annotations

import asyncio
import sys
import uuid

import httpx
from a2a.client import A2ACardResolver, ClientFactory, ClientConfig
from a2a.types import Message, Part, Role, SendMessageConfiguration, SendMessageRequest


async def main(question: str) -> None:
    base = "http://127.0.0.1:9000/time"

    async with httpx.AsyncClient(timeout=15.0) as http:
        resolver = A2ACardResolver(httpx_client=http, base_url=base)
        card = await resolver.get_agent_card()
        print(f"discovered: {card.name} (v{card.version})")
        print(f"  skills: {[s.id for s in card.skills]}")

        factory = ClientFactory(config=ClientConfig(httpx_client=http))
        client = factory.create(card)

        req = SendMessageRequest(
            message=Message(
                message_id=uuid.uuid4().hex,
                role=Role.ROLE_USER,
                parts=[Part(text=question)],
            ),
            configuration=SendMessageConfiguration(accepted_output_modes=["text/plain"]),
        )
        print(f"\nask> {question}")
        final_text = ""
        async for evt in client.send_message(req):
            # StreamResponse is a oneof: task | status_update | artifact_update | message
            wh = evt.WhichOneof("payload") if hasattr(evt, "WhichOneof") else None
            if wh == "task":
                print(f"<= task created (state={evt.task.status.state})")
            elif wh == "status_update":
                state = evt.status_update.status.state
                msg = evt.status_update.status.message
                txt = " ".join(p.text for p in msg.parts if p.text) if msg.parts else ""
                print(f"<= status -> {state}" + (f" :: {txt}" if txt else ""))
                if txt:
                    final_text = txt
            elif wh == "message":
                txt = " ".join(p.text for p in evt.message.parts if p.text)
                print(f"<= message: {txt}")
                final_text = txt
            else:
                print(f"<= {wh}: (other)")
        print(f"\nfinal answer: {final_text}")


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "what time is it?"
    asyncio.run(main(q))
