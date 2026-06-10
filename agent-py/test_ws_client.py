"""Drive the copilot via WebSocket — simulates what the browser will do."""
from __future__ import annotations

import asyncio
import json
import sys

import websockets


PROMPTS = [
    "hi",
    "what time is it?",
    "list my spreadsheets",
    "what categories do we have?",
    "what is your return policy?",
]


async def main() -> None:
    uri = "ws://127.0.0.1:9000/ws"
    print(f"connecting {uri}\n")
    async with websockets.connect(uri) as ws:
        for q in PROMPTS:
            print(f"\n=== USER: {q} ===")
            await ws.send(json.dumps({"type": "prompt", "text": q}))
            # Drain messages until we see a 'reply' (or 'error')
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=60.0)
                msg = json.loads(raw)
                if msg.get("type") == "trace":
                    print(f"  [trace] kind={msg.get('kind')} kind_={msg.get('kind_')} reason={msg.get('reason')!r}")
                elif msg.get("type") == "reply":
                    text = msg.get("text", "")
                    print(f"  REPLY: {text[:400]}")
                    break
                elif msg.get("type") == "error":
                    print(f"  ERROR: {msg.get('message')}")
                    break
                else:
                    print(f"  ? {msg}")


if __name__ == "__main__":
    asyncio.run(main())
