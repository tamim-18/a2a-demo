"""Storefront Agent — wraps dssgraph-server's Karbar MCP.

Karbar's MCP uses an unusual convention: the `access_token` HTTP header
carries the API base URL (e.g. https://admin.karbar.shop/api), not a bearer
token. We pass that through.
"""
from __future__ import annotations

import logging
import os

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue

from common.a2a_helpers import emit_failure, emit_simple_reply
from common.mcp_react import run_mcp_react

log = logging.getLogger(__name__)


SYSTEM_PROMPT = """\
You are the Storefront Agent for the Karbar e-commerce platform.
You can search products, list categories and brands, validate coupons,
and fetch product details.

When the user asks:
- pick the right tool
- call it (use defaults like locale='en' unless stated otherwise)
- summarize the result in plain text — for product lists, show name + price + stock briefly

Never expose raw JSON unless asked. Report errors clearly.
"""


class StorefrontAgentExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_text = context.get_user_input() or ""
        log.info("storefront_agent received: %r", user_text)

        base = os.environ.get("DSSGRAPH_BASE", "http://localhost:8080")
        karbar_api = os.environ.get("KARBAR_API_BASE", "https://admin.karbar.shop/api")

        try:
            answer = await run_mcp_react(
                user_text=user_text,
                mcp_url=f"{base}/karbar/mcp",
                mcp_headers={"access_token": karbar_api},  # Karbar quirk: header holds base URL
                system_prompt=SYSTEM_PROMPT,
                tool_allowlist=None,
            )
        except Exception as e:
            log.exception("storefront_agent ReAct failed")
            await emit_failure(
                context=context,
                event_queue=event_queue,
                error_text=f"Storefront Agent error: {e}",
            )
            return

        await emit_simple_reply(context=context, event_queue=event_queue, answer_text=answer)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        log.info("storefront_agent cancel: no-op (single-turn)")
