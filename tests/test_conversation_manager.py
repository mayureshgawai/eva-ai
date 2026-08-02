from __future__ import annotations

from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from brain.schemas import BrainDecision
from conversation import manager as manager_module
from conversation.manager import ConversationManager
from database.models import TaskStatus
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.task_repository import TaskRepository
from executor.schemas import StepObservation
from planner.planner import PlannerError
from planner.schemas import Plan, PlannedStep


def _patch_db_session(monkeypatch, db_session: AsyncSession) -> None:
    @asynccontextmanager
    async def fake_get_db_session():
        yield db_session

    monkeypatch.setattr(manager_module, "get_db_session", fake_get_db_session)


def _patch_direct_answer(monkeypatch, response_text: str) -> None:
    monkeypatch.setattr(
        manager_module,
        "brain_decide",
        lambda message, history, tool_specs: BrainDecision(requires_planning=False, response=response_text),
    )


async def test_handle_message_returns_brain_response(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_direct_answer(monkeypatch, "hi there")

    manager = ConversationManager()
    session_id = await manager.start_session()

    response = await manager.handle_message(session_id, "hello")

    assert response == "hi there"


async def test_handle_message_updates_session_history(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_direct_answer(monkeypatch, "hi there")

    manager = ConversationManager()
    session_id = await manager.start_session()

    await manager.handle_message(session_id, "hello")

    assert manager._sessions[session_id].history == [("user", "hello"), ("assistant", "hi there")]


async def test_direct_answer_marks_root_task_completed(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_direct_answer(monkeypatch, "hi there")

    manager = ConversationManager()
    session_id = await manager.start_session()
    await manager.handle_message(session_id, "hello")

    tasks = await TaskRepository(db_session).list()
    assert len(tasks) == 1
    assert tasks[0].status == TaskStatus.COMPLETED.value
    assert tasks[0].result == "hi there"

    messages = await ConversationRepository(db_session).get_by_task(tasks[0].id)
    assert [(m.role, m.content) for m in messages] == [("user", "hello"), ("assistant", "hi there")]


async def test_second_call_passes_prior_history_to_brain(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    seen_history: list[list[tuple[str, str]]] = []

    def fake_decide(message, history, tool_specs):
        seen_history.append(list(history or []))
        return BrainDecision(requires_planning=False, response=f"reply to {message}")

    monkeypatch.setattr(manager_module, "brain_decide", fake_decide)

    manager = ConversationManager()
    session_id = await manager.start_session()
    await manager.handle_message(session_id, "first")
    await manager.handle_message(session_id, "second")

    assert seen_history[0] == []
    assert seen_history[1] == [("user", "first"), ("assistant", "reply to first")]


async def test_planning_path_executes_plan_and_summarizes(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    monkeypatch.setattr(
        manager_module,
        "brain_decide",
        lambda message, history, tool_specs: BrainDecision(requires_planning=True, response=None),
    )

    plan = Plan(steps=[PlannedStep(goal="search for x", tool="search", tool_input={"query": "x"})])
    monkeypatch.setattr(manager_module, "create_plan", lambda message, history, tool_specs: plan)

    async def fake_execute_plan(plan_arg, root_task_id, correlation_id):
        return [StepObservation(step=plan_arg.steps[0], success=True, output="found x")]

    monkeypatch.setattr(manager_module.default_executor, "execute_plan", fake_execute_plan)
    monkeypatch.setattr(manager_module, "brain_summarize", lambda message, observations: "I found x for you.")

    manager = ConversationManager()
    session_id = await manager.start_session()
    response = await manager.handle_message(session_id, "look up x")

    assert response == "I found x for you."
    tasks = await TaskRepository(db_session).list()
    root_task = next(t for t in tasks if t.parent_id is None)
    assert root_task.status == TaskStatus.COMPLETED.value
    assert root_task.result == "I found x for you."


async def test_planning_path_marks_task_failed_when_a_step_fails(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    monkeypatch.setattr(
        manager_module,
        "brain_decide",
        lambda message, history, tool_specs: BrainDecision(requires_planning=True, response=None),
    )

    plan = Plan(steps=[PlannedStep(goal="run a command", tool="terminal", tool_input={"command": "false"})])
    monkeypatch.setattr(manager_module, "create_plan", lambda message, history, tool_specs: plan)

    async def fake_execute_plan(plan_arg, root_task_id, correlation_id):
        return [StepObservation(step=plan_arg.steps[0], success=False, error="Exit code 1")]

    monkeypatch.setattr(manager_module.default_executor, "execute_plan", fake_execute_plan)
    monkeypatch.setattr(manager_module, "brain_summarize", lambda message, observations: "That command failed.")

    manager = ConversationManager()
    session_id = await manager.start_session()
    response = await manager.handle_message(session_id, "run something")

    assert response == "That command failed."
    tasks = await TaskRepository(db_session).list()
    root_task = next(t for t in tasks if t.parent_id is None)
    assert root_task.status == TaskStatus.FAILED.value
    assert root_task.error == "That command failed."


async def test_planner_error_marks_task_failed_without_calling_executor(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    monkeypatch.setattr(
        manager_module,
        "brain_decide",
        lambda message, history, tool_specs: BrainDecision(requires_planning=True, response=None),
    )

    def fake_create_plan(message, history, tool_specs):
        raise PlannerError("model returned malformed JSON")

    monkeypatch.setattr(manager_module, "create_plan", fake_create_plan)

    manager = ConversationManager()
    session_id = await manager.start_session()
    response = await manager.handle_message(session_id, "do something complex")

    assert "couldn't come up with a plan" in response
    tasks = await TaskRepository(db_session).list()
    root_task = next(t for t in tasks if t.parent_id is None)
    assert root_task.status == TaskStatus.FAILED.value
