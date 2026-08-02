from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel


class ToolResult(BaseModel):
    success: bool
    output: str | None = None
    error: str | None = None


class Tool(ABC):
    """Base class every tool implements.

    Tool Manager validates raw input against `input_model` before calling
    `execute`, so tools never see malformed input. `is_write=True` means the
    tool can mutate filesystem/system/network state - the Permission Manager
    gates those behind confirmation under the `ask_before_write` policy.
    """

    name: str
    description: str
    input_model: type[BaseModel]
    is_write: bool = False

    @abstractmethod
    def execute(self, params: BaseModel) -> ToolResult: ...
