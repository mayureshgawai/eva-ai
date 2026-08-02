from __future__ import annotations

import json

import pytest

from brain.llm_client import LLMResult
from planner import planner


class _FakeClient:
    def __init__(self, text: str) -> None:
        self.text = text
        self.last_call: dict | None = None

    def generate(self, **kwargs) -> LLMResult:
        self.last_call = kwargs
        return LLMResult(text=self.text, parsed=None)


def test_create_plan_parses_valid_json(monkeypatch) -> None:
    payload = {"steps": [{"goal": "search for x", "tool": "search", "tool_input": {"query": "x"}, "priority": 0}]}
    fake_client = _FakeClient(json.dumps(payload))
    monkeypatch.setattr(planner, "get_client", lambda: fake_client)

    plan = planner.create_plan("find x", None, [{"name": "search", "description": "web search"}])

    assert len(plan.steps) == 1
    assert plan.steps[0].tool == "search"
    assert plan.steps[0].tool_input == {"query": "x"}
    assert fake_client.last_call["json_mode"] is True


def test_create_plan_with_no_steps_needed() -> None:
    from planner.schemas import Plan

    plan = Plan.model_validate_json(json.dumps({"steps": []}))
    assert plan.steps == []


def test_create_plan_includes_tool_specs_in_prompt(monkeypatch) -> None:
    fake_client = _FakeClient(json.dumps({"steps": []}))
    monkeypatch.setattr(planner, "get_client", lambda: fake_client)

    tool_specs = [{"name": "file", "description": "read/write files"}]
    planner.create_plan("do something", None, tool_specs)

    prompt_text = fake_client.last_call["messages"][-1][1]
    assert "file" in prompt_text
    assert "read/write files" in prompt_text


def test_create_plan_raises_planner_error_on_malformed_json(monkeypatch) -> None:
    fake_client = _FakeClient("not valid json at all")
    monkeypatch.setattr(planner, "get_client", lambda: fake_client)

    with pytest.raises(planner.PlannerError):
        planner.create_plan("do something", None, [])


def test_create_plan_raises_planner_error_on_schema_mismatch(monkeypatch) -> None:
    fake_client = _FakeClient(json.dumps({"steps": "not-a-list"}))
    monkeypatch.setattr(planner, "get_client", lambda: fake_client)

    with pytest.raises(planner.PlannerError):
        planner.create_plan("do something", None, [])
