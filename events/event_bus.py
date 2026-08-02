from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable

from config.logging_config import get_logger
from events.event_types import EventType
from events.schemas import Event

logger = get_logger(__name__)

EventHandler = Callable[[Event], Awaitable[None]]


class EventBus:
    """In-process async publish/subscribe bus.

    Deliberately just asyncio + dicts for Phase 1 - no external broker.
    The subscribe/publish surface is broker-agnostic, so a Redis-backed
    implementation can replace this later without touching callers.
    """

    def __init__(self) -> None:
        self._subscribers: dict[EventType, list[EventHandler]] = defaultdict(list)
        self._global_subscribers: list[EventHandler] = []

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        self._subscribers[event_type].append(handler)

    def subscribe_all(self, handler: EventHandler) -> None:
        """Register a handler that receives every event, regardless of type (e.g. audit logging)."""
        self._global_subscribers.append(handler)

    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        if handler in self._subscribers[event_type]:
            self._subscribers[event_type].remove(handler)

    async def publish(self, event: Event) -> None:
        logger.info(
            "event_published",
            event_type=event.event_type.value,
            event_id=event.event_id,
            correlation_id=event.correlation_id,
        )
        handlers = list(self._subscribers[event.event_type]) + list(self._global_subscribers)
        results = await asyncio.gather(*(handler(event) for handler in handlers), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.error(
                    "event_handler_failed",
                    error=str(result),
                    event_type=event.event_type.value,
                    event_id=event.event_id,
                )


event_bus = EventBus()
