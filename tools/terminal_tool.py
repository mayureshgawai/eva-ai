from __future__ import annotations

import platform
import subprocess

from pydantic import BaseModel, Field

from tools.base import Tool, ToolResult

DEFAULT_TIMEOUT_SECONDS = 30
MAX_OUTPUT_CHARS = 10_000
_IS_WINDOWS = platform.system() == "Windows"


class TerminalToolInput(BaseModel):
    command: str = Field(description="Shell command to execute")
    timeout_seconds: int = Field(default=DEFAULT_TIMEOUT_SECONDS, description="Kill the command after this many seconds")


class TerminalTool(Tool):
    name = "terminal"
    description = (
        "Execute a shell command on the user's machine and return its stdout/stderr. "
        + (
            "Commands run through PowerShell on Windows - write PowerShell syntax "
            "(e.g. Get-Partition, Start-Process), not cmd.exe or POSIX shell syntax."
            if _IS_WINDOWS
            else "Commands run through /bin/sh - write POSIX shell syntax."
        )
    )
    input_model = TerminalToolInput
    is_write = True

    def execute(self, params: TerminalToolInput) -> ToolResult:
        args = (
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", params.command]
            if _IS_WINDOWS
            else ["/bin/sh", "-c", params.command]
        )
        try:
            completed = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=params.timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(success=False, error=f"Command timed out after {params.timeout_seconds}s")

        output = (completed.stdout + completed.stderr)[:MAX_OUTPUT_CHARS]
        if completed.returncode != 0:
            return ToolResult(success=False, output=output, error=f"Exit code {completed.returncode}")
        return ToolResult(success=True, output=output or "(no output)")
