from __future__ import annotations

from brain import brain
from brain.llm_client import LLMResult
from brain.schemas import BrainDecision, Observation


class _FakeClient:
    def __init__(self, result: LLMResult) -> None:
        self.result = result
        self.last_call: dict | None = None

    def generate(self, **kwargs) -> LLMResult:
        self.last_call = kwargs
        return self.result


def test_decide_without_tools_never_requires_planning(monkeypatch) -> None:
    decision = BrainDecision(requires_planning=False, response="mocked reply")
    fake_client = _FakeClient(LLMResult(text="", parsed=decision))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    result = brain.decide("hi")

    assert result.requires_planning is False
    assert result.response == "mocked reply"
    assert "No tools are currently available" in fake_client.last_call["system_instruction"]


def test_decide_with_tools_can_require_planning(monkeypatch) -> None:
    decision = BrainDecision(requires_planning=True, response=None)
    fake_client = _FakeClient(LLMResult(text="", parsed=decision))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    tool_specs = [{"name": "file", "description": "Read/write files", "input_schema": {}, "is_write": True}]
    result = brain.decide("read my notes.txt", tool_specs=tool_specs)

    assert result.requires_planning is True
    assert result.response is None
    assert "file: Read/write files" in fake_client.last_call["system_instruction"]


def test_decide_sends_history_before_current_message(monkeypatch) -> None:
    decision = BrainDecision(requires_planning=False, response="mocked reply")
    fake_client = _FakeClient(LLMResult(text="", parsed=decision))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    history = [("user", "My name is Mayuresh."), ("assistant", "Hello, Mayuresh.")]
    brain.decide("What is my name?", history)

    messages = fake_client.last_call["messages"]
    assert messages == [
        ("user", "My name is Mayuresh."),
        ("assistant", "Hello, Mayuresh."),
        ("user", "What is my name?"),
    ]


def test_decide_falls_back_to_parsing_text_when_parsed_is_missing(monkeypatch) -> None:
    payload = '{"requires_planning": false, "response": "from text"}'
    fake_client = _FakeClient(LLMResult(text=payload, parsed=None))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    result = brain.decide("hi")

    assert result.requires_planning is False
    assert result.response == "from text"


def test_summarize_reports_failed_steps_as_failed(monkeypatch) -> None:
    fake_client = _FakeClient(LLMResult(text="mocked text", parsed=None))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    observations = [
        Observation(goal="read file", tool="file", success=True, output="contents here"),
        Observation(goal="run command", tool="terminal", success=False, error="permission denied"),
    ]
    result = brain.summarize("do the thing", observations)

    assert result == "mocked text"
    prompt_text = fake_client.last_call["messages"][0][1]
    assert "[OK] read file (tool=file): contents here" in prompt_text
    assert "[FAILED] run command (tool=terminal): error: permission denied" in prompt_text


def test_summarize_includes_command_output_not_just_error_on_failure(monkeypatch) -> None:
    """Regression test: a failed step's `output` (often the real diagnostic - e.g.
    a shell's actual error text) must not be dropped in favor of just the exit code."""
    fake_client = _FakeClient(LLMResult(text="mocked text", parsed=None))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    observations = [
        Observation(
            goal="open chrome",
            tool="terminal",
            success=False,
            output="'chrome' is not recognized as an internal or external command",
            error="Exit code 1",
        )
    ]
    brain.summarize("open chrome", observations)

    prompt_text = fake_client.last_call["messages"][0][1]
    assert "'chrome' is not recognized" in prompt_text
    assert "Exit code 1" in prompt_text


def test_summarize_with_no_observations_still_calls_llm(monkeypatch) -> None:
    fake_client = _FakeClient(LLMResult(text="mocked text", parsed=None))
    monkeypatch.setattr(brain, "get_client", lambda: fake_client)

    result = brain.summarize("do the thing", [])

    assert result == "mocked text"
    prompt_text = fake_client.last_call["messages"][0][1]
    assert "(no steps were executed)" in prompt_text
