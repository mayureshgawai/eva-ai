from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from config.logging_config import get_logger
from database.models import AuditLog, Task, TaskStatus, ToolExecution
from database.repositories import AuditLogRepository, TaskRepository, ToolExecutionRepository
from database.session import get_session
from events.event_bus import event_bus
from events.event_types import EventType
from events.schemas import Event
from executor.schemas import StepObservation
from permissions.manager import PermissionManager, permission_manager as default_permission_manager
from planner.schemas import Plan, PlannedStep
from tools.base import ToolResult
from tools.registry import ToolManager, tool_manager as default_tool_manager

logger = get_logger(__name__)

MAX_RETRIES = 1


class Executor:
    """Runs a Plan's steps in order via the Tool Manager, gated by the Permission Manager.

    Fail-fast: if a step is denied permission or exhausts its retries, the
    remaining steps are skipped rather than run out of order or against a
    now-inconsistent world state. Every step becomes its own subtask (a Task
    row with `parent_id` set to the root task), so the full execution trail
    is visible in the `tasks` table afterwards.
    """

    def __init__(self, tool_manager: ToolManager, permission_manager: PermissionManager) -> None:
        self._tool_manager = tool_manager
        self._permission_manager = permission_manager

    async def execute_plan(self, plan: Plan, root_task_id: str, correlation_id: str) -> list[StepObservation]:
        observations: list[StepObservation] = []
        aborted = False

        for step in sorted(plan.steps, key=lambda s: s.priority):
            if aborted:
                break

            subtask_id = await self._start_subtask(step, root_task_id)

            tool = self._tool_manager.get(step.tool)
            if tool is None:
                error = f"Unknown tool: {step.tool}"
                await self._finish_subtask(subtask_id, TaskStatus.FAILED, error=error)
                observations.append(StepObservation(step=step, success=False, error=error))
                aborted = True
                continue

            allowed = await self._permission_manager.check(
                scope=f"tool.{tool.name}",
                description=f"Run tool '{tool.name}' to: {step.goal}",
                is_write=tool.is_write,
            )
            if not allowed:
                error = "Permission denied"
                await self._finish_subtask(subtask_id, TaskStatus.FAILED, error=error)
                observations.append(StepObservation(step=step, success=False, error=error))
                aborted = True
                continue

            await event_bus.publish(
                Event(
                    event_type=EventType.TOOL_REQUESTED,
                    correlation_id=correlation_id,
                    payload={"task_id": subtask_id, "tool": step.tool},
                )
            )

            result = await self._run_with_retries(step)

            await event_bus.publish(
                Event(
                    event_type=EventType.TOOL_COMPLETED,
                    correlation_id=correlation_id,
                    payload={"task_id": subtask_id, "tool": step.tool, "success": result.success},
                )
            )
            await self._record_tool_execution(subtask_id, step, result)

            observations.append(
                StepObservation(step=step, success=result.success, output=result.output, error=result.error)
            )

            if result.success:
                await self._finish_subtask(subtask_id, TaskStatus.COMPLETED, result=result.output)
            else:
                await self._finish_subtask(subtask_id, TaskStatus.FAILED, error=result.error)
                aborted = True

        return observations

    async def _run_with_retries(self, step: PlannedStep) -> ToolResult:
        result: ToolResult | None = None
        for attempt in range(MAX_RETRIES + 1):
            result = await asyncio.to_thread(self._tool_manager.execute, step.tool, step.tool_input)
            if result.success:
                return result
            logger.warning(
                "tool_step_failed",
                tool=step.tool,
                tool_input=step.tool_input,
                attempt=attempt,
                error=result.error,
                output=result.output,
            )
        assert result is not None  # loop runs at least once
        return result

    async def _start_subtask(self, step: PlannedStep, root_task_id: str) -> str:
        async with get_session() as session:
            task_repo = TaskRepository(session)
            subtask = await task_repo.add(
                Task(
                    goal=step.goal,
                    assigned_tool=step.tool,
                    priority=step.priority,
                    parent_id=root_task_id,
                    status=TaskStatus.PLANNED.value,
                )
            )
            await task_repo.update_status(subtask, status=TaskStatus.EXECUTING)
            return subtask.id

    async def _finish_subtask(
        self, task_id: str, status: TaskStatus, *, result: str | None = None, error: str | None = None
    ) -> None:
        async with get_session() as session:
            task_repo = TaskRepository(session)
            task = await task_repo.get(task_id)
            if task is not None:
                await task_repo.update_status(task, status=status, result=result, error=error)

    async def _record_tool_execution(self, subtask_id: str, step: PlannedStep, result: ToolResult) -> None:
        async with get_session() as session:
            await ToolExecutionRepository(session).add(
                ToolExecution(
                    task_id=subtask_id,
                    tool_name=step.tool,
                    input_payload=step.tool_input,
                    output_payload={"output": result.output} if result.output is not None else None,
                    status="completed" if result.success else "failed",
                    error=result.error,
                    finished_at=datetime.now(timezone.utc),
                )
            )
            await AuditLogRepository(session).add(
                AuditLog(
                    actor="system",
                    action="tool_executed",
                    details={"task_id": subtask_id, "tool": step.tool, "success": result.success},
                )
            )


executor = Executor(default_tool_manager, default_permission_manager)
