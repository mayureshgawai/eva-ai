from __future__ import annotations

import json
import sys
from pathlib import Path

from tools import browser_tool, search_tool
from tools.file_tool import FileTool, FileToolInput
from tools.python_tool import PythonTool, PythonToolInput
from tools.terminal_tool import _IS_WINDOWS, TerminalTool, TerminalToolInput


def _python_invocation(code: str) -> str:
    """Build a command in the syntax TerminalTool's actual shell expects.

    On Windows that's PowerShell, which needs the call operator `&` to
    invoke a quoted executable path with arguments - a bare quoted path
    followed by args is a parse error there (unlike cmd.exe/POSIX sh).
    """
    quoted = f'"{sys.executable}" -c "{code}"'
    return f"& {quoted}" if _IS_WINDOWS else quoted


class _FakeHTTPResponse:
    def __init__(self, body: bytes, charset: str = "utf-8") -> None:
        self._body = body
        self._charset = charset
        self.headers = self

    def get_content_charset(self) -> str:
        return self._charset

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


def test_file_tool_write_then_read(tmp_path: Path) -> None:
    tool = FileTool()
    target = tmp_path / "note.txt"

    write_result = tool.execute(FileToolInput(operation="write", path=str(target), content="hello eva"))
    assert write_result.success is True

    read_result = tool.execute(FileToolInput(operation="read", path=str(target)))
    assert read_result.success is True
    assert read_result.output == "hello eva"


def test_file_tool_read_missing_file_fails(tmp_path: Path) -> None:
    tool = FileTool()
    result = tool.execute(FileToolInput(operation="read", path=str(tmp_path / "missing.txt")))

    assert result.success is False
    assert "Not a file" in result.error


def test_file_tool_list_directory(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "sub").mkdir()

    tool = FileTool()
    result = tool.execute(FileToolInput(operation="list", path=str(tmp_path)))

    assert result.success is True
    assert "a.txt" in result.output
    assert "sub/" in result.output


def test_file_tool_write_requires_content(tmp_path: Path) -> None:
    tool = FileTool()
    result = tool.execute(FileToolInput(operation="write", path=str(tmp_path / "x.txt"), content=None))

    assert result.success is False
    assert "content is required" in result.error


def test_terminal_tool_success() -> None:
    tool = TerminalTool()
    result = tool.execute(TerminalToolInput(command=_python_invocation("print(1 + 1)")))

    assert result.success is True
    assert "2" in result.output


def test_terminal_tool_nonzero_exit_is_failure() -> None:
    tool = TerminalTool()
    result = tool.execute(TerminalToolInput(command=_python_invocation("import sys; sys.exit(1)")))

    assert result.success is False
    assert "Exit code 1" in result.error


def test_python_tool_captures_stdout() -> None:
    tool = PythonTool()
    result = tool.execute(PythonToolInput(code="print('hello from python tool')"))

    assert result.success is True
    assert "hello from python tool" in result.output


def test_python_tool_reports_exceptions_as_failure() -> None:
    tool = PythonTool()
    result = tool.execute(PythonToolInput(code="raise ValueError('boom')"))

    assert result.success is False
    assert "Exit code" in result.error


def test_python_tool_times_out() -> None:
    tool = PythonTool()
    result = tool.execute(PythonToolInput(code="import time; time.sleep(5)", timeout_seconds=1))

    assert result.success is False
    assert "timed out" in result.error


