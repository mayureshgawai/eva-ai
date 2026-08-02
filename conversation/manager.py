from __future__ import annotations

import uuid

from brain.brain import decide as brain_decide
from brain.brain import summarize as brain_summarize
from brain.schemas import Observation
from config.logging_config import get_logger
from conversation.session import SessionContext
from database.models import AuditLog, Conversation, Task, TaskStatus
from database.repositories import AuditLogRepository, ConversationRepository, TaskRepository
from database.session import get_session as get_db_session
from events.event_bus import event_bus
from events.event_types import EventType
from events.schemas import Event
from executor.executor import executor as default_executor
from executor.schemas import StepObservation
from planner.planner import PlannerError, create_plan
from tools.registry import tool_manager as default_tool_manager

logger = get_logger(__name__)


class ConversationManager:
    """Single entry point for every request, regardless of interface.

    Owns session context and conversation history, and runs the full
    Brain -> Planner -> Executor -> Brain pipeline when the Brain decides a
    request needs tools. Persists the full trail (root task, subtasks,
    conversation turns, audit log, permission checks). Callers (CLI today;
    voice/desktop/web/mobile later) only ever talk to this class - never to
    the Brain, Planner, Executor, or the database directly.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, SessionContext] = {}
        self._tool_manager = default_tool_manager
        self._executor = default_executor

    async def start_session(self) -> str:
        session_id = str(uuid.uuid4())
        self._sessions[session_id] = SessionContext(session_id=session_id)
        await event_bus.publish(Event(event_type=EventType.CONVERSATION_STARTED, payload={"session_id": session_id}))
        return session_id

    def _get_or_create_session(self, session_id: str) -> SessionContext:
        if session_id not in self._sessions:
            self._sessions[session_id] = SessionContext(session_id=session_id)
        return self._sessions[session_id]

    async def handle_message(self, session_id: str, message: str) -> str:
        session = self._get_or_create_session(session_id)
        correlation_id = str(uuid.uuid4())

        task_id = await self._create_root_task(message, session_id, correlation_id)

        tool_specs = self._tool_manager.describe_tools()
        decision = brain_decide(message, session.history, tool_specs)

        if decision.requires_planning:
            response, success = await self._plan_and_execute(message, session, task_id, correlation_id, tool_specs)
        else:
            response = decision.response or "I don't have a response for that."
            success = True

        await self._finish_root_task(task_id, session_id, response, correlation_id, success)

        session.record("user", message)
        session.record("assistant", response)
        return response

    async def _plan_and_execute(
        self,
        message: str,
        session: SessionContext,
        task_id: str,
        correlation_id: str,
        tool_specs: list[dict],
    ) -> tuple[str, bool]:
        try:
            plan = create_plan(message, session.history, tool_specs)
        except PlannerError as exc:
            logger.error("planning_failed", error=str(exc))
            return f"I couldn't come up with a plan for that: {exc}", False

        await event_bus.publish(
            Event(
                event_type=EventType.PLAN_CREATED,
                correlation_id=correlation_id,
                payload={"task_id": task_id, "steps": len(plan.steps)},
            )
        )
        await self._mark_planned(task_id)

        step_observations: list[StepObservation] = await self._executor.execute_plan(plan, task_id, correlation_id)
        observations = [
            Observation(goal=obs.step.goal, tool=obs.step.tool, success=obs.success, output=obs.output, error=obs.error)
            for obs in step_observations
        ]
        response = brain_summarize(message, observations)
        success = bool(step_observations) and all(obs.success for obs in step_observations)
        return response, success

    async def _create_root_task(self, message: str, session_id: str, correlation_id: str) -> str:
        async with get_db_session() as db_session:
            task = await TaskRepository(db_session).add(Task(goal=message, status=TaskStatus.CREATED.value))
            await ConversationRepository(db_session).add(Conversation(task_id=task.id, role="user", content=message))
            task_id = task.id

        await event_bus.publish(
            Event(
                event_type=EventType.TASK_CREATED,
                correlation_id=correlation_id,
                payload={"task_id": task_id, "session_id": session_id},
            )
        )
        return task_id

    async def _mark_planned(self, task_id: str) -> None:
        async with get_db_session() as db_session:
            task_repo = TaskRepository(db_session)
            task = await task_repo.get(task_id)
            if task is not None:
                await task_repo.update_status(task, status=TaskStatus.PLANNED)

    async def _finish_root_task(
        self, task_id: str, session_id: str, response: str, correlation_id: str, success: bool
    ) -> None:
        status = TaskStatus.COMPLETED if success else TaskStatus.FAILED

        async with get_db_session() as db_session:
            task_repo = TaskRepository(db_session)
            task = await task_repo.get(task_id)
            if task is not None:
                if success:
                    await task_repo.update_status(task, status=status, result=response)
                else:
                    await task_repo.update_status(task, status=status, error=response)

            await ConversationRepository(db_session).add(
                Conversation(task_id=task_id, role="assistant", content=response)
            )
            await AuditLogRepository(db_session).add(
                AuditLog(
                    actor="system",
                    action="task_finished",
                    details={"task_id": task_id, "session_id": session_id, "success": success},
                )
            )

        await event_bus.publish(
            Event(
                event_type=EventType.TASK_COMPLETED if success else EventType.TASK_FAILED,
                correlation_id=correlation_id,
                payload={"task_id": task_id, "session_id": session_id},
            )
        )


conversation_manager = ConversationManager()
