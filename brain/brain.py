from __future__ import annotations

from brain.llm_client import get_client
from brain.schemas import BrainDecision, Observation

BASE_IDENTITY = (
    "You are Eva, a personal AI assistant modeled after JARVIS. Be concise, direct, "
    "and helpful. You never claim to have manipulated the user's computer or any "
    "external system yourself - actual execution always happens downstream, through "
    "a Planner/Executor/Tool Manager pipeline, never you directly."
)


def _decide_system_instruction(tool_specs: list[dict] | None) -> str:
    if not tool_specs:
        return BASE_IDENTITY + " No tools are currently available, so always answer directly from your own knowledge."

    tools_desc = "\n".join(f"- {t['name']}: {t['description']}" for t in tool_specs)
    return (
        BASE_IDENTITY
        + "\n\nAvailable tools (run by a downstream pipeline, not by you):\n"
        + tools_desc
        + "\n\nDecide: does answering this request require using one or more of these tools "
        "(e.g. reading/writing a file, running a command, fetching a URL, searching the web)? "
        "If yes, set requires_planning=true and leave response null - a Planner will take over. "
        "If no, set requires_planning=false and put your complete answer in response."
    )


def decide(
    message: str,
    history: list[tuple[str, str]] | None = None,
    tool_specs: list[dict] | None = None,
) -> BrainDecision:
    """Understand the request and decide whether it needs tools, or can be answered directly.

    `history` is a list of (role, content) pairs, oldest first - the shape
    the Conversation Manager's session context already keeps. `tool_specs`
    comes from `ToolManager.describe_tools()`.
    """
    client = get_client()
    result = client.generate(
        messages=[*(history or []), ("user", message)],
        system_instruction=_decide_system_instruction(tool_specs),
        response_schema=BrainDecision,
    )
    if isinstance(result.parsed, BrainDecision):
        return result.parsed
    return BrainDecision.model_validate_json(result.text)


def _format_observation_detail(obs: Observation) -> str:
    """Never drop `output` just because a step failed - it's usually where the
    actual reason lives (e.g. a shell's real error text, not just an exit code)."""
    parts = []
    if obs.output:
        parts.append(obs.output if obs.success else f"output: {obs.output}")
    if obs.error:
        parts.append(f"error: {obs.error}")
    return " | ".join(parts) if parts else "(no output)"


def summarize(message: str, observations: list[Observation]) -> str:
    """Analyze what the Executor's steps actually produced and write the final reply.

    Never claims success on a step that failed - the observations are the
    ground truth of what happened, not a hint to be spun positively.

    Takes the plain `Observation` shape (not the Executor's own types) so the
    Brain never has to import the Executor - avoids a Brain <-> Planner <->
    Executor import cycle (Planner already needs `brain.llm_client`).
    """
    client = get_client()

    lines = [
        f"- [{'OK' if obs.success else 'FAILED'}] {obs.goal} (tool={obs.tool}): {_format_observation_detail(obs)}"
        for obs in observations
    ]
    observations_text = "\n".join(lines) if lines else "(no steps were executed)"

    prompt = (
        f"Original request: {message}\n\n"
        f"Steps executed and their results:\n{observations_text}\n\n"
        "Write a concise, natural-language response to the user summarizing what was done "
        "and the outcome. If a step failed, say so plainly and explain what that means for "
        "the overall request."
    )

    result = client.generate(messages=[("user", prompt)], system_instruction=BASE_IDENTITY)
    return result.text
