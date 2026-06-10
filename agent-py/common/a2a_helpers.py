"""Shared helpers for A2A executors — collapse boilerplate around enqueueing
a Task + status transitions + final message.
"""
from __future__ import annotations

from a2a.helpers import new_task_from_user_message
from a2a.server.agent_execution import RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import Part


async def emit_simple_reply(
    *, context: RequestContext, event_queue: EventQueue, answer_text: str,
) -> None:
    """Standard pattern: enqueue task (if new) → start_work → complete with text."""
    if context.current_task is None:
        task = new_task_from_user_message(context.message)
        await event_queue.enqueue_event(task)
        task_id = task.id
        context_id = task.context_id
    else:
        task_id = context.task_id
        context_id = context.context_id

    updater = TaskUpdater(
        event_queue=event_queue,
        task_id=task_id,
        context_id=context_id,
    )
    await updater.start_work()
    reply = updater.new_agent_message(parts=[Part(text=answer_text)])
    await updater.complete(message=reply)


async def emit_failure(
    *, context: RequestContext, event_queue: EventQueue, error_text: str,
) -> None:
    """Fail the task with an explanation message."""
    if context.current_task is None:
        task = new_task_from_user_message(context.message)
        await event_queue.enqueue_event(task)
        task_id = task.id
        context_id = task.context_id
    else:
        task_id = context.task_id
        context_id = context.context_id

    updater = TaskUpdater(
        event_queue=event_queue,
        task_id=task_id,
        context_id=context_id,
    )
    reply = updater.new_agent_message(parts=[Part(text=error_text)])
    await updater.failed(message=reply)
