from __future__ import annotations

from pydantic import ValidationError

from config.logging_config import get_logger
from tools.base import Tool, ToolResult
from tools.browser_tool import BrowserTool
from tools.file_tool import FileTool
from tools.python_tool import PythonTool
from tools.search_tool import SearchTool
from tools.terminal_tool import TerminalTool

logger = get_logger(__name__)


def _default_tools() -> list[Tool]:
    return [FileTool(), TerminalTool(), PythonTool(), BrowserTool(), SearchTool()]


class ToolManager:
    """Registry of tools: validates input, executes the selected tool, returns a structured result.

    This is the only thing that ever calls a tool directly - the Planner only
    sees `describe_tools()` (for building its prompt), and the Executor only
    calls `execute()`.
    """

    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {t.name: t for t in (tools if tools is not None else _default_tools())}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_tools(self) -> list[Tool]:
        return list(self._tools.values())

    def describe_tools(self) -> list[dict[str, object]]:
        """Compact tool specs (name/description/input schema/is_write) for the Planner's prompt."""
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_model.model_json_schema(),
                "is_write": tool.is_write,
            }
            for tool in self._tools.values()
        ]

    def execute(self, name: str, raw_input: dict) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(success=False, error=f"Unknown tool: {name}")

        try:
            params = tool.input_model.model_validate(raw_input)
        except ValidationError as exc:
            return ToolResult(success=False, error=f"Invalid input for tool '{name}': {exc}")

        try:
            return tool.execute(params)
        except Exception as exc:  # noqa: BLE001 - a tool crashing must never crash the Executor
            logger.error("tool_execution_crashed", tool=name, error=str(exc))
            return ToolResult(success=False, error=f"Tool '{name}' crashed: {exc}")


tool_manager = ToolManager()
