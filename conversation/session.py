from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SessionContext:
    """In-memory conversation state for one session (one CLI run, one future WS connection, ...).

    Process-local and lost on restart for now - persisting sessions across
    restarts is a later concern, not needed for Phase 2's Brain/Conversation
    Manager work.
    """

    session_id: str
    history: list[tuple[str, str]] = field(default_factory=list)

    def record(self, role: str, content: str) -> None:
        self.history.append((role, content))
