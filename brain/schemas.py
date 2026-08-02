from __future__ import annotations

from pydantic import BaseModel


class BrainDecision(BaseModel):
    """What the Brain decided to do with a message.

    If `requires_planning` is True, `response` is left None - the Planner
    and Executor take over, and the Brain is called again afterwards (via
    `summarize`) to turn their observations into the final reply.
    """

    requires_planning: bool
    response: str | None = None


class Observation(BaseModel):
    """One executed step's outcome, in the plain shape `summarize()` needs.

    Deliberately not the Executor's own `StepObservation` type - the Brain
    must not depend on the Executor (Planner already depends on the Brain,
    and Executor depends on the Planner, so a Brain -> Executor import would
    cycle straight back).
    """

    goal: str
    tool: str
    success: bool
    output: str | None = None
    error: str | None = None
