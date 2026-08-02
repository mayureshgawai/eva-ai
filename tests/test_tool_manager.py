from __future__ import annotations

from pydantic import BaseModel

from tools.base import Tool, ToolResult
from tools.registry import ToolManager


class _EchoInput(BaseModel):
    text: str


class _EchoTool(Tool):
    name = "echo"
    description = "Echoes back the given text"
    input_model = _EchoInput
    is_write = False

    def execute(self, params: _EchoInput) -> ToolResult:
        return ToolResult(success=True, output=params.text)


class _CrashingTool(Tool):
    name = "crasher"
    description = "Always raises"
    input_model = _EchoInput
    is_write = True

    def execute(self, params: _EchoInput) -> ToolResult:
        raise RuntimeError("kaboom")


def test_default_tool_manager_registers_all_five_initial_tools() -> None:
    manager = ToolManager()
    names = {t.name for t in manager.list_tools()}

    assert names == {"file", "terminal", "python", "browser", "search"}


def test_describe_tools_includes_schema_and_write_flag() -> None:
    manager = ToolManager()
    specs = manager.describe_tools()
    by_name = {s["name"]: s for s in specs}

    assert by_name["search"]["is_write"] is False
    assert by_name["terminal"]["is_write"] is True
    assert "properties" in by_name["file"]["input_schema"]


def test_execute_validates_input_and_runs_tool() -> None:
    manager = ToolManager(tools=[_EchoTool()])
    result = manager.execute("echo", {"text": "hi"})

    assert result.success is True
    assert result.output == "hi"


def test_execute_unknown_tool_returns_error() -> None:
    manager = ToolManager(tools=[_EchoTool()])
    result = manager.execute("does_not_exist", {})

    assert result.success is False
    assert "Unknown tool" in result.error


def test_execute_invalid_input_returns_error_without_calling_tool() -> None:
    manager = ToolManager(tools=[_EchoTool()])
    result = manager.execute("echo", {"wrong_field": "hi"})

    assert result.success is False
    assert "Invalid input" in result.error


def test_execute_survives_a_crashing_tool() -> None:
    manager = ToolManager(tools=[_CrashingTool()])
    result = manager.execute("crasher", {"text": "hi"})

    assert result.success is False
    assert "crashed" in result.error
