from __future__ import annotations

import json

from pydantic import ValidationError

from brain.llm_client import get_client
from planner.schemas import Plan

SYSTEM_INSTRUCTION = (
    "You are the Planner for Eva, a personal AI assistant. Break the user's request "
    "into the shortest possible ordered list of steps, each one assigned to exactly "
    "one available tool - only use tools from the provided list, and only when tool "
    "use is actually needed. tool_input must match that tool's input schema.\n\n"
    "Respond with ONLY a JSON object of this exact shape, no other text:\n"
    '{"steps": [{"goal": "...", "tool": "<tool name>", "tool_input": {...}, "priority": 0}]}'
)


class PlannerError(RuntimeError):
    """Raised when the LLM's plan response can't be parsed into a valid Plan."""


def create_plan(message: str, history: list[tuple[str, str]] | None, tool_specs: list[dict]) -> Plan:
    """Ask the LLM for an ordered, executable task graph (Plan-and-Execute).

    `tool_specs` comes from `ToolManager.describe_tools()` - the Planner never
    talks to the Tool Manager or the tools themselves, it only sees their
    name/description/input schema.

    Uses prompted JSON mode rather than schema-constrained structured output:
    `tool_input` is an open dict that varies per tool, which doesn't map
    cleanly onto either provider's strict-schema structured output.
    """
    client = get_client()

    messages = [
        *(history or []),
        ("user", f"Request: {message}\n\nAvailable tools (JSON): {json.dumps(tool_specs)}"),
    ]
    result = client.generate(messages=messages, system_instruction=SYSTEM_INSTRUCTION, json_mode=True)

    try:
        return Plan.model_validate_json(result.text)
    except ValidationError as exc:
        raise PlannerError(f"Planner returned an invalid plan: {exc}") from exc
