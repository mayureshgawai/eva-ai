from __future__ import annotations

import importlib
from contextlib import asynccontextmanager

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Task, TaskStatus
from database.repositories.task_repository import TaskRepository
from database.repositories.tool_execution_repository import ToolExecutionRepository
from events.event_bus import event_bus
from events.event_types import EventType
from events.schemas import Event
from executor.executor import Executor
from planner.schemas import Plan, PlannedStep
from tools.base import Tool, ToolResult
from tools.registry import ToolManager

# `executor/executor.py` defines a module-level singleton also named `executor`,
# and `executor/__init__.py` re-exports it, which overwrites the package's
# `.executor` attribute (normally the submodule) with that instance. So
# `import executor.executor as x` resolves through the shadowed attribute and
# returns the instance, not the module - importlib bypasses that entirely.
executor_module = importlib.import_module("executor.executor")


class _FakeToolInput(BaseModel):
    value: str = "ok"


class _SucceedingTool(Tool):
    name = "succeed"
    description = "always succeeds"
    input_model = _FakeToolInput
    is_write = True

    def execute(self, params: _FakeToolInput) -> ToolResult:
        return ToolResult(success=True, output=f"did {params.value}")


class _FailingTool(Tool):
    name = "fail"
    description = "always fails"
    input_model = _FakeToolInput
    is_write = True

    def execute(self, params: _FakeToolInput) -> ToolResult:
        return ToolResult(success=False, error="nope")


class _FlakyTool(Tool):
    name = "flaky"
    description = "fails once, then succeeds"
    input_model = _FakeToolInput
    is_write = False

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, params: _FakeToolInput) -> ToolResult:
        self.calls += 1
        if self.calls == 1:
            return ToolResult(success=False, error="flaky failure")
        return ToolResult(success=True, output="succeeded on retry")


class _StubPermissionManager:
    def __init__(self, allow: bool = True) -> None:
        self.allow = allow
        self.calls: list[dict] = []

    async def check(self, *, scope: str, description: str, is_write: bool) -> bool:
        self.calls.append({"scope": scope, "description": description, "is_write": is_write})
        return self.allow


def _patch_db_session(monkeypatch, db_session: AsyncSession) -> None:
    @asynccontextmanager
    async def fake_get_session():
        yield db_session

    monkeypatch.setattr(executor_module, "get_session", fake_get_session)


async def test_successful_step_creates_completed_subtask(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(steps=[PlannedStep(goal="do the thing", tool="succeed", tool_input={"value": "x"})])

    root = await TaskRepository(db_session).add(Task(goal="root"))
    observations = await ex.execute_plan(plan, root.id, "corr-1")

    assert len(observations) == 1
    assert observations[0].success is True
    assert observations[0].output == "did x"

    subtasks = await TaskRepository(db_session).get_subtasks(root.id)
    assert len(subtasks) == 1
    assert subtasks[0].status == TaskStatus.COMPLETED.value
    assert subtasks[0].assigned_tool == "succeed"


async def test_denied_permission_stops_execution(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=False))
    plan = Plan(
        steps=[
            PlannedStep(goal="first", tool="succeed", tool_input={}, priority=0),
            PlannedStep(goal="second", tool="succeed", tool_input={}, priority=1),
        ]
    )
    root = await TaskRepository(db_session).add(Task(goal="root"))
    observations = await ex.execute_plan(plan, root.id, "corr-1")

    assert len(observations) == 1
    assert observations[0].success is False
    assert observations[0].error == "Permission denied"

    subtasks = await TaskRepository(db_session).get_subtasks(root.id)
    assert len(subtasks) == 1
    assert subtasks[0].status == TaskStatus.FAILED.value


async def test_failed_step_aborts_remaining_steps(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_FailingTool(), _SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(
        steps=[
            PlannedStep(goal="first", tool="fail", tool_input={}, priority=0),
            PlannedStep(goal="second", tool="succeed", tool_input={}, priority=1),
        ]
    )
    root = await TaskRepository(db_session).add(Task(goal="root"))
    observations = await ex.execute_plan(plan, root.id, "corr-1")

    assert len(observations) == 1
    assert observations[0].success is False


async def test_step_is_retried_once_before_failing(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    flaky = _FlakyTool()
    tool_manager = ToolManager(tools=[flaky])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(steps=[PlannedStep(goal="retry me", tool="flaky", tool_input={})])
    root = await TaskRepository(db_session).add(Task(goal="root"))
    observations = await ex.execute_plan(plan, root.id, "corr-1")

    assert flaky.calls == 2
    assert observations[0].success is True
    assert observations[0].output == "succeeded on retry"


async def test_unknown_tool_fails_immediately(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(steps=[PlannedStep(goal="use missing tool", tool="does_not_exist", tool_input={})])
    root = await TaskRepository(db_session).add(Task(goal="root"))
    observations = await ex.execute_plan(plan, root.id, "corr-1")

    assert observations[0].success is False
    assert "Unknown tool" in observations[0].error


async def test_execute_plan_records_tool_execution_row(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(steps=[PlannedStep(goal="do it", tool="succeed", tool_input={"value": "y"})])
    root = await TaskRepository(db_session).add(Task(goal="root"))
    await ex.execute_plan(plan, root.id, "corr-1")

    executions = await ToolExecutionRepository(db_session).list()
    assert len(executions) == 1
    assert executions[0].tool_name == "succeed"
    assert executions[0].status == "completed"


async def test_execute_plan_publishes_tool_requested_and_completed_events(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    tool_manager = ToolManager(tools=[_SucceedingTool()])
    ex = Executor(tool_manager, _StubPermissionManager(allow=True))
    plan = Plan(steps=[PlannedStep(goal="do it", tool="succeed", tool_input={})])
    root = await TaskRepository(db_session).add(Task(goal="root"))

    received: list[Event] = []

    async def handler(event: Event) -> None:
        received.append(event)

    event_bus.subscribe(EventType.TOOL_REQUESTED, handler)
    event_bus.subscribe(EventType.TOOL_COMPLETED, handler)
    try:
        await ex.execute_plan(plan, root.id, "corr-42")
    finally:
        event_bus.unsubscribe(EventType.TOOL_REQUESTED, handler)
        event_bus.unsubscribe(EventType.TOOL_COMPLETED, handler)

    event_types = [e.event_type for e in received]
    assert event_types == [EventType.TOOL_REQUESTED, EventType.TOOL_COMPLETED]
    assert all(e.correlation_id == "corr-42" for e in received)
