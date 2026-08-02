from __future__ import annotations

from sqlalchemy import select

from database.models import Task, TaskStatus
from database.repositories.base import BaseRepository


class TaskRepository(BaseRepository[Task]):
    model = Task

    async def get_by_status(self, status: TaskStatus) -> list[Task]:
        result = await self.session.execute(select(Task).where(Task.status == status.value))
        return list(result.scalars().all())

    async def get_subtasks(self, parent_id: str) -> list[Task]:
        result = await self.session.execute(
            select(Task).where(Task.parent_id == parent_id).order_by(Task.priority, Task.created_at)
        )
        return list(result.scalars().all())

    async def update_status(
        self, task: Task, status: TaskStatus, result: str | None = None, error: str | None = None
    ) -> Task:
        task.status = status.value
        if result is not None:
            task.result = result
        if error is not None:
            task.error = error
        await self.session.commit()
        await self.session.refresh(task)
        return task
