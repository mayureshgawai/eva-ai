from __future__ import annotations

import subprocess
import sys

from pydantic import BaseModel, Field

from tools.base import Tool, ToolResult

DEFAULT_TIMEOUT_SECONDS = 30
MAX_OUTPUT_CHARS = 10_000


class PythonToolInput(BaseModel):
    code: str = Field(description="Python source code to execute")
    timeout_seconds: int = Field(default=DEFAULT_TIMEOUT_SECONDS, description="Kill the code after this many seconds")


class PythonTool(Tool):
    name = "python"
    description = "Execute a snippet of Python code in an isolated subprocess and return its stdout/stderr."
    input_model = PythonToolInput
    is_write = True

    def execute(self, params: PythonToolInput) -> ToolResult:
        try:
            completed = subprocess.run(
                [sys.executable, "-c", params.code],
                capture_output=True,
                text=True,
                timeout=params.timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(success=False, error=f"Code timed out after {params.timeout_seconds}s")

        output = (completed.stdout + completed.stderr)[:MAX_OUTPUT_CHARS]
        if completed.returncode != 0:
            return ToolResult(success=False, output=output, error=f"Exit code {completed.returncode}")
        return ToolResult(success=True, output=output or "(no output)")
