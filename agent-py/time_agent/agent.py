"""Time Agent executor — pure Python, no LLM, no MCP."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue

from common.a2a_helpers import emit_simple_reply

log = logging.getLogger(__name__)


def _classify(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("date", "today", "what day", "what's the day")):
        return "date.today"
    if any(k in t for k in ("time", "clock", "now", "hour")):
        return "time.now"
    return "unknown"


def _run(intent: str) -> str:
    now = datetime.now(timezone.utc)
    if intent == "time.now":
        return f"The current time (UTC) is {now.strftime('%H:%M:%S')}."
    if intent == "date.today":
        return f"Today's date is {now.strftime('%Y-%m-%d')}."
    return (
        "I can only tell the current time or today's date. "
        "Try 'what time is it?' or 'what is today's date?'"
    )


class TimeAgentExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_text = context.get_user_input() or ""
        log.info("time_agent received: %r", user_text)
        answer = _run(_classify(user_text))
        await emit_simple_reply(context=context, event_queue=event_queue, answer_text=answer)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        log.info("time_agent cancel: no-op")
