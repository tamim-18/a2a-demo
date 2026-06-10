"""Shared ReAct loop: LangChain + OpenAI + an MCP server over streamable_http.

Reusable by Reports Agent (Google Sheets) and Storefront Agent (Karbar) —
they only differ by the MCP URL, the headers (auth), and the system prompt.

Returns plain text. Streaming-friendly (uses langgraph + astream_events) but
this demo's A2A executors just await the full text and emit it as one
`updater.complete()` — keeps the protocol code simple. Streaming chunks
through A2A is a Phase B follow-up.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent

log = logging.getLogger(__name__)


def humanize_mcp_error(raw: str) -> str:
    """Translate noisy MCP/FastMCP error strings into something a user can act on."""
    s = raw or ""
    low = s.lower()
    if "failed to resolve dependency 'creds'" in low or "no cached token" in low:
        return (
            "Google Sheets OAuth is not active for this connector. "
            "Reconnect Google Sheets in dssgraph-server, then restart the A2A host."
        )
    if "invalid_grant" in low or "has been revoked" in low or "reconnect required" in low:
        return (
            "Google Sheets refresh token has been revoked. "
            "Reconnect Google Sheets in dssgraph-server to issue a new one."
        )
    if "missing access_token or connector_id header" in low:
        return "The MCP server didn't receive an auth header from the agent."
    return s


async def run_mcp_react(
    *,
    user_text: str,
    mcp_url: str,
    mcp_headers: dict[str, str],
    system_prompt: str,
    tool_allowlist: list[str] | None = None,
    model: str | None = None,
) -> str:
    """Run a one-shot ReAct turn against a remote MCP server. Return the final assistant text."""
    model = model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set")

    client = MultiServerMCPClient({
        "mcp": {
            "url": mcp_url,
            "transport": "streamable_http",
            "headers": mcp_headers,
        }
    })
    tools = await client.get_tools(server_name="mcp")
    if tool_allowlist:
        allowed = set(tool_allowlist)
        tools = [t for t in tools if t.name in allowed]
    log.info("mcp_react: %d tool(s) available — %s", len(tools), [t.name for t in tools])

    llm = init_chat_model(model=model, model_provider="openai", api_key=api_key, temperature=0)
    agent = create_react_agent(llm, tools)

    initial = {"messages": [SystemMessage(content=system_prompt), HumanMessage(content=user_text)]}
    out = await agent.ainvoke(initial)

    # Last AIMessage with content is the answer.
    for msg in reversed(out.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            if isinstance(msg.content, list):
                texts = []
                for block in msg.content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        texts.append(block.get("text", ""))
                    elif isinstance(block, str):
                        texts.append(block)
                return "\n".join(texts).strip() or "(no answer)"
            return str(msg.content).strip() or "(no answer)"
    return "(no answer)"
