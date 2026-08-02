from __future__ import annotations

from pydantic import BaseModel, Field


class PlannedStep(BaseModel):
    goal: str = Field(description="What this step should accomplish")
    tool: str = Field(description="Name of the tool to invoke for this step")
    tool_input: dict = Field(default_factory=dict, description="Arguments to pass to the tool")
    priority: int = Field(default=0, description="Lower runs first")


class Plan(BaseModel):
    steps: list[PlannedStep] = Field(default_factory=list)
