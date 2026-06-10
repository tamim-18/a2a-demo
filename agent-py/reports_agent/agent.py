"""Reports Agent — wraps dssgraph-server's Google Sheets MCP.

Sends the Google OAuth access token directly in the `access_token` header.
dssgraph-server's `_get_credentials` falls back to this header when no
`connector_id` is present, so this path works without the Firestore
connector lookup. Token comes from the GS_ACCESS_TOKEN env var.
"""
from __future__ import annotations

import logging
import os

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue

from common.a2a_helpers import emit_failure, emit_simple_reply
from common.mcp_react import humanize_mcp_error, run_mcp_react

log = logging.getLogger(__name__)


SYSTEM_PROMPT = """\
You are the Reports Agent. You read and analyze the merchant's Google Sheets
on demand. You have a set of tools that talk to the Google Sheets API.

When the user asks a question:
- pick the right tool(s)
- call them
- summarize the result concisely in plain text

Never expose raw tool-call JSON unless the user explicitly asks for it.
Never invent data. If a tool returns an error, report it clearly.
"""


class ReportsAgentExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_text = context.get_user_input() or ""
        log.info("reports_agent received: %r", user_text)

        base = os.environ.get("DSSGRAPH_BASE", "http://localhost:8080")
        token = os.environ.get("GS_ACCESS_TOKEN", "")
        if not token:
            await emit_failure(
                context=context,
                event_queue=event_queue,
                error_text="GS_ACCESS_TOKEN env var not set; cannot reach Google Sheets MCP.",
            )
            return

        try:
            answer = await run_mcp_react(
                user_text=user_text,
                mcp_url=f"{base}/google_sheets/mcp",
                mcp_headers={"access_token": token},
                system_prompt=SYSTEM_PROMPT,
                tool_allowlist=None,  # let the agent see all 18 tools
            )
        except Exception as e:
            log.exception("reports_agent ReAct failed")
            await emit_failure(
                context=context,
                event_queue=event_queue,
                error_text=humanize_mcp_error(str(e)),
            )
            return

        # The ReAct loop usually doesn't raise on tool errors — it gives them
        # to the LLM as a ToolMessage and the LLM crafts a final reply. So
        # the raw error text often ends up in the answer string. Detect that
        # and replace it with the human-friendly version.
        cleaned = humanize_mcp_error(answer) if (
            "Failed to resolve dependency" in answer
            or "invalid_grant" in answer
            or "No cached token" in answer
        ) else answer

        await emit_simple_reply(context=context, event_queue=event_queue, answer_text=cleaned)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        log.info("reports_agent cancel: no-op (single-turn)")
