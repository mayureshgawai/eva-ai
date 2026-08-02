from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from events.event_types import EventType


class Event(BaseModel):
    """Envelope carried across the event bus.

    `correlation_id` ties every event emitted while handling one user
    request together, so logs/audit trail for a single task can be
    reconstructed later even though components are decoupled.
    """

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: EventType
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = None
