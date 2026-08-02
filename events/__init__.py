"""Event-driven backbone: components talk through events, not direct calls."""

from events.event_bus import EventBus, event_bus
from events.event_types import EventType
from events.schemas import Event

__all__ = ["Event", "EventBus", "EventType", "event_bus"]