class _FakeBrowserRuntime:
    """Stands in for `_BrowserRuntime` so BrowserTool's operation-dispatch logic can be
    tested without ever touching a real Playwright/Chromium instance (slow, needs a
    display, and is validated live instead - see the README)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def navigate(self, url: str) -> browser_tool.ToolResult:
        self.calls.append(("navigate", (url,)))
        return browser_tool.ToolResult(success=True, output=f"navigated to {url}")

    def click(self, target: str) -> browser_tool.ToolResult:
        self.calls.append(("click", (target,)))
        return browser_tool.ToolResult(success=True, output=f"clicked {target}")

    def type_text(self, target: str, text: str, submit: bool) -> browser_tool.ToolResult:
        self.calls.append(("type_text", (target, text, submit)))
        return browser_tool.ToolResult(success=True, output=f"typed {text!r} into {target}")

    def read_text(self) -> browser_tool.ToolResult:
        self.calls.append(("read_text", ()))
        return browser_tool.ToolResult(success=True, output="page text")

    def close(self) -> browser_tool.ToolResult:
        self.calls.append(("close", ()))
        return browser_tool.ToolResult(success=True, output="closed")


def _browser_tool_with_fake_runtime() -> tuple[browser_tool.BrowserTool, _FakeBrowserRuntime]:
    tool = browser_tool.BrowserTool()
    fake = _FakeBrowserRuntime()
    tool._runtime = fake
    return tool, fake


def test_browser_tool_navigate_requires_url() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="navigate"))

    assert result.success is False
    assert "url is required" in result.error
    assert fake.calls == []


def test_browser_tool_navigate_calls_runtime() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="navigate", url="https://example.com"))

    assert result.success is True
    assert fake.calls == [("navigate", ("https://example.com",))]


def test_browser_tool_click_requires_target() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="click"))

    assert result.success is False
    assert "target is required" in result.error
    assert fake.calls == []


def test_browser_tool_click_calls_runtime() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="click", target="Sunflower"))

    assert result.success is True
    assert fake.calls == [("click", ("Sunflower",))]


def test_browser_tool_type_requires_target_and_text() -> None:
    tool, fake = _browser_tool_with_fake_runtime()

    missing_target = tool.execute(browser_tool.BrowserToolInput(operation="type", text="sunflower"))
    missing_text = tool.execute(browser_tool.BrowserToolInput(operation="type", target="Search"))

    assert missing_target.success is False
    assert "target and text are required" in missing_target.error
    assert missing_text.success is False
    assert "target and text are required" in missing_text.error
    assert fake.calls == []


def test_browser_tool_type_calls_runtime() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(
        browser_tool.BrowserToolInput(operation="type", target="Search", text="sunflower", submit=True)
    )

    assert result.success is True
    assert fake.calls == [("type_text", ("Search", "sunflower", True))]


def test_browser_tool_type_defaults_submit_to_false() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    tool.execute(browser_tool.BrowserToolInput(operation="type", target="Search", text="sunflower"))

    assert fake.calls == [("type_text", ("Search", "sunflower", False))]


def test_browser_tool_read_text_calls_runtime() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="read_text"))

    assert result.output == "page text"
    assert fake.calls == [("read_text", ())]


def test_browser_tool_close_calls_runtime() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="close"))

    assert result.output == "closed"
    assert fake.calls == [("close", ())]


def test_browser_tool_unknown_operation() -> None:
    tool, fake = _browser_tool_with_fake_runtime()
    result = tool.execute(browser_tool.BrowserToolInput(operation="fly"))

    assert result.success is False
    assert "Unknown operation" in result.error
    assert fake.calls == []


def test_search_tool_requires_api_key(monkeypatch) -> None:
    monkeypatch.setattr(search_tool.settings, "tavily_api_key", None)

    tool = search_tool.SearchTool()
    result = tool.execute(search_tool.SearchToolInput(query="anything"))

    assert result.success is False
    assert "TAVILY_API_KEY" in result.error


def test_search_tool_returns_answer_and_results(monkeypatch) -> None:
    monkeypatch.setattr(search_tool.settings, "tavily_api_key", "fake-key")
    payload = {
        "answer": "Eva is a personal AI assistant.",
        "results": [{"title": "Eva Docs", "url": "https://example.com/eva", "content": "Details about Eva."}],
    }
    monkeypatch.setattr(
        search_tool.urllib.request, "urlopen", lambda *a, **k: _FakeHTTPResponse(json.dumps(payload).encode())
    )

    tool = search_tool.SearchTool()
    result = tool.execute(search_tool.SearchToolInput(query="what is eva"))

    assert result.success is True
    assert "Eva is a personal AI assistant." in result.output
    assert "Eva Docs" in result.output
    assert "https://example.com/eva" in result.output


def test_search_tool_no_results(monkeypatch) -> None:
    monkeypatch.setattr(search_tool.settings, "tavily_api_key", "fake-key")
    monkeypatch.setattr(
        search_tool.urllib.request, "urlopen", lambda *a, **k: _FakeHTTPResponse(json.dumps({}).encode())
    )

    tool = search_tool.SearchTool()
    result = tool.execute(search_tool.SearchToolInput(query="asdkjaslkdjaslkdj"))

    assert result.success is True
    assert "No results found" in result.output


def test_search_tool_reports_network_errors(monkeypatch) -> None:
    import urllib.error

    monkeypatch.setattr(search_tool.settings, "tavily_api_key", "fake-key")

    def raise_error(*args: object, **kwargs: object):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(search_tool.urllib.request, "urlopen", raise_error)

    tool = search_tool.SearchTool()
    result = tool.execute(search_tool.SearchToolInput(query="x"))

    assert result.success is False
    assert "connection refused" in result.error
