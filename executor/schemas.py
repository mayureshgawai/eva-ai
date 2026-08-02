from __future__ import annotations

from pydantic import BaseModel

from planner.schemas import PlannedStep


class StepObservation(BaseModel):
    step: PlannedStep
    success: bool
    output: str | None = None
    error: str | None = None
