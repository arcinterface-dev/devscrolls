"""In-process async event bus for streaming live workflow updates over SSE."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Set

logger = logging.getLogger(__name__)


def format_sse(event: str, data: Dict[str, Any]) -> str:
    """Formats a single Server-Sent Event frame."""
    payload = json.dumps(data, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


class WorkflowEventBus:
    """Broadcasts workflow run and step transitions to connected dashboard clients."""

    def __init__(self, max_queue_size: int = 128):
        self._subscribers: Set[asyncio.Queue[Dict[str, Any]]] = set()
        self._max_queue_size = max_queue_size

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[Dict[str, Any]]]:
        queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)

    def publish(self, event_type: str, data: Dict[str, Any]) -> None:
        """Non-blocking fan-out to all active SSE subscribers."""
        if not self._subscribers:
            return
        message = {"event": event_type, "data": data}
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(message)
            except Exception as exc:
                logger.debug(f"Dropping slow workflow SSE subscriber: {exc}")
                self._subscribers.discard(queue)


workflow_event_bus = WorkflowEventBus()
