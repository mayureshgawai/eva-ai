from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from tools.base import Tool, ToolResult

MAX_READ_CHARS = 20_000


class FileToolInput(BaseModel):
    operation: str = Field(description="One of: read, write, list")
    path: str = Field(description="Filesystem path to operate on")
    content: str | None = Field(default=None, description="Content to write (only for operation='write')")


class FileTool(Tool):
    name = "file"
    description = (
        "Read a file, write a file (creates/overwrites), or list a directory's contents. "
        "operation must be one of: read, write, list."
    )
    input_model = FileToolInput
    # A single flag per tool (not per-operation) keeps the permission model simple -
    # read is bundled in with write here, so any use of this tool is confirmed under ask_before_write.
    is_write = True

    def execute(self, params: FileToolInput) -> ToolResult:
        path = Path(params.path).expanduser()
        try:
            if params.operation == "read":
                if not path.is_file():
                    return ToolResult(success=False, error=f"Not a file: {path}")
                text = path.read_text(encoding="utf-8", errors="replace")
                return ToolResult(success=True, output=text[:MAX_READ_CHARS])

            if params.operation == "write":
                if params.content is None:
                    return ToolResult(success=False, error="content is required for operation='write'")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(params.content, encoding="utf-8")
                return ToolResult(success=True, output=f"Wrote {len(params.content)} characters to {path}")

            if params.operation == "list":
                if not path.is_dir():
                    return ToolResult(success=False, error=f"Not a directory: {path}")
                entries = sorted(p.name + ("/" if p.is_dir() else "") for p in path.iterdir())
                return ToolResult(success=True, output="\n".join(entries) or "(empty directory)")

            return ToolResult(success=False, error=f"Unknown operation: {params.operation}")
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
